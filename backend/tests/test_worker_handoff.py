"""新会话仅写项目内成果，平台同步由调度器完成。"""
import json
from pathlib import Path

import pytest

from test_agent_runner import setup_runner, run, commit, evidence


def test_development_prompt_contains_only_business_task_information(handoff):
    r, p, _, _, _ = handoff
    p.task.update(description='需要恢复两轮对话草稿', acceptance_criteria='人工值不得覆盖')
    job = r.state['jobs']['t1']
    job['snapshot'] = p.task
    prompt = r.prompt(job)
    assert '开发任务' in prompt and p.task['ai_instructions'] in prompt
    assert '需要恢复两轮对话草稿' in prompt and '人工值不得覆盖' in prompt
    assert job['run_id'] not in prompt and job['directory'] not in prompt
    assert 'devflow_worker.py' not in prompt and 'result.json' not in prompt


@pytest.fixture
def handoff(setup_runner):
    r, p, repo, clock = setup_runner
    (repo/'.git/info/exclude').write_text('.agent-tmp/\n')
    commit(repo, '初始：基线')
    r.config['worker_handoff'] = True
    d = run(r.scan())['dispatches'][0]
    run(r.attach('t1', d['run_id'], 'thread'))
    root = repo/'.agent-tmp/devflow'/d['run_id']
    return r, p, repo, clock, root


def outcome(root, sha, **changes):
    assignment = json.loads((root/'assignment.json').read_text())
    data = {**evidence(sha), 'status':'completed', 'run_id':assignment['run_id'],
            'thread_id':'thread', 'requirements_sha256':assignment['requirements_sha256'], **changes}
    (root/'result.json').write_text(json.dumps(data))


def test_scheduler_submits_project_local_outcome_once(handoff):
    r, p, repo, _, root = handoff
    outcome(root, commit(repo))  # worker不接触平台、Key或中央状态。
    result = run(r.scan())
    assert result['submitted'][0]['task_id'] == 't1'
    assert r.state['jobs']['t1']['state'] == 'pending_review'
    assert run(r.scan())['submitted'] == []
    assert len([n for n, _ in p.calls if n == 'submit_result']) == 1


def test_scheduler_clears_previous_block_when_new_worker_is_attached(handoff):
    r, p, _, _, _ = handoff
    reports = [a for n,a in p.calls if n=='update_progress']
    assert reports[-1]['blocked_reason'] == '' and reports[-1]['blocked_until'] is None
    assert reports[-1]['progress'] == 0


@pytest.mark.parametrize('changes', [
    {'run_id':'foreign'}, {'thread_id':'foreign'}, {'requirements_sha256':'stale'},
    {'verification_rounds':[{'exit_code':1}]}, {'commit_sha':'invalid'},
])
def test_invalid_local_outcome_never_submitted(handoff, changes):
    r, p, repo, _, root = handoff
    outcome(root, commit(repo), **changes)
    result = run(r.scan())
    assert result['issues'] and not result['submitted']
    assert not any(n == 'submit_result' for n, _ in p.calls)
    assert r.state['jobs']['t1']['quarantined']


@pytest.mark.parametrize('reason', ['revoked', 'network', 'paused'])
def test_control_fails_closed_on_revocation_outage_or_pause(handoff, reason):
    r, p, _, clock, root = handoff
    assert json.loads((root/'control.json').read_text())['allowed'] is True
    if reason == 'revoked': p.task['ai_execution_confirmed'] = False
    elif reason == 'paused': r.config['paused'] = True
    else:
        async def offline(*_): raise TimeoutError()
        p.call = offline
    run(r.supervise())
    assert json.loads((root/'control.json').read_text())['allowed'] is False


def test_offline_worker_guard_stops_on_expired_or_foreign_control(handoff):
    from task_center.agent_runner.worker import check_assignment, WorkerStopped
    _, _, repo, clock, root = handoff
    assert check_assignment(root/'assignment.json', repo, 'thread', now=clock[0])['task']['title'] == '开发任务'
    with pytest.raises(WorkerStopped): check_assignment(root/'assignment.json', repo, 'foreign', now=clock[0])
    with pytest.raises(WorkerStopped): check_assignment(root/'assignment.json', repo, 'thread', now=clock[0]+121)


