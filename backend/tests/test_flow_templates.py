import pytest
from test_mcp import mcp_db
from task_center.core.errors import AppError
from task_center.feature06 import invoke
from task_center.flow_templates import preview_flow
from task_center.models import Task

def test_flow(mcp_db):
    with mcp_db['factory']() as db:
        admin = mcp_db['admin']
        db.add(Task(id='root',project_id='p1',owner_team_id='team1',title='demo',
                    number='demo',created_by='admin',status='todo',acceptor_id='admin'))
        db.flush()
        a = dict(id='a',title='前端',role='开发',owner_id='alice',workspace='web',output='页面')
        b = dict(a,id='b',workspace='api')
        c = dict(a,id='c',owner_id='admin',review=True,after=['a','b'])
        def save(nodes, **kw):
            return invoke(db,admin,'save_flow',dict(project_id='p1',name='示例',nodes=nodes,**kw))
        for bad in [[dict(a,after=['c']),b,c],[a,b,dict(c,after=['a'])]]:
            with pytest.raises(AppError):
                save(bad,request_id='bad-flow')
        saved = save([a,b,c],request_id='good-flow')
        def preview(version):
            return preview_flow(db,admin,version,'p1','root')
        assert preview(saved['id'])['ready']
        assert not db.new and not db.dirty
        second = save([a,dict(b,workspace='web'),dict(c,owner_id='alice')],
                      previous=saved['id'],request_id='next-flow')
        assert not preview(saved['id'])['ready']
        gaps = str(preview(second['id'])['gaps'])
        assert 'workspace' in gaps and 'self_review' in gaps
        with pytest.raises(AppError):
            preview_flow(db,admin,second['id'],'p2','root')


