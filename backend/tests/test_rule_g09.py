"""G09 交付、接收人与可办状态共同限定一轮提醒。"""
import pytest
from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.inbox import get_notifications, mark
from task_center.models import User
from task_center.records03 import InboxState
from task_center.review_rounds import PREFIX
from test_api import api_ctx
from test_rule_f08 import notices, redo, reopen, submit
from test_rule_f11 import assigned, current, post, retain
from test_rule_g04 import marked
from test_rule_r01 import finished
from test_rule_r03 import change_project
from test_rule_r04 import downgrade
from test_ticket_workflow import action, draft


def only(factory, task, kind, uid='admin'):
    row, = notices(factory,task,uid)
    assert row['kind'] == kind
    return row


def flag(factory, row, action='read', uid='admin'):
    with factory() as db:
        return mark(db,principal_for_user(db.get(User,uid)),row['id'],action)


def expired(factory, row):
    with pytest.raises(AppError) as err:
        flag(factory,row)
    assert err.value.code == 'STALE_NOTIFICATION'


def restore(c):
    result = c.patch('/api/v1/users/alice',json={'role':'member'})
    assert result.is_success, result.text


@pytest.mark.parametrize('setting',['read','later'])
@pytest.mark.parametrize('open_during_block',[True,False])
def test_two_role_cycles_same_delivery(api_ctx, setting, open_during_block):
    c, login, factory, _ = api_ctx
    login('admin')
    task = submit(c,assigned(c))
    seen = set()
    for _ in range(2):
        row = only(factory,task,'review')
        assert not row['read'] and row['id'] not in seen
        seen.add(row['id'])
        flag(factory,row,setting)
        downgrade(c)
        if open_during_block:
            coordination = only(factory,task,'coordination')
            assert coordination['id'] not in seen and not coordination['read']
            seen.add(coordination['id'])
            flag(factory,coordination)
            expired(factory,row)
        restore(c)
        fresh = only(factory,task,'review')
        assert fresh['id'] not in seen and not fresh['read']
        assert fresh['version'] == task['version'] and fresh['delivery_id'] == row['delivery_id']
        expired(factory,row)
        assert only(factory,task,'review') == fresh


@pytest.mark.parametrize('setting',['read','later'])
def test_overlapping_sources_and_assignment_hold_one_episode(api_ctx, setting):
    c, login, factory, _ = api_ctx
    a,_ = finished(c,login,'development')
    b,_ = finished(c,login,'development')
    task = submit(c,action(c,draft(c,acceptor_id='admin',dependency_ids=[a['id'],b['id']]).json(),'publish'))
    old = only(factory,task,'review')
    a = reopen(c,a)
    first = only(factory,task,'coordination')
    flag(factory,first,setting)

    def same():
        with factory() as db:
            actor = principal_for_user(db.get(User,'admin'))
            row = get_notifications(db,actor,notification_id=first['id'])['items'][0]
            assert row['kind'] == 'coordination' and row[setting]
            assert not row['read' if setting=='later' else 'later']

    b = reopen(c,b)
    same()
    redo(c,a)
    same()
    downgrade(c)
    row = current(c,task)
    kept = action(c,row,'retain_delivery',**retain(row))
    same()
    restore(c)
    same()
    redo(c,b)
    fresh = only(factory,kept,'review')
    assert fresh['id'] != old['id'] and not fresh['read'] and fresh['delivery_id']==old['delivery_id']
    expired(factory,first)


def test_pauses_and_metadata_keep_same_review_until_redelivery(api_ctx):
    c, login, factory, _ = api_ctx
    login('admin')
    task = submit(c,assigned(c))
    original = only(factory,task,'review')
    flag(factory,original)
    task = action(c,task,'record_test',note='补测试记录')
    task = action(c,task,'pause',reason='等待复会')
    change_project(c,'paused')
    assert not notices(factory,task)
    change_project(c,'active')
    assert not notices(factory,task)
    task = action(c,task,'resume')
    same = only(factory,task,'review')
    assert same['id'] == original['id'] and same['read']
    returned = action(c,task,'reject',reason='请补材料')
    new = action(c,returned,'submit',summary='补交')
    fresh = only(factory,new,'review')
    assert fresh['delivery_id']!=original['delivery_id'] and not fresh['read']
    expired(factory,original)


