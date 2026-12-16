"""F04. Exercise the onboarding example using temporary users and tasks only."""
from datetime import date

from task_center import quick_capture
from task_center.entrypoints.mcp.service import dispatch, issue_credential
from task_center.models import Task, User
from task_center.services import TaskService
from test_mcp import mcp_db, published_task
from test_today_plan import web

STORY = '明天下班前修复导出列顺序，张三处理，李四验收'


def test_support_note_suggest_verify_and_save_draft(web, mcp_db, monkeypatch):
    monkeypatch.setattr(quick_capture, 'today', lambda: date(2026, 12, 31))
    visible = published_task(mcp_db, title='修复导出列顺序错误')
    with mcp_db['factory']() as db:
        db.get(User, 'alice').name = '张三'
        db.get(User, 'admin').name = '李四'
        db.commit()
        secret = TaskService(db, mcp_db['admin']).create_task(dict(
            title='修复导出列顺序内部单', project_id='p1', owner_team_id='team1', type='bug'))
        token = issue_credential(db, mcp_db['alice'], dict(user_id='alice', project_ids=['p1'],
            name='personal', scopes=['workbench:read', 'tasks:read', 'tasks:create']))['token']
        count = db.query(Task).count()
    request = dict(text=STORY, project_id='p1')
    suggested = web.post('suggest', json=request).raise_for_status().json()
    assert suggested == dispatch(token, 'suggest_task_draft', request)['data']
    row = suggested['task']
    assert row == dict(title='修复导出列顺序', description=STORY, type='bug', priority='normal',
                       assignee_id='alice', acceptor_id='admin', project_id='p1',
                       owner_team_id='team1', due_date='2027-01-01')
    assert suggested['similar'] == [dict(id=visible['id'], number=visible['number'], title=visible['title'])]
    assert secret['id'] not in str(suggested) and secret['title'] not in str(suggested)
    assert suggested['missing'] == ['acceptance_criteria']
    payload = dict(tasks=[row], confirmed=False, request_id='first-draft')
    assert web.post('drafts', json=payload).status_code == 422
    with mcp_db['factory']() as db:
        assert db.query(Task).count() == count
    payload['confirmed'] = True
    saved = web.post('drafts', json=payload).raise_for_status().json()
    assert saved['items'][0]['status'] == 'draft'
    assert web.post('drafts', json=payload).json() == saved
    with mcp_db['factory']() as db:
        assert db.query(Task).count() == count + 1


def test_same_name_suggests_only_project_members_and_never_autoassigns(web, mcp_db):
    with mcp_db['factory']() as db:
        for user in ('alice','admin','bob'):
            db.get(User,user).name = '张三'
        db.commit()
    result = web.post('suggest',json=dict(text=STORY,project_id='p1')).raise_for_status().json()
    assert result['candidates'] == {'assignee_id':['admin','alice']}
    assert 'assignee_id' not in result['task'] and 'assignee_id' in result['missing']
    assert 'acceptor_id' not in result['task']
    assert 'bob' not in str(result)
    assert web.post('suggest',json=dict(text=STORY,project_id='p2')).status_code==403


def test_multiple_assignments_and_english_names_preserve_intent():
    people = [dict(name='张三',id='a'),dict(name='张三丰',id='b'),dict(name='李四',id='c')]
    day = date(2026,12,16)
    row = quick_capture.parse('调整模板，张三丰处理，李四验收。',people,day)
    assert row['assignee_id']=='b' and row['acceptor_id']=='c'
    assert row['title']=='调整模板'
    assert 'assignee_id' not in quick_capture.parse('导出模板，张三处理，李四处理',people,day)
    assert 'assignee_id' not in quick_capture.parse('导出模板，负责人张三丰子',people,day)
    en = quick_capture.parse('Fix export, assignee: Ana, reviewer: Joe',
                             [dict(name='Ana',id='x'),dict(name='Joe',id='y')],day)
    assert en['title']=='Fix export' and en['assignee_id']=='x' and en['acceptor_id']=='y'


def test_plugin_similar_tasks_respect_task_types_and_read_scope(mcp_db):
    visible = published_task(mcp_db, title='修复导出列顺序错误')
    with mcp_db['factory']() as db:
        for number, (scopes,types) in enumerate([(['tasks:read'],['bug']), ([],[])]):
            token = issue_credential(db, mcp_db['alice'], dict(user_id='alice', project_ids=['p1'],
                name='story'+str(number), task_types=types, scopes=['workbench:read','tasks:create',*scopes]))['token']
            result = dispatch(token,'suggest_task_draft',dict(text=STORY,project_id='p1'))['data']
            assert result['similar']==[]
            assert visible['id'] not in str(result) and visible['title'] not in str(result)
