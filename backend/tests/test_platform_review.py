"""本人确认保留原有网页会话、实时授权和一次性结果。"""
import json
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from task_center import main
from task_center.entrypoints.mcp.models import AgentCredential, IdempotencyRecord
from task_center.entrypoints.mcp.service import dispatch
from task_center.models import User
from test_mcp import mcp_db
from test_platform_actions import accounts, blocked, post


def session(name):
    client = TestClient(main.app)
    result = client.post('/api/v1/auth/login', json={
        'identifier':name+'@test.local', 'password':'Admin123!' if name=='admin' else 'Member123!'})
    client.headers['x-csrf-token'] = result.json()['csrf_token']
    return client


def path(pending):
    assert pending['status']=='pending'
    url = urlsplit(pending['url'])
    assert url.path.startswith('/platform-review/') and not url.query
    return '/api/v1/platform-reviews/'+url.path.split('/')[-1]


def test_password_only_sent_to_owner_and_once(accounts,mcp_db):
    admin, member=accounts
    created=post(admin,'users.reset_password','reset',ids={'ident':'bob'})
    url=path(created)
    assert TestClient(main.app).get(url).status_code==401
    assert session('alice').get(url).status_code==404
    blocked(dispatch,member,'platform_receipt',{'request_id':'reset'},statuses=(404,))
    owner=session('admin')
    before=owner.get(url).json()
    assert before['ids']=={'ident':'bob'} and before['action']=='users.reset_password'
    yes={'decision':'approve'}
    assert owner.post(url,json=yes,headers={'x-csrf-token':'bad'}).status_code==403
    assert owner.post(url,json={**yes,'ids':{'ident':'alice'}}).status_code==422
    response=owner.post(url,json=yes)
    assert response.status_code==200 and response.headers['cache-control']=='no-store'
    password=response.json()['result']['temp_password']
    assert password and response.json()['result']['user']['id']=='bob'
    assert owner.post(url,json=yes).status_code==409
    info=dispatch(admin,'platform_receipt',{'request_id':'reset'})['data']
    assert info['status']=='done' and password not in str(info)
    with mcp_db['factory']() as db:
        record=db.get(IdempotencyRecord,url.split('/')[-1])
        assert password not in json.dumps(record.result) and 'payload' not in record.result


def test_only_requested_fields_can_be_filled_on_web(accounts,mcp_db):
    admin,member=accounts
    body=dict(name='新同事',username='newmember')
    url=path(post(admin,'users.create','private',body,private_fields=['password']))
    client=session('admin')
    data=client.get(url).json()
    assert data['body']==body and data['private_fields']==['password']
    assert client.post(url,json={'decision':'approve','secrets':{'role':'admin'}}).status_code==422
    assert client.post(url,json={'decision':'approve'}).status_code==422
    approved=client.post(url,json={'decision':'approve','secrets':{'password':'TestAccount!'}})
    assert approved.status_code==200 and approved.json()['result']['username']=='newmember'
    personal=path(post(member,'account.password','change'))
    client=session('alice')
    assert client.get(personal).json()['private_fields']==['current_password','new_password']
    assert client.post(personal,json={'decision':'deny'}).json()['status']=='declined'
    assert client.post(personal,json={'decision':'approve'}).status_code==409
    with mcp_db['factory']() as db:
        assert all('payload' not in r.result and 'TestAccount!' not in str(r.result)
                   for r in db.scalars(select(IdempotencyRecord)))


@pytest.mark.parametrize('reason',['role','revoked','expired'])
def test_review_rechecks_authority_and_expiry(accounts,mcp_db,reason):
    admin,_=accounts
    url=path(post(admin,'users.reset_password','reset',ids={'ident':'bob'}))
    client=session('admin')
    with mcp_db['factory']() as db:
        row=db.get(IdempotencyRecord,url.split('/')[-1])
        if reason=='role':
            db.get(User,'admin').role='member'
        elif reason=='revoked':
            db.get(AgentCredential,row.credential_id).active=False
        else:
            row.result={**row.result,'expires_at':'2000-01-01'}
        db.commit()
    assert client.post(url,json={'decision':'approve'}).status_code in (403,404,410)
    with mcp_db['factory']() as db:
        assert not db.get(User,'bob').must_change_password


def test_original_approval_pages_cannot_be_confirmed_by_agent(accounts):
    _,member=accounts
    pending=post(member,'pairing.approve','new-device',ids={'ident':'abc'})
    client=session('alice')
    url=path(pending)
    assert client.get(url).json()['native_url']=='/automation?device=abc'
    assert client.post(url,json={'decision':'approve'}).status_code==409
    blocked(dispatch,member,'platform_execute',dict(action='reviews.approve',request_id='forged'),statuses=(422,))