def test_simulation_permissions_condition_and_mcp(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch, issue_credential
    from task_center.content06 import Revision
    from task_center.core.security import Principal
    with mcp_db['factory']() as db:
        admin = mcp_db['admin']
        db.add(Task(id='t',project_id='p1',owner_team_id='team1',title='demo',number='demo',
                    assignee_id='alice',created_by='admin',status='todo',acceptor_id='admin'))
        db.flush()
        nodes=[dict(id='a',title='整理',role='开发',output='结果',condition=dict(field='priority',value='urgent')),
               dict(id='b',title='验收',role='主管',owner_id='admin',output='结论',after=['a'],review=True)]
        args = dict(project_id='p1',task_id='t')
        plan = invoke(db,admin,'simulate_flow',dict(args,nodes=nodes))
        assert not plan['ready'] and {'a:manual_condition','a:owner'}<=set(plan['gaps'])
        assert not db.query(Revision).count()
        request = dict(project_id='p1',name='归档',nodes=nodes,request_id='new')
        with pytest.raises(AppError):
            invoke(db,mcp_db['alice'],'save_flow',request)
        version = invoke(db,admin,'save_flow',request)['id']
        db.commit()
        assert 'permission' in preview_flow(db,mcp_db['alice'],version,'p1','t')['gaps']
        with pytest.raises(AppError):
            preview_flow(db,Principal('bob','member','乙'),version,'p1','t')
        token = issue_credential(db,admin,dict(name='preview',user_id='admin',project_ids=['p1'],
            scopes=['tasks:read','tasks:manage']))['token']
    assert 'a:owner' in dispatch(token,'preview_flow',dict(args,template_version=version))['data']['gaps']
    with pytest.raises(AppError):
        dispatch(mcp_db['token'],'preview_flow',dict(args,template_version=version))


def test_branch_policy_and_version_conflict(mcp_db):
    with mcp_db['factory']() as db:
        admin = mcp_db['admin']
        db.add(Task(id='t',project_id='p1',owner_team_id='team1',title='demo',number='demo',
                    assignee_id='alice',created_by='admin',status='todo',acceptor_id='admin'))
        db.flush()
        a = dict(id='a',title='文件',role='整理',output='文档',queue='team1',fallback_id='alice')
        b = dict(a,id='b',owner_id='alice')
        end = dict(id='end',title='验收',role='主管',owner_id='admin',output='结论',after=['a','b'],
                   review=True,join='any')
        def save(request_id,**updates):
            return invoke(db,admin,'save_flow',dict(project_id='p1',nodes=[a,b,end],name='分支',
                           request_id=request_id,**updates))
        with pytest.raises(AppError):
            save('unsafe')
        end['unselected']='manual'
        first = save('first')
        assert preview_flow(db,admin,first['id'],'p1','t')['ready']
        second = save('second',previous=first['id'],enabled=False)
        assert not preview_flow(db,admin,second['id'],'p1','t')['ready']
        with pytest.raises(AppError) as conflict:
            save('third',previous=first['id'])
        assert conflict.value.status==409


def test_0036_roundtrip():
    from pathlib import Path
    from importlib.util import spec_from_file_location, module_from_spec
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import create_engine, inspect
    from task_center.content06 import Revision, Receipt
    path = Path(__file__).resolve().parents[1]/'migrations/versions/0036_feature06.py'
    spec = spec_from_file_location('migration06',path)
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.revision=='0036' and migration.down_revision=='0035'
    with create_engine('sqlite://').begin() as conn:
        migration.op = Operations(MigrationContext.configure(conn))
        migration.upgrade()
        for model in (Revision, Receipt):
            assert set(model.__table__.columns.keys())=={c['name'] for c in inspect(conn).get_columns(model.__tablename__)}
        migration.downgrade()
        assert not inspect(conn).get_table_names()


def test_conditional_instantiation_and_required_inputs(mcp_db):
    from test_mcp import published_task
    from test_orchestration import template, invoke as operate, act
    from task_center.execution_records import FlowRun
    root = published_task(mcp_db, priority='normal')
    policy = dict(frontend=dict(condition=dict(field='priority',value='normal')),
                  backend=dict(condition=dict(field='priority',value='high')))
    required = template(mcp_db,policy)
    with mcp_db['factory']() as db:
        plan = preview_flow(db,mcp_db['admin'],required,'p1',root['id'])
        assert not plan['ready'] and 'backend:manual_condition' in plan['gaps']
    policy['test'] = dict(join='any',unselected='manual')
    version = template(mcp_db,policy)
    args = dict(action='instantiate', target=version, request_id='choose-branch')
    ticket = operate(mcp_db,root,**args)
    assert [item['id'] for item in ticket['impact']['skipped']]==['backend']
    result = operate(mcp_db,root,confirmation=ticket['confirmation'],**args)
    with mcp_db['factory']() as db:
        run = db.get(FlowRun,root['id'])
        ids = run.children
        assert set(ids)=={'frontend','test','review'}
        assert run.snapshot['stages']==[['frontend'],['test'],['review']]
        assert result['published']==[ids['frontend']]
        assert db.get(Task,ids['test']).status=='draft'
        db.get(Task,ids['frontend']).status='accepted'
        db.commit()
    assert act(mcp_db,root,action='advance')['published']==[ids['test']]


def test_controlled_conditions_and_inactive_candidates(mcp_db):
    from task_center.models import User
    with mcp_db['factory']() as db:
        actor = mcp_db['admin']
        db.add(Task(id='t',project_id='p1',owner_team_id='team1',title='demo',number='N',
                    assignee_id='alice',created_by='admin',status='todo',acceptor_id='admin'))
        db.get(User,'alice').active = False
        db.flush()
        a = dict(id='a',title='文件',role='整理',output='文档',owner_id='alice')
        end = dict(id='end',title='验收',role='主管',owner_id='admin',output='结论',
                   after=['a'],review=True)
        def simulate(nodes):
            return invoke(db,actor,'simulate_flow',dict(project_id='p1',task_id='t',nodes=nodes))
        plan = simulate([a,end])
        assert 'a:owner' in plan['gaps'] and 'alice' not in plan['candidates']['a']
        for nodes in [[dict(a,condition=dict(field='priority',value='hgh')),end],
                      [dict(end,after=[])]]:
            with pytest.raises(AppError):
                simulate(nodes)


def test_mcp_finds_active_flow_version_and_prepares_only_authorized_sources(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch, issue_credential
    with mcp_db['factory']() as db:
        db.add(Task(id='src',project_id='p1',owner_team_id='team1',title='已验收',number='TT',
                    created_by='alice',status='accepted',assignee_id='alice'))
        db.flush()
        a=dict(id='a',title='整理',role='助理',output='纪要',owner_id='alice')
        end=dict(id='b',title='验收',role='主管',output='评语',owner_id='admin',review=True,after=['a'])
        saved=invoke(db,mcp_db['admin'],'save_flow',dict(project_id='p1',request_id='new',nodes=[a,end],name='演示'))
        token=issue_credential(db,mcp_db['admin'],dict(user_id='alice',name='plan',project_ids=['p1'],
                                                       scopes=['tasks:manage','tasks:read']))['token']
        db.commit()
    assert dispatch(token,'list_flow_templates',dict(project_id='p1'))['data']['items']==[
        dict(template_version=saved['id'],name='演示',version=1)]
    assert dispatch(token,'prepare_knowledge',dict(project_id='p1',source_id='src',source_version=1))['data']['symptom']=='已验收'
    with pytest.raises(AppError):
        dispatch(token,'list_flow_templates',dict(project_id='p2'))
    with pytest.raises(AppError):
        dispatch(token,'prepare_knowledge',dict(project_id='p2',source_id='src',source_version=1))
