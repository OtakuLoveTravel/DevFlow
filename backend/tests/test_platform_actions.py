"""从实际 MCP 调用跨过原有业务校验，不允许自选身份、路径或请求头。"""
import base64
import json

import pytest
from sqlalchemy import select

from task_center import main
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import AgentCredential, IdempotencyRecord
from task_center.entrypoints.mcp.service import dispatch
from task_center.models import AuditEvent, ProjectMember, TeamMember, Task, User
from test_mcp import mcp_db
from test_platform_access import own


@pytest.fixture
def accounts(mcp_db, monkeypatch):
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL', 'https://tasks.example.test')
    return own(mcp_db, 'admin')['token'], own(mcp_db)['token']


def get(token, action, **kw):
    return dispatch(token, 'platform_query', {'action':action, **kw})['data']


def post(token, action, request_id, body=None, **kw):
    params = dict(action=action, request_id=request_id, **kw)
    if body is not None:
        params['body'] = body
    return dispatch(token, 'platform_execute', params)['data']


def blocked(fn, *args, statuses=(403,), **kw):
    with pytest.raises(AppError) as err:
        fn(*args, **kw)
    assert err.value.status in statuses, str(err.value)
    return err.value


def test_discovery_and_current_authority(accounts,mcp_db):
    admin, member = accounts
    info = dispatch(member, 'platform_catalog', {'module':'users'})['data']
    assert info['account']['id'] == 'alice'
    assert 'users.create' not in {a['action'] for a in info['items']}
    create = dispatch(admin,'platform_catalog',{'action':'users.create'})['data']
    assert 'username' in create['body']['properties']
    assert 'password' not in create['body']['properties']
    assert 'password' in create['private_fields']
    assert 'csrf_token' not in get(member,'account.me')
    assert get(member,'account.me')['id']=='alice'
    assert {r['id'] for r in get(member,'projects.list')}=={'p1'}
    assert {r['id'] for r in get(admin,'projects.list')}=={'p1','p2'}
    blocked(post,member,'users.create','no-admin',{'name':'未授权成员'})
    blocked(get,member,'projects.progress',ids={'ident':'p2'},statuses=(403,404))
    with mcp_db['factory']() as db:
        user=db.get(User,'admin')
        user.role='member'
        db.query(ProjectMember).filter(ProjectMember.user_id=='admin').delete()
        db.commit()
    assert get(admin,'projects.list')==[]
    blocked(post,admin,'teams.create','no-longer-admin',{'name':'拒绝操作'})
    with mcp_db['factory']() as db:
        db.get(User,'admin').role='admin'
        db.commit()
    assert len(get(admin,'projects.list'))==2


def test_named_routes_only_no_bearer_cross_use_or_identity_fields(accounts, mcp_db):
    from fastapi.testclient import TestClient
    admin, member=accounts
    invalid=(400,403,404,422)
    for args in [{'action':'tasks.get','ids':{'ident':'../users'}},
                 {'action':'tasks.get','ids':{'ident':'recycled-drafts'}},
                 {'action':'projects.list','ids':{'project':'p2'}},
                 {'action':'projects.list','query':{'actor_id':'admin'}},
                 {'action':'tasks.publish','ids':{'ident':'a'}},
                 {'action':'users.list','headers':{'Cookie':'fake'}},
                 {'action':'projects.list','url':'/api/v1/operations/logs'}]:
        blocked(dispatch,member,'platform_query',args,statuses=invalid)
    for args in [dict(project_id='p1',owner_team_id='team1',title='非法身份',actor_id='admin'),
                 dict(project_id='p1',owner_team_id='team1',title='非法身份',created_by='admin')]:
        blocked(post,member,'tasks.create','bad-data',args,statuses=invalid)
    blocked(post,admin,'users.create','credential-leak',{'name':'不允许','password':'No-Secret-Here'},statuses=invalid)
    web=TestClient(main.app)
    assert web.get('/api/v1/users',headers={'Authorization':'Bearer '+admin,'x-devflow-platform':'1'}).status_code==401
    with mcp_db['factory']() as db:
        assert db.query(Task).count()==0


