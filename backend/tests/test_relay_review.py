"""浏览器同时通过列表与原链接确认同一条接力，复用真实登录和 CSRF。"""
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select

from task_center import devices
from task_center.entrypoints.mcp.models import AgentCredential
from task_center.models import Task, TaskEvent
from task_center.workbench_models import CodexRelay, TaskIntent
from test_codex_relay import BASE, chain, client, mcp_db, paired
from test_plugin_pairing import login
from test_mcp import published_task

LIST = BASE+'/relays?include_pending=true'
DECISION = dict(max_handoffs=1,duration_minutes=30)


def test_review_list_and_original_link_share_one_confirmation(client,chain,mcp_db):
    _,headers,device,task,_,path,_,status,_ = chain
    assert client.get(BASE+'/relays').json() == []
    response = client.get(LIST)
    item, = response.json()
    assert (item['state'],item['session_count'],item['task_status']) == ('pending',0,'todo')
    assert item['relay_id']==status()['relay_id'] and item['device_name']==device['name']
    assert (item['number'],item['title'])==(task['number'],task['title'])
    review=BASE+'/relays/'+item['relay_id']+'/review'
    original=client.get(path).json()
    detail=client.get(review)
    assert detail.json()==dict(original,id=item['relay_id'])
    with mcp_db['factory']() as db:
        row=db.get(CodexRelay,item['relay_id'])
        for secret in (original['id'],row.intent_digest):
            assert secret not in response.text+detail.text
    assert client.post(review+'/confirm',json=DECISION).status_code==403
    result=client.post(review+'/confirm',headers=headers,json=DECISION)
    assert result.status_code==200 and result.json()['state']=='authorized'
    assert client.get(LIST).json()==client.get(BASE+'/relays').json()
    for url in (path,review):
        assert client.post(url+'/confirm',headers=headers,json=DECISION).status_code==410


def test_other_user_cannot_read_or_confirm(client,chain):
    ident=chain[7]()['relay_id']
    other=login(client,'bob')
    review=BASE+'/relays/'+ident+'/review'
    assert client.get(LIST).json()==[]
    assert client.get(review).status_code==404
    assert client.post(review+'/confirm',headers=other,json=DECISION).status_code==404


@pytest.mark.parametrize('bad',['version','paused','expired','offline','revoked','wrong_device',
                               'wrong_task','wrong_key','wrong_user','wrong_action','project'])
def test_only_current_matching_requests_are_reviewable(client,chain,mcp_db,bad):
    ident=chain[7]()['relay_id']
    with mcp_db['factory']() as db:
        row=db.get(CodexRelay,ident)
        intent=db.get(TaskIntent,row.intent_digest)
        device=db.get(devices.Device,row.device_id)
        key=db.get(AgentCredential,row.credential_id)
        if bad=='version': db.get(Task,row.task_id).version+=1
        elif bad=='paused': device.paused=True
        elif bad=='expired': intent.expires_at=devices.timestamp(-1)
        elif bad=='offline': device.last_seen_at=devices.timestamp(-3600)
        elif bad=='revoked': key.active=False
        elif bad=='wrong_device': row.device_id='unknown'
        elif bad=='wrong_task': row.task_id=published_task(mcp_db,title='另一项请求')['id']
        elif bad=='wrong_key': row.credential_id=mcp_db['credential_id']
        elif bad=='wrong_user': intent.user_id='bob'
        elif bad=='wrong_action': intent.action='revoke'
        elif bad=='project': row.project_id='p2'
        db.commit()
    review=BASE+'/relays/'+ident+'/review'
    assert not any(item['state']=='pending' for item in client.get(LIST).json())
    assert 400<=client.get(review).status_code<500
    assert 400<=client.post(review+'/confirm',headers=chain[1],json=DECISION).status_code<500


def test_link_and_list_compete_under_one_lock(client,chain,mcp_db):
    ident=chain[7]()['relay_id']
    paths=[chain[5],BASE+'/relays/'+ident+'/review']
    def confirm(url):
        return client.post(url+'/confirm',headers=chain[1],json=DECISION).status_code
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(confirm,paths))==[200,410]
    with mcp_db['factory']() as db:
        assert len(list(db.scalars(select(TaskEvent).where(TaskEvent.action=='authorize_relay'))))==1


def test_pending_first_in_mixed_list_and_link_still_works(client,chain,mcp_db):
    from test_devices import call
    token,headers,_,_,proof,path,_,status,_ = chain
    first=status()['relay_id']
    assert client.post(path+'/confirm',headers=headers,json=DECISION).status_code==200
    second=published_task(mcp_db,title='新增待确认任务')
    ticket=call(token,'create_task_intent',action='authorize_relay',task_id=second['id'],
                expected_version=second['version'],workspace=proof)
    assert [r['relay_id'] for r in client.get(LIST).json()]==[ticket['relay_id'],first]
    assert [r['relay_id'] for r in client.get(BASE+'/relays').json()]==[first]
    review=BASE+'/relays/'+first+'/review'
    assert client.get(review).status_code==410
    assert client.post(review+'/confirm',headers=headers,json=DECISION).status_code==410


def test_pending_requires_logged_in_browser(client,chain):
    review=BASE+'/relays/'+chain[7]()['relay_id']+'/review'
    client.cookies.clear()
    assert client.get(LIST).status_code==401
    assert client.get(review).status_code==401
    assert client.post(review+'/confirm',headers=chain[1],json=DECISION).status_code==401