def test_receiver_loses_and_regains_own_route_without_disturbing_others(api_ctx):
    c, login, factory, _ = api_ctx
    login('admin')
    task = submit(c,marked(c, ['alice','admin']))
    mine = only(factory,task,'review')
    other = only(factory,task,'review','alice')
    flag(factory,mine)
    flag(factory,other,uid='alice')
    downgrade(c)
    assert not notices(factory,task,'alice')
    restore(c)
    new = only(factory,task,'review','alice')
    assert new['id']!=other['id'] and not new['read']
    assert only(factory,task,'review')['read']


def test_no_reads_or_failed_writes_advance_episode(api_ctx):
    c, login, factory, _ = api_ctx
    login('admin')
    task = submit(c,assigned(c))
    row = only(factory,task,'review')
    flag(factory,row)
    with factory() as db:
        before = list(db.execute(select(InboxState.key,InboxState.value).order_by(InboxState.key)))
    assert post(c,{**task,'version':task['version']-1},'pause',reason='过期').status_code == 409
    assert only(factory,task,'review')['read']
    with factory() as db:
        assert list(db.execute(select(InboxState.key,InboxState.value).order_by(InboxState.key))) == before


@pytest.mark.parametrize('setting',['read','later'])
def test_legacy_coordination_is_not_replayed_by_second_blocker(api_ctx,setting):
    c, login, factory, _ = api_ctx
    a,_ = finished(c,login,'development')
    b,_ = finished(c,login,'development')
    task = submit(c,action(c,draft(c,acceptor_id='admin',dependency_ids=[a['id'],b['id']]).json(),'publish'))
    a = reopen(c,a)
    # 旧库仅有由任务版本和首次退回时间组成的消息键。
    with factory() as db:
        for record in db.scalars(select(InboxState).where(InboxState.key==PREFIX+task['id'])):
            db.delete(record)
        db.commit()
    legacy = only(factory,task,'coordination')
    flag(factory,legacy,setting)
    b = reopen(c,b)
    with factory() as db:
        row = get_notifications(db,principal_for_user(db.get(User,'admin')),
                                notification_id=legacy['id'])['items'][0]
        assert row[setting]
    redo(c,a)
    redo(c,b)
    assert not only(factory,task,'review')['read']
    expired(factory,legacy)


def test_manager_fallback_has_separate_cycles_and_no_duplicate(api_ctx):
    c, login, factory, _ = api_ctx
    login('admin')
    task = submit(c,marked(c))
    downgrade(c)
    first = only(factory,task,'coordination')
    flag(factory,first,'later')
    restore(c)
    expired(factory,first)
    downgrade(c)
    assert only(factory,task,'coordination')['id'] != first['id']


@pytest.mark.parametrize('setting',['read','later'])
@pytest.mark.parametrize('shape,archive',[('only-collab',False),('only-collab',True),('mixed',True),('staffed',True)])
def test_historical_collaborator_controls_last_blocker(tmp_path,setting,shape,archive):
    from task_center.api import patch_user
    from test_rule_g02 import imported
    db,admin,reviewer,task=imported(tmp_path,shape,archive)
    with db:
        uid=task['collaborator_ids'][-1]
        def notice(scope='all'):
            rows=get_notifications(db,reviewer,filter=scope)['items']
            item,=[r for r in rows if r['task_id']==task['id']]
            return item
        first=notice()
        mark(db,reviewer,first['id'],setting)
        patch_user(uid,dict(role='viewer'),admin,db)
        if shape=='staffed':
            # 仍有可办主执行人，协作人变更不应打断原提醒。
            patch_user(uid,dict(role='member'),admin,db)
            same=notice('later' if setting=='later' else 'all')
            assert same['id']==first['id'] and same[setting]
            return
        assert notice()['kind']=='coordination'
        patch_user(uid,dict(role='member'),admin,db)
        fresh=notice()
        assert fresh['kind']=='review' and fresh['id']!=first['id']
        assert fresh['version']==first['version'] and not fresh['read'] and not fresh['later']
        with pytest.raises(AppError) as stale:
            mark(db,reviewer,first['id'],'read')
        assert stale.value.code=='STALE_NOTIFICATION'