def test_deployments_use_real_project_roles_and_protect_credentials(accounts,mcp_db,monkeypatch):
    from cryptography.fernet import Fernet
    from test_platform_actions import get
    monkeypatch.setenv('TASK_CENTER_MAIL_MASTER_KEY',Fernet.generate_key().decode())
    admin,member=accounts
    customer=post(admin,'customers.create','customer',{'name':'测试现场'})
    post(admin,'customers.link','link',{'customer_id':customer['id'],'git_branch':'main'},ids={'project_id':'p1'})
    body=dict(project_id='p1',customer_id=customer['id'],implementation_owner_ids=['alice'],
              deployer_ids=['alice'],name='测试环境',environment='test')
    pending=post(admin,'deployments.create','new-site',body,private_fields=['server_password'])
    result=session('admin').post(path(pending),json={'decision':'approve','secrets':{'server_password':'PrivateEntry!'}})
    assert result.status_code==200
    ids={'ident':result.json()['result']['id']}
    record=get(member,'deployments.get',ids=ids)
    assert record['has_server_password'] and 'PrivateEntry!' not in str(record)
    updated=post(member,'deployments.update','deployed',dict(expected_version=record['version'],status='deployed'),ids=ids)
    assert updated['status']=='deployed'
    blocked(post,member,'deployments.update','add',dict(expected_version=updated['version'],deployer_ids=['bob']),ids=ids)
    pending=post(member,'deployments.reveal','secret',{'kind':'server'},ids=ids)
    result=session('alice').post(path(pending),json={'decision':'approve'})
    assert result.json()['result']=={'password':'PrivateEntry!'}
    assert 'PrivateEntry!' not in str(dispatch(member,'platform_receipt',{'request_id':'secret'}))
    clear=post(member,'deployments.update','clear-server',{'expected_version':updated['version']},ids=ids,
               private_fields=['server_password'])
    cleared=session('alice').post(path(clear),json={'decision':'approve','secrets':{'server_password':None}})
    assert cleared.status_code==200 and not get(member,'deployments.get',ids=ids)['has_server_password']


def test_project_member_reads_customer_summary_without_privileged_component_access(accounts, mcp_db):
    from test_platform_actions import get
    from test_plugin_workspace_sections import provision, read

    admin, member = accounts
    customer = post(admin, 'customers.create', 'customer', {'name': '客户甲'})
    post(admin, 'customers.link', 'link', {'customer_id': customer['id']}, ids={'project_id': 'p1'})
    filters = {'project_id': 'p1', 'customer_id': customer['id']}
    record = post(admin, 'deployments.create', 'deploy', dict(
        filters, name='应用服务', server_ip='192.0.2.8', server_username='private-account', notes='private-notes'))
    ids = {'ident': record['id']}
    summary = get(member, 'deployments.get', ids=ids)
    assert summary['can_edit'] is False and 'private-' not in str(summary)
    assert get(member, 'deployments.list', query=filters) == [summary]
    assert get(member, 'deployments.components', ids={'project_customer_id': record['project_customer_id']}) == [summary]
    blocked(post, member, 'deployments.update', 'edit', {'expected_version': 1, 'status': 'deployed'}, ids=ids)
    preview = read(provision(mcp_db), 'deployments')['items']
    assert [item['title'] for item in preview] == ['应用服务']
    assert '192.0.2.8' not in str(preview) and 'private-' not in str(preview)


def test_only_explicitly_requested_deployment_passwords_can_be_cleared(accounts):
    admin,_=accounts
    client=session('admin')
    # 只在确实需要填密码时收集私密输入，空值不能当成批量清除指令。
    url=path(post(admin,'users.update','update-user',{'name':'成员乙'},ids={'ident':'bob'},private_fields=['password']))
    response=client.post(url,json={'decision':'approve','secrets':{'password':None}})
    assert response.status_code==422


def test_account_grant_cannot_approve_execution_for_itself(accounts,mcp_db):
    from test_mcp import published_task
    from test_platform_actions import get
    _,member=accounts
    task=published_task(mcp_db,human_confirm=False)
    ids={'ident':task['id']}
    data={'expected_version':task['version'],'ai_execution_confirmed':True,'ai_instructions':'核对本任务并验证交付'}
    url=path(post(member,'tasks.set_ai_execution','allow',body=data,ids=ids))
    assert not get(member,'tasks.get',ids=ids)['ai_execution_confirmed']
    client=session('alice')
    assert client.get(url).json()['body']==data
    approved=client.post(url,json={'decision':'approve'})
    assert approved.status_code==200 and get(member,'tasks.get',ids=ids)['ai_execution_confirmed']


