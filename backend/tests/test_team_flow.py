from datetime import datetime

import pytest
from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.models import (
    ARCHIVED_DELIVERY, Delivery, Project, Task, TaskCollaborator, TaskDependency, TaskOwner,
)
from task_center.team_flow import build_team_flow
from test_extended import ext_ctx


def task(key, status='todo', assignee='alice', **kwargs):
    return Task(id=key, number=key, title=key, status=status, assignee_id=assignee,
                project_id=kwargs.pop('project_id', 'project'), owner_team_id='team',
                created_by='admin', **kwargs)


def desks(snapshot):
    return {desk['id']: desk for desk in snapshot['desks']}


def test_multiple_tasks_priority_waiting_and_dedup(ext_ctx):
    db, admin, *_ = ext_ctx
    db.add_all([
        task('current', 'in_progress'), task('urgent', priority='urgent'), task('later'),
        task('blocked', 'in_progress', blocked_reason='缺少输入'), task('paused', 'paused'),
        task('dependent'), task('review', 'pending_review', acceptor_id='bob'),
        task('draft', 'draft'), task('done', 'accepted'), task('cancelled', 'cancelled'),
    ])
    db.flush()
    db.add_all([
        TaskDependency(task_id='dependent', depends_on_id='current'),
        TaskCollaborator(task_id='review', user_id='admin'),
        TaskOwner(task_id='review', user_id='bob'),
    ])
    db.commit()
    snapshot = build_team_flow(db, principal_for_user(admin))
    assert datetime.fromisoformat(snapshot['as_of']).tzinfo
    rows = desks(snapshot)
    alice = rows['alice']
    assert alice['current']['id'] == 'current'
    assert [item['id'] for item in alice['queue']] == ['urgent', 'later']
    assert {item['id']: item['blocked'] for item in alice['waiting']} == {
        'blocked': True, 'dependent': True, 'paused': True, 'review': False,
    }
    assert [item['role'] for item in rows['bob']['waiting']] == ['review']
    assert [item['role'] for item in rows['admin']['waiting']] == ['execute']


def test_only_unfiltered_admin_can_confirm_empty_desks(ext_ctx):
    db, admin, alice, *_ = ext_ctx
    actor = principal_for_user(admin)
    assert desks(build_team_flow(db, actor))['alice']['complete']
    assert not desks(build_team_flow(db, actor, 'project'))['alice']['complete']
    assert not desks(build_team_flow(db, principal_for_user(alice)))['alice']['complete']
    db.get(Project, 'project').status = 'paused'
    db.add(task('held'))
    db.commit()
    desk = desks(build_team_flow(db, actor))['alice']
    assert not desk['current'] and not desk['queue'] and desk['waiting'][0]['blocked']


def test_hidden_task_and_project_never_disclose_delivery(ext_ctx):
    db, admin, alice, *_ = ext_ctx
    db.add(Project(id='other', name='隔离项目'))
    db.flush()
    db.add_all([task('secret', 'pending_review', 'bob', acceptor_id='admin'),
                task('outside', 'pending_review', project_id='other', acceptor_id='admin')])
    db.flush()
    for key in ('secret', 'outside'):
        db.add(Delivery(task_id=key, version=1, created_by='bob'))
    db.commit()
    actor = principal_for_user(alice)
    snapshot = build_team_flow(db, actor)
    assert set(desks(snapshot)) == {'alice'}
    assert not snapshot['handoffs']
    with pytest.raises(AppError, match='权限|无权'):
        build_team_flow(db, actor, 'other')
    filtered = build_team_flow(db, principal_for_user(admin), 'project')
    assert [event['task_id'] for event in filtered['handoffs']] == ['secret']
    assert 'outside' not in str(filtered)


def test_type_filter_covers_members_and_handoffs_including_empty_allowlist(ext_ctx):
    db, admin, *_ = ext_ctx
    db.add_all([task('allowed'), task('private', 'pending_review', 'bob', type='bug', acceptor_id='admin')])
    db.flush()
    db.add(Delivery(task_id='private', version=1, created_by='bob'))
    db.commit()
    actor = principal_for_user(admin)
    snapshot = build_team_flow(db, actor, task_types=['development'])
    assert 'bob' not in desks(snapshot) and not snapshot['handoffs']
    assert not desks(snapshot)['alice']['complete']
    assert 'private' not in str(snapshot)
    empty = build_team_flow(db, actor, task_types=[])
    assert not empty['handoffs'] and not empty['desks']


