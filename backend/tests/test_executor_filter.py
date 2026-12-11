from test_api import api_ctx

def new(c,title,assignee=None,collaborators=None):
    r=c.post('/api/v1/tasks',json={'title':title,'project_id':'project','owner_team_id':'team','assignee_id':assignee,'collaborator_ids':collaborators or []});assert r.status_code==200,r.text
    t=r.json();r=c.post('/api/v1/tasks/'+t['id']+'/publish',json={'expected_version':t['version']});assert r.status_code==200,r.text
    return r.json()

def test_executor_filter_includes_primary_and_shared_execution(api_ctx):
    c,login,_,_=api_ctx;login('admin');primary=new(c,'甲','alice');shared=new(c,'乙','bob',['alice']);other=new(c,'丙','bob');new(c,'待认领')
    result=c.get('/api/v1/tasks',params={'assignee_id':'alice'});assert result.status_code==200
    assert {t['id'] for t in result.json()}=={primary['id'],shared['id']}
    assert c.get('/api/v1/tasks',params={'assignee_id':'unknown'}).json()==[]
    assert len(c.get('/api/v1/tasks',params={'assignee_id':''}).json())==4

def test_executor_filter_combines_keyword_status_and_my_scope(api_ctx):
    c,login,_,_=api_ctx;login('admin');shared=new(c,'联合开发','bob',['alice']);new(c,'独立开发','bob');new(c,'本人工作','alice');login('alice')
    result=c.get('/api/v1/tasks',params={'assignee_id':'bob','mine':'true','q':'开发','status':'todo'});assert result.status_code==200
    assert [t['id'] for t in result.json()]==[shared['id']]
    assert c.get('/api/v1/tasks',params={'assignee_id':'bob','project_id':'secret'}).json()==[]
