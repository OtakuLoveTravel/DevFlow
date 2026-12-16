import pytest
from datetime import UTC, datetime
from test_mcp import mcp_db
from task_center.workflow_rules import RuleInput, save_rule, run_rule
from task_center.models import Project, Task
from sqlalchemy import select


def test_cycle(mcp_db):
    with mcp_db['factory']() as db:
        actor = mcp_db['admin']
        spec = RuleInput(project_id='p1', team_id='team1', title='demo', action='draft', hour=9)
        rule = save_rule(db, actor, spec)
        def tick(day, hour):
            return run_rule(db, rule.id, datetime(2026, 12, day, hour, tzinfo=UTC))
        assert tick(1, 0) is None
        assert tick(1, 1).status == 'created'
        assert tick(1, 2) is None
        db.get(Project, 'p1').status = 'paused'
        db.commit()
        assert tick(2, 1).status == 'paused'
        task, = db.scalars(select(Task))
        assert task.status == 'draft' and not task.ai_execution_confirmed


def test_timeout_and_revoke(mcp_db, monkeypatch):
    import httpx
    from task_center import workflow_rules
    from task_center.inbox import save_state, get_notifications
    from task_center.models import User
    from test_mcp import published_task
    published_task(mcp_db)
    calls = []
    def timeout(*args):
        calls.append(args)
        raise httpx.ReadTimeout('simulation')
    monkeypatch.setattr(workflow_rules, 'send_summary', timeout)
    monkeypatch.setenv('DEVFLOW_BOT_WECom'.upper(), 'fake')
    with mcp_db['factory']() as db:
        user = mcp_db['admin']
        save_state(db, user, 'preferences', dict(push=True, quiet_start=22, quiet_end=8))
        spec = RuleInput(title='demo', project_id='p1', channel='wecom', action='remind', hour=0)
        rule = save_rule(db, user, spec)
        def tick(day, hour):
            return run_rule(db, rule.id, datetime(2026, 12, day, hour, tzinfo=UTC))
        assert tick(1, 2).status == 'unknown'
        assert get_notifications(db, user, filter='unknown')['total'] == 1
        assert tick(2, 2).status == 'reminded'
        assert len(calls) == 1
        db.get(User, user.id).active = False
        db.commit()
        assert tick(3, 2).status == 'FORBIDDEN'
        assert not rule.enabled


def test_no_recursive_rule():
    with pytest.raises(ValueError):
        RuleInput(title='demo', project_id='p1', team_id='team1', action='draft', trigger='status')


def test_atomic_schedule(mcp_db):
    from task_center.feature03 import Shift, shift, schedule
    from task_center.core.errors import AppError
    from test_mcp import published_task
    a, b = [published_task(mcp_db, title=title) for title in ('one','two')]
    with mcp_db['factory']() as db:
        actor = mcp_db['admin']
        board = schedule(db, actor, 'p1', start='2026-12-31', end='2026-12-31')
        assert len(board['conflicts']) == 1
        conflict, = board['conflict_details']
        assert conflict['assignee_id'] == 'alice' and conflict['assignee_name']
        assert conflict['start'] == conflict['end'] == '2026-12-31'
        assert conflict['numbers'] == board['conflicts'][0]
        assert not schedule(db, actor, 'p1', start='2027-01-01')['conflict_details']
        data = Shift(project_id='p1', versions={a['id']:a['version'],b['id']:0}, days=1, reason='test')
        with pytest.raises(AppError):
            shift(db, actor, data)
        assert db.get(Task, a['id']).version == a['version']
        data.versions[b['id']] = b['version']
        assert shift(db, actor, data)['count'] == 2
        assert db.get(Task, a['id']).due_date == '2027-01-01'


def test_status_and_quiet_hours(mcp_db, monkeypatch):
    from task_center import workflow_rules
    from task_center.inbox import save_state, get_notifications
    from test_mcp import published_task
    sent = []
    monkeypatch.setattr(workflow_rules, 'send_summary', lambda channel, count: sent.append(count) or True)
    monkeypatch.setenv('DEVFLOW_BOT_FEISHU', 'fake')
    published_task(mcp_db, title='initial')
    with mcp_db['factory']() as db:
        actor = mcp_db['admin']
        save_state(db, actor, 'preferences', dict(push=True, quiet_start=22, quiet_end=8))
        spec = RuleInput(title='check', project_id='p1', action='remind', trigger='status', hour=0, channel='feishu')
        rule = save_rule(db, actor, spec)
        def tick(hour):
            return run_rule(db, rule.id, datetime(2026, 12, 1, hour, tzinfo=UTC))
        assert tick(15).status == 'deferred'
        assert get_notifications(db, actor, filter='reminder')['total'] == 1
        assert not sent
        assert tick(16).status == 'deferred'
        assert tick(17).status == 'deferred'
        morning = datetime(2026, 12, 2, 0, tzinfo=UTC)
        assert run_rule(db, rule.id, morning).status == 'sent'
        assert run_rule(db, rule.id, morning) is None
        for title in ['two', 'three']:
            published_task(mcp_db, title=title)
            assert run_rule(db, rule.id, morning).status == 'sent'
        assert sent == [1, 1, 1]


@pytest.mark.parametrize('channel,host', [('feishu','open.feishu.cn'), ('dingtalk','oapi.dingtalk.com'),
                                          ('wecom','qyapi.weixin.qq.com')])
def test_digest_transports(monkeypatch, channel, host):
    import httpx
    from task_center.workflow_rules import send_summary
    monkeypatch.setenv('DEVFLOW_BOT_' + channel.upper(), 'synthetic')
    def simulate(self, request):
        assert request.url.host == host and request.url.scheme == 'https'
        assert request.extensions['timeout']['read'] == 5
        assert b'synthetic' not in request.content
        return httpx.Response(200, json={'code':0} if channel == 'feishu' else {'errcode':0})
    monkeypatch.setattr(httpx.HTTPTransport, 'handle_request', simulate)
    assert send_summary(channel, 2)


def test_due_rule_priorities_and_days_match_preview(mcp_db):
    from task_center.workflow_rules import preview
    from test_mcp import published_task
    target = published_task(mcp_db, title='Important', priority='high')
    published_task(mcp_db,title='Normal',priority='normal')
    published_task(mcp_db,title='Later',priority='high',due_date='2027-01-01')
    clock = datetime(2026,12,29,1,tzinfo=UTC)
    with mcp_db['factory']() as db:
        user = mcp_db['alice']
        spec = RuleInput(project_id='p1',title='due',action='remind',trigger='due',lead_days=2,priority='high',mine=True)
        assert [row['id'] for row in preview(db,user,spec,clock)['matches']] == [target['id']]
        rule = save_rule(db,user,spec)
        assert run_rule(db,rule.id,clock).tasks == {target['id']:target['version']}
        assert run_rule(db,rule.id,clock) is None
        assert not preview(db,mcp_db['admin'],spec,clock)['matches']


def test_schedule_summary_links_match_selected_window(mcp_db):
    from task_center.feature03 import schedule
    from test_mcp import published_task
    for title in ('one','two','three'):
        published_task(mcp_db,title=title)
    with mcp_db['factory']() as db:
        result = schedule(db,mcp_db['admin'],'p1',start='2026-12-31',end='2026-12-31')
        assert result['summary'] == dict(tasks=3,affected_tasks=3,owners=1,overlaps=3)
        assert 'start=2026-12-31' in result['url']
        assert all(len(d['task_ids'])==2 for d in result['conflict_details'])