def test_original_validation_replay_and_versioned_task_lifecycle(accounts,mcp_db):
    _, token=accounts
    payload={'title':'新增派测功能','project_id':'p1','owner_team_id':'team1','type':'development',
             'assignee_id':'alice','acceptor_id':'admin','due_date':'2027-02-11'}
    task=post(token,'tasks.create','r1',payload)
    assert task['created_by']=='alice' and task['status']=='draft'
    replay=post(token,'tasks.create','r1',payload)
    assert replay['replayed'] and replay['status']=='done' and 'title' not in replay
    assert dispatch(token,'platform_receipt',{'request_id':'r1'})['data']['status']=='done'
    err=blocked(post,token,'tasks.create','r1',dict(payload,title='其他内容'),statuses=(409,))
    assert err.code=='IDEMPOTENCY_KEY_REUSED'
    ids={'ident':task['id']}
    stale=blocked(post,token,'tasks.update','stale',{'expected_version':2,'title':'冲突'},ids=ids,statuses=(409,))
    assert stale.code=='VERSION_CONFLICT'
    updated=post(token,'tasks.update','next',{'expected_version':1,'title':'已调整'},ids=ids)
    published=post(token,'tasks.publish','publish',{'expected_version':updated['version']},ids=ids)
    assert published['status']=='todo'
    assert get(token,'tasks.get',ids=ids)['title']=='已调整'
    assert len(get(token,'tasks.list',query={'mine':True,'date_field':'due_date','start':'2027-02-11','end':'2027-02-11'}))==1
    assert get(token,'tasks.list',query={'mine':True,'date_field':'due_date','start':'2027-02-12'})==[]
    with mcp_db['factory']() as db:
        assert db.query(Task).count()==1
        data=db.scalar(select(IdempotencyRecord).filter_by(tool='platform_execute',request_id='r1'))
        assert '新增派测功能' not in json.dumps(data.result,ensure_ascii=False)
        assert db.scalar(select(AuditEvent).filter_by(actor_id='alice',action='platform.tasks.create'))
        db.query(ProjectMember).filter_by(user_id='alice').delete()
        db.commit()
    blocked(get,token,'tasks.get',ids=ids,statuses=(404,403))
    blocked(post,token,'tasks.create','r1',payload,statuses=(409,403))


def test_employee_team_customer_git_and_leave_follow_real_account(accounts,mcp_db):
    admin, member = accounts
    person=post(admin,'users.create','person',{'username':'new-user','name':'新成员'})
    assert 'password_hash' not in person
    team=post(admin,'teams.create','team',{'name':'发布组'})
    post(admin,'teams.add_member','join',{'user_id':person['id'],'role':'member'},ids={'ident':team['id']})
    assert team['id'] not in {t['id'] for t in get(member,'teams.list')}
    project=post(admin,'projects.create','project',{'name':'交付','team_ids':[team['id']],'manager_ids':['admin']})
    customer=post(admin,'customers.create','customer',{'name':'客户一'})
    post(admin,'customers.link','link',{'customer_id':customer['id'],'git_branch':'main'},ids={'project_id':project['id']})
    ids={'project_id':project['id'],'customer_id':customer['id']}
    branch=post(admin,'git.branch','release',{'git_branch':'release'},ids=ids)
    assert branch['git_branch']=='release'
    blocked(post,member,'git.branch','hidden',{'git_branch':'bad'},ids=ids,statuses=(403,404))
    assert project['id'] not in {p['id'] for p in get(member,'projects.list')}
    record=post(member,'leave.create','holiday',{'kind':'vacation','start_date':'2097-01-01','end_date':'2097-01-05','reason':'私人备注'})
    assert record['user_id']=='alice'
    record=post(member,'leave.update','change',{'expected_version':1,'kind':'leave'},ids={'ident':record['id']})
    assert record['kind']=='leave'
    assert post(member,'leave.delete','done',ids={'ident':record['id']},query={'expected_version':2})['deleted']
    assert get(member,'leave.list')==[]


def test_revoked_grants_and_account_changes_cannot_read_replay(accounts,mcp_db):
    admin,member=accounts
    post(member,'account.language','language',{'locale':'en-US'})
    with mcp_db['factory']() as db:
        key=db.scalar(select(AgentCredential).where(AgentCredential.user_id=='alice',AgentCredential.all_projects))
        key.active=False
        db.commit()
    blocked(dispatch,member,'platform_receipt',{'request_id':'language'},statuses=(401,))
    blocked(post,member,'account.language','language',{'locale':'en-US'},statuses=(401,))
    blocked(dispatch,admin,'platform_receipt',{'request_id':'language'},statuses=(404,))


def test_attachment_chunks_keep_original_json_bytes_and_acl(accounts, mcp_db, monkeypatch):
    from task_center import api, files
    admin, member=accounts
    folder=mcp_db['tmp_path']
    (folder/'files').mkdir(exist_ok=True)
    for module in (files,api):
        monkeypatch.setattr(module,'DATA_DIR',folder)
    contents=('{"token": "这是一份文件", "note":"'+'a'*53270+'"}\n').encode()
    upload=dict(name='说明.json',base64=base64.b64encode(contents).decode())
    file=post(admin,'files.upload','attachment',body={'kind':'source'},file=upload)
    ids={'ident':file['id']}
    blocked(get,member,'files.download',ids=ids,statuses=(404,403))
    part=get(admin,'files.download',ids=ids)
    assert part['name']=='说明.json' and part['next_byte_offset']
    last=get(admin,'files.download',ids=ids,byte_offset=part['next_byte_offset'])
    assert last['next_byte_offset'] is None
    assert base64.b64decode(part['base64'])+base64.b64decode(last['base64'])==contents
    blocked(get,admin,'files.download',ids=ids,byte_offset=len(contents)+1,statuses=(422,))
    blocked(post,admin,'files.upload','bad-name',file=dict(upload,name='../file.json'),statuses=(422,))