def test_real_versions_keep_stable_ids_without_guessing_recipient(ext_ctx):
    db, admin, *_ = ext_ctx
    db.add_all([task('sent', 'accepted', acceptor_id='admin'), task('unknown', 'pending_review')])
    db.flush()
    db.add_all([
        Delivery(id='archive', task_id='sent', version=1, created_by='alice', summary=ARCHIVED_DELIVERY),
        Delivery(id='first', task_id='sent', version=2, created_by='alice', summary='私密材料'),
        Delivery(id='second', task_id='sent', version=3, created_by='bob'),
        Delivery(id='unknown', task_id='unknown', version=1, created_by='bob'),
    ])
    db.commit()
    actor = principal_for_user(admin)
    events = build_team_flow(db, actor)['handoffs']
    assert events == build_team_flow(db, actor)['handoffs']
    assert [(e['id'], e['from_id'], e['to_id']) for e in events] == [
        ('first', 'alice', 'admin'), ('second', 'bob', 'admin'),
    ]
    assert all(datetime.fromisoformat(e['at']).tzinfo for e in events)
    assert '私密材料' not in str(events)


def test_paused_review_preserves_waiting_for_both_sides(ext_ctx):
    db, admin, *_ = ext_ctx
    db.add(task('hold', 'paused', acceptor_id='bob', fields={'_paused_from': 'pending_review'}))
    db.commit()
    rows = desks(build_team_flow(db, principal_for_user(admin)))
    for member, role in [('alice', 'execute'), ('bob', 'review')]:
        assert [(item['role'], item['blocked']) for item in rows[member]['waiting']] == [(role, True)]


def test_revocation_removes_work_and_handoffs_on_next_read(ext_ctx):
    from task_center.models import ProjectMember

    db, _, alice, *_ = ext_ctx
    db.add(task('visible', 'pending_review', acceptor_id='bob'))
    db.flush()
    db.add(Delivery(task_id='visible', version=1, created_by='alice'))
    db.commit()
    actor = principal_for_user(alice)
    assert build_team_flow(db, actor)['handoffs']
    db.query(ProjectMember).filter_by(user_id='alice').delete()
    db.commit()
    snapshot = build_team_flow(db, actor)
    assert not snapshot['handoffs']
    assert 'visible' not in str(snapshot) and 'bob' not in desks(snapshot)


def test_parallel_unassigned_and_filtered_dependencies(ext_ctx):
    db, admin, *_ = ext_ctx
    db.add_all([task('doing1', 'in_progress', type='bug'), task('doing2', 'in_progress', type='bug'),
                task('ready', type='bug'), task('hidden_dependency', 'accepted'),
                task('available', assignee=None, type='bug')])
    db.flush()
    db.add(TaskDependency(task_id='ready', depends_on_id='hidden_dependency'))
    db.commit()
    result = build_team_flow(db, principal_for_user(admin), task_types=['bug'])
    alice = desks(result)['alice']
    assert {t['id'] for t in [alice['current'], *alice['parallel']]} == {'doing1', 'doing2'}
    assert [item['id'] for item in alice['queue']] == ['ready']
    assert [item['id'] for item in result['unassigned']] == ['available']
    assert 'hidden_dependency' not in str(result)


def test_node_history_uses_recorded_recipients_and_scoped_edges(ext_ctx):
    from task_center.models import TaskEvent
    from task_center.team_flow import get_node_activity
    db, admin, *_ = ext_ctx
    db.add_all([task('source', 'pending_review', acceptor_id='admin'), task('later'), task('private', type='bug')])
    db.flush()
    db.add_all([Delivery(id='delivery', task_id='source', version=1, created_by='alice'),
                TaskEvent(task_id='source', action='submit', actor_id='alice',
                          details={'delivery_id':'delivery', 'receiver_id':'bob', 'note':'private'}),
                TaskEvent(task_id='source', action='reject', actor_id='bob', details={'receiver_id':'alice'}),
                TaskDependency(task_id='later', depends_on_id='source'),
                TaskDependency(task_id='private', depends_on_id='source')])
    db.commit()
    actor = principal_for_user(admin)
    result = build_team_flow(db, actor, 'project', task_types=['development'])
    assert [(e['from_id'],e['to_id']) for e in result['handoffs']] == [('alice','bob'),('bob','alice')]
    assert 'private' not in str(result)
    assert result['edges'] == [{'from_id':'source','to_id':'later'}]
    node = get_node_activity(db, actor, 'project', 'source', 'source', task_types=['development'])
    assert node['deliveries'][0]['version'] == 1 and len(node['steps']) == 2
    assert node['next_actions'] == ['later']
    assert [event['step_id'] for event in result['handoffs']] == [step['id'] for step in node['steps']]
    with pytest.raises(AppError):
        get_node_activity(db, actor, 'project', 'private', 'private', task_types=['development'])


