import pytest
from test_mcp import mcp_db
from task_center.core.errors import AppError
from task_center.feature06 import invoke
from task_center.models import Task, Customer, ProjectCustomer


def test_review_source_and_customer(mcp_db):
    with mcp_db['factory']() as db:
        def call(name, actor='alice', **kw):
            return invoke(db, mcp_db[actor], name, dict(project_id='p1', **kw))
        for cid in ['a','b']:
            db.add(Customer(id=cid,name=cid))
            db.flush()
            db.add(ProjectCustomer(project_id='p1',customer_id=cid))
            db.add(Task(id=cid,project_id='p1',owner_team_id='team1',customer_id=cid,
                        title='导出乱码',fields={'applies':'V1'},number=cid,created_by='alice',status='accepted'))
        db.flush()
        assert len(call('search_similar_tasks',query='乱码',customer_id='a')['items']) == 1
        assert call('search_similar_tasks',query='乱码',customer_id='a',applies='v1')['items'][0]['id']=='a'
        assert not call('search_similar_tasks',query='乱码',customer_id='a',applies='v2')['items']
        draft = call('save_knowledge_draft',source_id='a',source_version=1,request_id='save-001',
                     symptom='导出乱码',cause='编码',solution='UTF-8',verification='回读',caution='备份',applies='v1')
        query = dict(query='乱码',customer_id='a')
        assert not call('search_knowledge',**query)['items']
        review = dict(entry_id=draft['id'],decision='publish',request_id='publish-001')
        with pytest.raises(AppError):
            call('review_knowledge',**review)
        call('review_knowledge','admin',**review)
        assert call('search_knowledge',**query)['items'][0]['solution'] == 'UTF-8'
        assert not call('search_knowledge',query='乱码',customer_id='b')['items']
        db.delete(db.get(Task,'a'))
        db.flush()
        assert not call('export_knowledge',**query)['items']