def test_scheduler_reports_real_block_and_releases_lease(handoff):
    r, p, repo, _, root = handoff
    outcome(root, '', status='blocked', summary='外部测试环境不可用')
    run(r.scan())
    assert r.state['jobs']['t1']['state'] == 'blocked'
    assert any(n == 'release_claim' for n, _ in p.calls)
    assert not any(n == 'submit_result' for n, _ in p.calls)


def test_handoff_symlink_is_rejected_before_claim(setup_runner, tmp_path):
    r, p, repo, _ = setup_runner
    r.config['worker_handoff'] = True
    (repo/'.git/info/exclude').write_text('.agent-tmp/\n')
    (repo/'.agent-tmp').symlink_to(tmp_path, target_is_directory=True)
    assert run(r.scan())['issues']
    assert not any(n == 'claim_task' for n, _ in p.calls)


def test_local_path_rejects_parent_escape(tmp_path):
    from task_center.agent_runner.worker import project_path, WorkerStopped
    with pytest.raises(WorkerStopped): project_path(tmp_path/'../outside', tmp_path)


def test_scheduler_uploads_local_artifacts_without_changing_requirements(handoff):
    r, p, repo, _, root = handoff
    artifact = root/'report.txt'; artifact.write_text('真实验收报告')
    original = p.call
    async def platform(name, args):
        if name == 'prepare_upload':
            return {'upload_id':'upload1','upload_url':'/upload','expires_at':'2099-01-01T00:00:00+00:00'}
        if name == 'complete_upload':
            p.task['files'] = [{'id':'out1','kind':'output'}]
            return {'file_id':'out1','ready':True}
        return await original(name, args)
    async def put(url, content):
        assert url == '/upload' and content == '真实验收报告'.encode()
    p.call = platform; p.put = put
    outcome(root, commit(repo), artifact_paths=[str(artifact.relative_to(repo))])
    assert run(r.scan())['submitted'][0]['task_id'] == 't1'
    assert [a['file_ids'] for n, a in p.calls if n=='submit_result'] == [['out1']]


def test_old_evidence_not_used_after_real_requirement_change(handoff):
    r, p, repo, _, root = handoff
    outcome(root, commit(repo))
    p.task['ai_instructions'] = '人员确认的新范围'
    assert not run(r.scan())['submitted']
    assert not any(n=='submit_result' for n, _ in p.calls)


def test_temporary_material_failure_retries_before_claim(setup_runner):
    r, p, repo, _ = setup_runner
    r.config['worker_handoff'] = True
    (repo/'.git/info/exclude').write_text('.agent-tmp/\n')
    p.task['files'] = [{'id':'source1','kind':'source'}]
    original = p.call
    attempts = []
    async def material(name, args):
        if name == 'get_file_text':
            attempts.append(args['file_id'])
            if len(attempts) == 1: raise TimeoutError()
            return {'text':'人工授权材料', 'next_cursor':None}
        return await original(name, args)
    p.call = material
    assert run(r.scan())['dispatches'] == []
    assert not any(n=='claim_task' for n, _ in p.calls)
    d = run(r.scan())['dispatches'][0]
    assignment = json.loads((repo/'.agent-tmp/devflow'/d['run_id']/'assignment.json').read_text())
    assert assignment['materials'][0]['file_id'] == 'source1'
    assert Path(assignment['materials'][0]['path']).read_text() == '人工授权材料'
    assert attempts == ['source1','source1']