def test_unassigned_collaborator_waits_for_claim(ext_ctx):
    db, admin, *_ = ext_ctx
    db.add(task('vacant', assignee=None))
    db.flush()
    db.add(TaskCollaborator(task_id='vacant', user_id='alice'))
    db.commit()
    result = build_team_flow(db, principal_for_user(admin))
    alice = desks(result)['alice']
    assert not alice['queue'] and alice['waiting'][0]['needs_claim']
    assert result['unassigned'][0]['id'] == 'vacant'


def test_public_tray_requires_recorded_unassigned_route(ext_ctx):
    from task_center.models import TaskEvent
    db, admin, *_ = ext_ctx
    db.add(task('published', assignee=None))
    db.flush()
    for details in [{}, {'receiver_id': None, 'office_after': {'status': 'todo'}}]:
        db.add(TaskEvent(task_id='published', actor_id='admin', action='publish', details=details))
    db.commit()
    result = build_team_flow(db, principal_for_user(admin))
    assert [e['to_id'] for e in result['handoffs']] == ['@inbox']
    assert '@inbox' not in desks(result)


def test_office_after_protects_hidden_dependency_and_freezes_queue(ext_ctx):
    from task_center.services import TaskService
    from task_center.models import TaskEvent
    db, admin, *_ = ext_ctx
    actor = principal_for_user(admin)
    db.add_all([task('private-root', type='development'),task('dep', type='bug', due_date='2026-12-20')])
    db.flush()
    db.add(TaskDependency(task_id='dep',depends_on_id='private-root'))
    db.flush()
    service = TaskService(db,actor)
    service._event(db.get(Task,'dep'),'publish')
    db.commit()
    stored = db.scalar(select(TaskEvent).where(TaskEvent.task_id=='dep')).details
    assert 'private-root' not in str(stored)
    # 兼容来源不明的旧快照时，仍不透传未授权的历史依赖或备注。
    row = db.scalar(select(TaskEvent).where(TaskEvent.task_id=='dep'))
    row.details = dict(stored,office_after=dict(stored['office_after'],dependency_ids=['private-root']))
    db.commit()
    data = build_team_flow(db, actor, task_types=['bug'])
    state = data['nodes'][0]['steps'][0]['after']
    assert state['dependency_blocked'] and state['due_date']=='2026-12-20'
    assert 'private-root' not in str(data)


def test_decisions_join_same_task_visible_version_only(ext_ctx):
    from task_center.models import TaskEvent
    db,admin,*_ = ext_ctx
    db.add(task('doc','accepted',acceptor_id='bob'))
    db.flush()
    db.add_all([Delivery(id='v1', task_id='doc', version=1, created_by='alice'),
                Delivery(id='v2', task_id='doc', version=2, created_by='alice'),
                TaskEvent(task_id='doc', action='reject', actor_id='bob',
                          details={'delivery_id':'v1', 'receiver_id':'alice', 'reason':'private note'}),
                TaskEvent(task_id='doc', action='accept', actor_id='bob',details={'delivery_id':'v2'})])
    db.commit()
    result = build_team_flow(db,principal_for_user(admin))
    node = result['nodes'][0]
    assert [d['decisions'][0]['action'] for d in node['deliveries']]==['reject','accept']
    assert next(e for e in result['handoffs'] if e['kind']=='reject')['version']==1
    assert next(s for s in node['steps'] if s['action']=='accept')['delivery_version']==2
    assert 'private note' not in str(result)