def test_mcp_review_replay_revoke_and_expiry(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch, issue_credential
    from task_center.models import ProjectMember
    from task_center import knowledge
    from datetime import datetime, timezone, timedelta
    with mcp_db['factory']() as db:
        db.add(Task(id='src',project_id='p1',owner_team_id='team1',title='合成案例',number='S1',
                    status='accepted',created_by='alice',assignee_id='alice'))
        db.commit()
        token = issue_credential(db,mcp_db['admin'],dict(user_id='alice',name='case',
            project_ids=['p1'],scopes=['tasks:manage','tasks:read','tasks:create']))['token']
    draft = dict(project_id='p1',source_id='src',source_version=1,request_id='case-01',
        symptom='乱码',cause='编码',solution='UTF-8',verification='回读',caution='备份',applies='v1')
    saved = dispatch(token,'save_knowledge_draft',draft)
    assert dispatch(token,'save_knowledge_draft',draft)==saved
    with mcp_db['factory']() as db:
        review = invoke(db,mcp_db['admin'],'review_knowledge',dict(project_id='p1',request_id='review',
            entry_id=saved['data']['id'],decision='publish',days=1))
        db.commit()
    query = dict(project_id='p1',query='乱码')
    assert dispatch(token,'search_knowledge',query)['data']['items'][0]['version']==2
    with mcp_db['factory']() as db:
        def call(name,**args):
            return invoke(db,mcp_db['alice'],name,dict(project_id='p1',**args))
        call('knowledge_feedback',request_id='f1',entry_id=review['id'],action='cite')
        assert call('knowledge_inbox')['items'][0]['feedback'][0]['action']=='cite'
        with monkeypatch_clock(knowledge,datetime.now(timezone.utc)+timedelta(days=2)):
            assert call('export_knowledge')['items']==[]
            assert call('knowledge_inbox')['items'][0]['state']=='expired'
            renewed = invoke(db,mcp_db['admin'],'review_knowledge',dict(project_id='p1',request_id='renew',
                entry_id=review['id'],decision='publish'))
            assert renewed['version']==3
            assert len(call('search_knowledge')['items'])==1
        db.query(ProjectMember).filter_by(user_id='alice').delete()
        db.commit()
    for name,args in [('save_knowledge_draft',draft),('search_knowledge',query)]:
        with pytest.raises(AppError):
            dispatch(token,name,args)


def monkeypatch_clock(module,value):
    from unittest.mock import patch
    class Clock:
        @staticmethod
        def now(tz):
            return value
    return patch.object(module,'datetime',Clock)


def test_exact_applicable_version(mcp_db):
    with mcp_db['factory']() as db:
        for version in ('v1','v10','v1.1'):
            db.add(Task(id=version,project_id='p1',owner_team_id='team1',title='导出乱码',
                        number=version,created_by='alice',status='accepted'))
            db.flush()
            draft = invoke(db,mcp_db['alice'],'save_knowledge_draft',dict(project_id='p1',
                request_id='draft-'+version,source_id=version,source_version=1,symptom='乱码',
                cause='编码',solution='UTF-8',verification='回读',caution='备份',applies=version))
            invoke(db,mcp_db['admin'],'review_knowledge',dict(project_id='p1',
                request_id='publish-'+version,entry_id=draft['id'],decision='publish'))
        for name in ('search_knowledge','export_knowledge','knowledge_inbox'):
            for text,expected in [('v1',{'v1'}),(' V1 ',{'v1'}),('v10',{'v10'}),('v',set()),
                                  ('',{'v1','v1.1','v10'})]:
                result = invoke(db,mcp_db['alice'],name,dict(project_id='p1',applies=text))
                assert {r['applies'] for r in result['items']}==expected


def test_accepted_delivery_prefill_and_retraction(mcp_db):
    from task_center.models import Delivery, TaskReview
    with mcp_db['factory']() as db:
        db.add(Task(id='ticket',project_id='p1',owner_team_id='team1',title='乱码',number='T',
                    status='accepted',created_by='alice'))
        db.flush()
        db.add(Delivery(id='d1',task_id='ticket',version=1,created_by='alice',
                        summary='使用 UTF-8',test_evidence='中文回读一致'))
        db.flush()
        db.add(TaskReview(id='r',task_id='ticket',delivery_id='d1',reviewer_id='admin',result='accept'))
        db.flush()
        args = dict(project_id='p1',source_id='ticket',source_version=1)
        fields = invoke(db,mcp_db['alice'],'prepare_knowledge',args)
        assert fields['solution']=='使用 UTF-8' and fields['verification']=='中文回读一致'
        fields.update(caution='备份',applies='1',cause='错误编码')
        draft = invoke(db,mcp_db['alice'],'save_knowledge_draft',dict(**args,**fields,request_id='d'))
        invoke(db,mcp_db['admin'],'review_knowledge',dict(project_id='p1',request_id='r',
               entry_id=draft['id'],decision='publish'))
        assert invoke(db,mcp_db['alice'],'search_knowledge',dict(project_id='p1'))['items'][0]['delivery_id']=='d1'
        db.delete(db.get(TaskReview,'r'))
        db.flush()
        assert not invoke(db,mcp_db['alice'],'search_knowledge',dict(project_id='p1'))['items']


def test_stale_case_can_be_rebuilt_without_leaking_previous_text(mcp_db):
    with mcp_db['factory']() as db:
        task = Task(id='t',project_id='p1',owner_team_id='team1',title='导出数据乱码',number='N',
                    created_by='alice',status='accepted',fields={'actual':'编码异常','cause':'旧规则'})
        db.add(task)
        db.flush()
        def call(name,**data):
            return invoke(db,mcp_db['alice'],name,dict(project_id='p1',**data))
        assert call('search_similar_tasks',query='导出乱码')['items'][0]['number']=='N'
        saved = call('save_knowledge_draft',request_id='one',source_id='t',source_version=1,
                     symptom='旧现象',cause='旧原因',solution='旧方案',verification='旧验证',caution='备份',applies='v1')
        task.version=2
        db.flush()
        assert not call('knowledge_inbox')['items']
        prepared = call('prepare_knowledge',source_id='t',source_version=2)
        assert prepared['previous']==saved['id'] and '旧方案' not in str(prepared)
        assert prepared['symptom']=='编码异常'
        prepared.update(solution='新方案',verification='验证',caution='备份',applies='v2')
        assert call('save_knowledge_draft',request_id='two',source_id='t',source_version=2,**prepared)['version']==2