def test_execution_details_delivery_review_and_test_ticket_from_plugin(accounts,mcp_db):
    from test_mcp import published_task
    from task_center.services import TaskService
    admin,member=accounts
    task=published_task(mcp_db,human_confirm=False)
    ident=task['id']
    assert get(member,'execution.get',ids={'task_id':ident})
    with mcp_db['factory']() as db:
        service=TaskService(db,mcp_db['alice'])
        work=service.action(ident,'start',{'expected_version':task['version']})
        submitted=service.action(ident,'submit',dict(expected_version=work['version'],summary='已通过验证'))
    ids=dict(ident=ident)
    delivery=get(admin,'tasks.deliveries',ids=ids)[0]
    accepted=post(admin,'tasks.accept','review',dict(expected_version=submitted['version'],delivery_id=delivery['id']),ids=ids)
    body=dict(expected_version=accepted['version'],assignee_id='alice')
    ticket=post(member,'tasks.dispatch_test','QA1',body,ids=ids)['ticket']
    assert ticket['status']=='todo' and ticket['assignee_id']=='alice'
    assert post(member,'tasks.dispatch_test','QA2',body,ids=ids)['ticket']['id']==ticket['id']
    assert get(admin,'tasks.get',ids=ids)['status']=='accepted'
    file=get(admin,'exports.download',query={'task_id':ident,'format':'xlsx'})
    assert base64.b64decode(file['base64']).startswith(b'PK')

def test_task_center_and_my_tasks_filters_match_member_view(accounts, mcp_db):
    from test_mcp import published_task
    admin,member=accounts
    future=published_task(mcp_db,title='后处理',human_confirm=False,due_date='2099-01-05')
    past=published_task(mcp_db,title='先处理',human_confirm=False,due_date='2099-01-04')
    with mcp_db['factory']() as db:
        db.get(Task,past['id']).due_date='2019-01-05'
        db.commit()
    unassigned=published_task(mcp_db,title='待认领',human_confirm=False,assignee_id=None)
    def rows(**kw):
        return [row['id'] for row in get(member,'tasks.list',query=kw)]
    assert rows(mine_view='pending',quick='overdue')==[past['id']]
    assert rows(mine_view='completed')==[]
    assert rows(quick='execution',sort_by='due_date',direction='desc')==[future['id'],past['id']]
    assert rows(quick='unassigned')==[unassigned['id']]
    assert rows(mine_view='all',sort_by='risk')[0]==past['id']
    assert rows(start='2099-01-05',end='2099-01-05')==[future['id']]
    blocked(get,member,'tasks.list',query={'quick':'bad'},statuses=(422,))


def test_find_operations_from_the_actual_page(accounts):
    admin, member = accounts
    def catalog(token, **args):
        return dispatch(token,'platform_catalog',args)['data']
    assert catalog(member)['pages']['/mine'] == '我的任务'
    mine = catalog(member, page='/mine', keyword='测试工单')
    assert {row['action'] for row in mine['items']} == {'tasks.dispatch_test'}
    assert mine['url'] == 'https://tasks.example.test/mine'
    assert '/tasks' in catalog(member, action='tasks.dispatch_test')['pages']
    assert catalog(member, page='/organization', module='users')['total'] < catalog(
        admin, page='/organization', module='users')['total']
    assert catalog(member, page='/leave', module='tasks')['total'] == 0
    assert 'users.create' not in {row['action'] for row in catalog(member,page='/organization')['items']}


def test_personal_card_follows_live_navigation_role(accounts,mcp_db):
    _, member=accounts
    def pages():
        return dispatch(member,'platform_catalog',{})['data']['pages']
    manager_pages={'/branches','/organization','/customers'}
    assert manager_pages.isdisjoint(pages())
    with mcp_db['factory']() as db:
        db.query(TeamMember).filter_by(user_id='alice').update({'role':'manager'})
        db.commit()
    assert manager_pages <= set(pages())
    with mcp_db['factory']() as db:
        db.query(TeamMember).filter_by(user_id='alice').update({'role':'member'})
        db.commit()
    assert manager_pages.isdisjoint(pages())


def test_gender_uses_account_authority(accounts):
    admin, member = accounts
    assert post(member, 'account.gender', 'own-gender', {'gender': 'female'})['gender'] == 'female'
    blocked(post, member, 'users.update', 'other-gender', {'gender': 'male'}, ids={'ident': 'bob'})
    assert post(admin, 'users.update', 'set-gender', {'gender': 'male'}, ids={'ident': 'bob'})['gender'] == 'male'
    assert post(member, 'account.gender', 'clear-gender', {'gender': None})['gender'] is None
