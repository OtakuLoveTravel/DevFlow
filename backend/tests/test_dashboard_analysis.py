from test_api import api_ctx,make_task
from task_center.models import Task,Project,ProjectMember
from sqlalchemy import select


def configured(monkeypatch):
    import task_center.dashboard_analysis as module
    monkeypatch.setattr(module,'model_config',lambda db:{'default_provider':'openai','default_model':'test','max_concurrency':2})
    monkeypatch.setattr(module,'resolve_provider',lambda c,n=None,m=None:({'name':'openai','base_url':'https://model.example/v1'},'test'))
    return module


def test_analysis_uses_authorized_aggregates_only_and_no_tools(api_ctx,monkeypatch):
    c,login,factory,_=api_ctx;login('admin');task=make_task(c)
    with factory() as db:
        row=db.get(Task,task['id']);row.status='todo';row.title='NEVER_SEND_TITLE_PASSWORD';row.description='NEVER_SEND_SOURCE';db.commit()
    module=configured(monkeypatch);calls=[]
    def stream(config,provider,model,messages,**kwargs):
        calls.append((messages,kwargs));yield {'type':'text_delta','text':'本周可以先把待办确认好。'}
    monkeypatch.setattr(module,'stream_provider',stream)
    result=c.post('/api/v1/dashboard/analysis',json={'project_id':'project'})
    assert result.status_code==200,result.text
    assert result.json()['source']=='llm' and '待办' in result.json()['text']
    assert calls and calls[0][1]['tools'] is False
    assert 'NEVER_SEND' not in str(calls) and 'server_password' not in str(calls)


def test_analysis_empty_or_ungranted_scope_never_calls_model(api_ctx,monkeypatch):
    c,login,_,_=api_ctx;login('alice');module=configured(monkeypatch)
    def stream(*args,**kwargs):raise AssertionError('must not call provider')
    monkeypatch.setattr(module,'stream_provider',stream)
    assert c.post('/api/v1/dashboard/analysis',json={'project_id':'secret'}).status_code==403
    empty=c.post('/api/v1/dashboard/analysis',json={'project_id':'project'})
    assert empty.status_code==200 and empty.json()['source']=='facts'


def test_analysis_model_failure_does_not_expose_upstream_error(api_ctx,monkeypatch):
    from task_center.core.errors import AppError
    c,login,_,_=api_ctx;login('admin');make_task(c);module=configured(monkeypatch)
    def stream(*args,**kwargs):raise AppError('MODEL_REQUEST_FAILED','raw SECRET endpoint detail',502);yield
    monkeypatch.setattr(module,'stream_provider',stream)
    result=c.post('/api/v1/dashboard/analysis',json={})
    assert result.status_code==502 and 'SECRET' not in result.text


def test_analysis_revoked_project_during_generation_discards_result(api_ctx,monkeypatch):
    c,login,factory,_=api_ctx;login('admin');task=make_task(c)
    with factory() as db:db.get(Task,task['id']).status='todo';db.commit()
    login('alice');module=configured(monkeypatch)
    def stream(*args,**kwargs):
        with factory() as db:
            row=db.scalar(select(ProjectMember).where(ProjectMember.project_id=='project',ProjectMember.user_id=='alice'));db.delete(row);db.commit()
        yield {'type':'text_delta','text':'must not expose after revoke'}
    monkeypatch.setattr(module,'stream_provider',stream)
    result=c.post('/api/v1/dashboard/analysis',json={'project_id':'project'})
    assert result.status_code==403 and 'must not expose' not in result.text


def test_analysis_excludes_paused_projects_and_future_completions(api_ctx,monkeypatch):
    import json
    from datetime import datetime,timedelta,timezone
    c,login,factory,_=api_ctx;login('admin');task=make_task(c);module=configured(monkeypatch);seen=[]
    with factory() as db:
        row=db.get(Task,task['id']);row.status='accepted';row.accepted_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat();db.commit()
    def stream(config,provider,model,messages,**kwargs):
        seen.append(json.loads(messages[-1]['content']));yield {'type':'text_delta','text':'测试分析'}
    monkeypatch.setattr(module,'stream_provider',stream)
    assert c.post('/api/v1/dashboard/analysis',json={}).status_code==200
    assert sum(w['completed'] for w in seen[0]['weekly_trend'])==0
    with factory() as db:db.get(Project,'project').status='paused';db.commit()
    assert c.post('/api/v1/dashboard/analysis',json={}).json()['source']=='facts'
    assert len(seen)==1