def test_large_material_does_not_make_assignment_unreadable(setup_runner):
    from task_center.agent_runner.worker import check_assignment
    r, p, repo, clock = setup_runner
    r.config['worker_handoff'] = True
    (repo/'.git/info/exclude').write_text('.agent-tmp/\n')
    p.task['files'] = [{'id':'source1','kind':'source'}]
    original = p.call
    async def material(name, args):
        if name == 'get_file_text': return {'text':'中'*800000, 'next_cursor':None}
        return await original(name, args)
    p.call = material
    d = run(r.scan())['dispatches'][0]
    run(r.attach('t1', d['run_id'], 'thread'))
    root = repo/'.agent-tmp/devflow'/d['run_id']
    assignment = check_assignment(root/'assignment.json', repo, 'thread', now=clock[0])
    assert Path(assignment['materials'][0]['path']).stat().st_size == 2400000
    assert (root/'assignment.json').stat().st_size < 20000


def test_identical_artifact_contents_keep_distinct_filenames(handoff):
    r, p, repo, _, root = handoff
    (root/'one.txt').write_text('same'); (root/'two.txt').write_text('same')
    original = p.call; names = []
    async def platform(name, args):
        if name == 'prepare_upload':
            names.append(args['filename'])
            return {'upload_id':args['filename'],'upload_url':'/upload','expires_at':'2099-01-01T00:00:00+00:00'}
        if name == 'complete_upload': return {'file_id':args['upload_id'],'ready':True}
        return await original(name, args)
    async def put(url, content): pass
    p.call = platform; p.put = put
    outcome(root, commit(repo), artifact_paths=[str((root/n).relative_to(repo)) for n in ['one.txt','two.txt']])
    assert run(r.scan())['submitted']
    assert names == ['one.txt','two.txt']
    assert [a['file_ids'] for n,a in p.calls if n=='submit_result'] == [['one.txt','two.txt']]


def test_worker_delivery_review_forwarded_without_modifying_summary(handoff):
    r, platform, repo, _, root = handoff
    review = '已核对截图和手册步骤，未验证生产。'
    outcome(root, commit(repo), delivery_review=review)
    assert run(r.scan())['submitted']
    submitted, = [args for name, args in platform.calls if name == 'submit_result']
    assert submitted['delivery_review'] == review
    assert review not in submitted['summary']


@pytest.mark.parametrize('empty_queue', [False, True])
def test_completion_wakes_and_claims_next_without_delaying_timer(handoff, empty_queue):
    import time
    from task_center.agent_runner.runner import state_lock
    r, platform, repo, clock, root = handoff
    before = time.time() - 90
    r.state['last_regular_scan_at'] = before
    r.save()
    clock[0] = time.time()
    original = platform.call
    next_task = dict(platform.task, id='t2', number='TC-2', status='todo', execution_lease=None)

    async def queued(name, args):
        reply = await original(name, args)
        if name == 'submit_result' and not empty_queue:
            platform.task = next_task
        if name == 'claim_task':
            reply['task_id'] = 't2'
        return reply

    platform.call = queued

    def complete(delay):
        assert delay == 60
        with state_lock(r.root):
            outcome(root, commit(repo))

    assert r.wait_completion(r.config, complete) == 'completion'
    result = run(r.scan(completion=True))
    assert [d['task_id'] for d in result['submitted']] == ['t1']
    if empty_queue:
        assert not result['dispatches']
        assert r.wait_completion(r.config, lambda _: pytest.fail('idle must not wait')) == 'idle'
        assert r.state['last_regular_scan_at'] == before
        platform.task = next_task
        calls = len(platform.calls)
        for moment in (clock[0] + 60, clock[0] + 120, before + 1799):
            clock[0] = moment
            assert run(r.scan(completion=True))['skipped']
        assert len(platform.calls) == calls
        clock[0] = before + 1800
        assert r.periodic_due()
        result = run(r.scan())
        before = clock[0]
    assert [d['task_id'] for d in result['dispatches']] == ['t2']
    assert r.state['last_regular_scan_at'] == before
    assert 'next_relay_at' not in r.state
    run(r.attach('t2', result['dispatches'][0]['run_id'], 'second'))
    clock[0] += 61
    assert run(r.scan(completion=True))['skipped']
    assert len([n for n, _ in platform.calls if n == 'submit_result']) == 1
    clock[0] = before + 1800
    assert r.periodic_due()