def test_personal_work_needs_one_owner_confirmation_and_no_execution_grant(accounts,mcp_db):
    from test_mcp import published_task
    from test_platform_actions import get
    _,member=accounts
    task=published_task(mcp_db,human_confirm=False,assignee_id=None)
    ids={'ident':task['id']}
    queue=get(member,'tasks.list',query={'mine_view':'claimable'})
    assert [row['id'] for row in queue]==[task['id']]
    client=session('alice')
    for action, fields, status in [('claim_start',{},'in_progress'),('submit_own',{'summary':'本人提交成果'},'pending_review')]:
        data={'expected_version':task['version'],**fields}
        url=path(post(member,'tasks.'+action,action,body=data,ids=ids))
        assert get(member,'tasks.get',ids=ids)['status']==task['status']
        assert session('admin').get(url).status_code==404
        approved=client.post(url,json={'decision':'approve'})
        assert approved.status_code==200,approved.text
        task=get(member,'tasks.get',ids=ids)
        assert task['status']==status and not task['ai_execution_confirmed']
        assert not get(member,'tasks.list',query={'mine_view':'claimable'})
    for operation in ('tasks.claim_start','tasks.submit_own','tasks.record_completed','tasks.add_todo'):
        catalog=dispatch(member,'platform_catalog',{'action':operation})['data']
        assert 'request_id' not in catalog['body']['required']
    url=path(post(member,'tasks.add_todo','first-todo',body={'project_id':'p1','title':'本人核对结算'}))
    assert not any(r['title']=='本人核对结算' for r in get(member,'tasks.list'))
    assert session('admin').get(url).status_code==404
    task=client.post(url,json={'decision':'approve'}).json()['result']
    assert task['status']=='todo' and task['assignee_id']==task['acceptor_id']=='alice'
    assert not task['ai_execution_confirmed']
    body={'project_id':'p1','title':'补录本人已做完的事'}
    url=path(post(member,'tasks.record_completed','manual',body=body))
    result=client.post(url,json={'decision':'approve'}).json()['result']
    assert result['recorded_by_self'] and not result['accepted_at'] and not result['ai_execution_confirmed']


def test_owner_can_continue_all_stages_from_plugin_without_granting_execution(accounts,mcp_db):
    from test_mcp import published_task
    from test_platform_actions import get
    _,member=accounts
    client=session('alice')
    task=published_task(mcp_db,type='requirement',human_confirm=False,acceptor_id='alice')
    def approved(pending):
        result=client.post(path(pending),json={'decision':'approve'})
        assert result.status_code==200,result.text
        return result.json()['result']
    for stage in ('development','test','operations'):
        ids={'ident':task['id']}
        submitted=approved(post(member,'tasks.submit_own','submit-'+stage,
            dict(expected_version=task['version'],summary='提交本轮结果'),ids=ids))
        delivery=get(member,'tasks.deliveries',ids=ids)[0]
        source=post(member,'tasks.accept','accept-'+stage,
            dict(expected_version=submitted['version'],delivery_id=delivery['id']),ids=ids)
        data={'expected_version':source['version'],'assignee_id':'alice'}
        if stage=='operations':
            data['test_passed']=True
        sent=post(member,'tasks.dispatch_'+stage,'send-'+stage,data,ids=ids)
        task=(sent if stage=='test' else approved(sent))['ticket']
        assert task['workflow_stage']==stage and not task['ai_execution_confirmed']
        assert task['status']=='todo' and not task['actual_release_at']


def test_expired_confirmation_drops_its_payload_and_cannot_reopen(accounts,mcp_db):
    admin,_=accounts
    url=path(post(admin,'users.create','old',{'name':'待确认成员'},private_fields=['password']))
    with mcp_db['factory']() as db:
        record=db.get(IdempotencyRecord,url.rsplit('/',1)[1])
        record.result={**record.result,'expires_at':'2020-01-01'}
        db.commit()
    assert dispatch(admin,'platform_receipt',{'request_id':'old'})['data']['status']=='expired'
    with mcp_db['factory']() as db:
        assert 'payload' not in db.get(IdempotencyRecord,record.id).result
    assert session('admin').get(url).status_code==410