def test_completion_ignores_foreign_paused_and_consumed_results(handoff):
    r, _, repo, _, root = handoff
    sha = commit(repo)
    outcome(root, sha, thread_id='foreign')
    assert not any(r.completion_events())
    outcome(root, sha)
    pause = r.root/'PAUSED'
    pause.touch()
    assert r.wait_completion(r.config) == 'paused'
    assert run(r.scan(completion=True))['paused']
    pause.unlink()
    run(r.supervise())
    assert r.wait_completion(r.config) == 'completion'
    assert run(r.scan())['submitted']
    assert run(r.scan(completion=True))['skipped']
    assert r.wait_completion(r.config) == 'idle'


def test_supervisor_submits_on_completion_then_wakes_scan_once(handoff):
    r,p,repo,_,root=handoff
    outcome(root,commit(repo))
    assert not run(r.supervise())['issues']
    assert r.state['jobs']['t1']['state']=='pending_review'
    assert r.wait_completion(r.config)=='completion'
    assert run(r.scan(completion=True))['submitted'][0]['delivery_id']=='d1'
    assert run(r.scan(completion=True))['skipped']
    assert len([a for name,a in p.calls if name=='submit_result'])==1


def test_wait_during_submission_does_not_exit_idle_before_receipt(handoff):
    """等待进程恰好在监督进程写入送验意图、收到平台回执之前读取快照。"""
    import time
    from task_center.agent_runner.runner import Runner, state_lock
    r,p,repo,clock,root=handoff
    clock[0]=r.state['last_regular_scan_at']=time.time()
    outcome(root,commit(repo))
    p.timeout=True
    assert run(r.supervise())['issues']
    submitting=Runner(r.config,None).state['jobs']['t1']
    assert submitting['state']=='ready_to_submit' and submitting['completion_seen']=='ready'
    assert submitting['intent']['name']=='submit_result'

    def receive_ack(delay):
        assert 0 < delay <= 5
        with state_lock(r.root):
            assert not run(Runner(r.config,p).supervise())['issues']

    assert Runner.wait_completion(r.config,receive_ack)=='completion'
    assert p.task['status']=='pending_review'
    p.task=dict(p.task,id='t2',number='TC-2',status='todo',execution_lease=None)
    next_runner=Runner(r.config,p)
    scan=run(next_runner.scan(completion=True))
    assert [j['task_id'] for j in scan['submitted']]==['t1']
    assert [j['task_id'] for j in scan['dispatches']]==['t2']
    attempts=[a for name,a in p.calls if name=='submit_result']
    assert len(attempts)==2 and attempts[0]==attempts[1]
    assert run(next_runner.scan(completion=True))['skipped']


def test_queue_fetch_failure_does_not_consume_submission_or_resubmit(handoff):
    import time
    from task_center.agent_runner.runner import Runner
    r,p,repo,clock,root=handoff
    clock[0]=r.state['last_regular_scan_at']=time.time()
    outcome(root,commit(repo))
    assert not run(r.supervise())['issues']
    original=p.call
    async def fail_queue(name,args):
        if name=='list_my_tasks' and 'todo' in args['status']:
            raise TimeoutError('queue unavailable')
        return await original(name,args)
    p.call=fail_queue
    with pytest.raises(TimeoutError):
        run(r.scan(completion=True))
    # 失败后即使另一个操作写回了本地状态，成功送验的信号也不能丢。
    r.save()
    p.call=original
    r=Runner(r.config,p)
    assert r.wait_completion(r.config)=='completion'
    assert run(r.scan(completion=True))['submitted'][0]['delivery_id']=='d1'
    assert run(r.scan(completion=True))['skipped']
    assert len([a for name,a in p.calls if name=='submit_result'])==1


def test_supervisor_replays_original_delivery_after_timeout(handoff):
    r,p,repo,_,root=handoff
    outcome(root,commit(repo))
    p.timeout=True
    assert run(r.supervise())['issues']
    assert r.state['jobs']['t1']['intent']['name']=='submit_result'
    run(r.supervise())
    assert run(r.scan())['submitted']
    attempts=[a for name,a in p.calls if name=='submit_result']
    assert len(attempts)==2 and attempts[0]==attempts[1]
