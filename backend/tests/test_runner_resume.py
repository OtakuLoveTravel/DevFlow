"""确认停止后的恢复仅交接同任务、原基线及完全相同的未完成文件。"""
import copy
import importlib.util
import subprocess
from pathlib import Path

import pytest

from test_agent_runner import setup_runner, run
from task_center.agent_runner.runner import RunnerError


def commit(repo):
    subprocess.run(['git', '-C', str(repo), 'add', '.'], check=True)
    subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c', 'user.email=test@example.local', 'commit', '-m', '测试基线'], check=True, capture_output=True)


def running(setup_runner):
    r, p, repo, _ = setup_runner
    (repo/'tracked.txt').write_bytes(b'base\n')
    commit(repo)
    d = run(r.scan())['dispatches'][0]
    run(r.worker_check('t1', d['run_id'], repo, 'old-thread'))
    return r, p, repo, d


def test_running_requires_confirmation_then_releases_and_archives(setup_runner):
    r, p, repo, d = running(setup_runner)
    with pytest.raises(RunnerError, match='STOP_CONFIRMATION_REQUIRED'):
        run(r.recover('t1', d['run_id'], False))
    assert run(r.recover('t1', d['run_id'], True))['recovered']
    assert 't1' not in r.state['jobs']
    assert r.state['history'][-1]['run_id'] == d['run_id']
    assert len([n for n, _ in p.calls if n == 'release_claim']) == 1


def test_preserved_tracked_untracked_and_index_resume_once_without_writes(setup_runner):
    r, p, repo, d = running(setup_runner)
    (repo/'tracked.txt').write_bytes(b'staged\n')
    subprocess.run(['git', '-C', str(repo), 'add', 'tracked.txt'], check=True)
    (repo/'tracked.txt').write_bytes(b'working\n')
    (repo/'new.txt').write_bytes(b'unfinished\x00source')
    before = {f.name:f.read_bytes() for f in [repo/'tracked.txt',repo/'new.txt',repo/'.git/index']}
    old_head = r.state['jobs']['t1']['base_head']
    run(r.recover('t1', d['run_id'], True, preserve_worktree=True))
    dispatch = run(r.scan())['dispatches'][0]
    job = r.state['jobs']['t1']
    assert job['resumed_from_run_id'] == d['run_id']
    assert job['base_head'] == old_head
    assert {f['path'] for f in job['resume_context']['fingerprint']['files']} >= {'tracked.txt','new.txt'}
    assert {f.name:f.read_bytes() for f in [repo/'tracked.txt',repo/'new.txt',repo/'.git/index']} == before
    assert run(r.scan())['dispatches'] == []
    assert len([n for n, _ in p.calls if n == 'claim_task']) == 2
    assert dispatch['run_id'] != d['run_id']


@pytest.mark.parametrize('change', ['bytes','index','head','requirements','task','revoked','lease','dependency','blocked'])
def test_resume_rejects_changed_handoff_and_keeps_record(setup_runner, change):
    r, p, repo, d = running(setup_runner)
    (repo/'new.txt').write_text('unfinished')
    run(r.recover('t1', d['run_id'], True, preserve_worktree=True))
    if change == 'bytes': (repo/'new.txt').write_text('foreign change')
    elif change == 'index': subprocess.run(['git','-C',str(repo),'add','new.txt'],check=True)
    elif change == 'head': commit(repo)
    elif change == 'requirements': p.task['ai_instructions'] += 'changed'
    elif change == 'revoked': p.task['ai_execution_confirmed'] = False
    elif change == 'lease': p.task['execution_lease'] = {'owned_by_me':False}
    elif change == 'dependency': p.task['dependency_blocked'] = True
    elif change == 'blocked': p.task['blocked_reason'] = '仍需客户确认'
    else: p.task.update(id='t2', status='todo', execution_lease=None)
    assert run(r.scan())['dispatches'] == []
    assert r.state['resumptions']['t1']['run_id'] == d['run_id']


@pytest.mark.parametrize('problem',['symlink','oversize','baseline'])
def test_recovery_refuses_unsafe_snapshot_before_release(setup_runner, problem):
    r, p, repo, d = running(setup_runner)
    if problem == 'symlink': (repo/'link').symlink_to(repo/'tracked.txt')
    elif problem == 'oversize':
        with (repo/'huge').open('wb') as stream: stream.truncate(256*1024*1024+1)
    else:
        (repo/'tracked.txt').write_text('new baseline'); commit(repo)
    with pytest.raises(RunnerError):
        run(r.recover('t1',d['run_id'],True,preserve_worktree=True))
    assert 't1' in r.state['jobs']
    assert not any(n=='release_claim' for n,_ in p.calls)


def test_paused_recovery_never_replays_pending_intent(setup_runner):
    r,p,repo,d=running(setup_runner)
    r.state['jobs']['t1']['intent']={'name':'release_claim','args':{'request_id':'stable','task_id':'t1','lease_id':'l1','lease_version':1}}
    r.config['paused']=True
    before=len(p.calls)
    with pytest.raises(RunnerError,match='RUNNER_PAUSED'):
        run(r.recover('t1',d['run_id'],True,preserve_worktree=True))
    assert len(p.calls)==before


def test_recovery_replays_pending_release_with_original_request(setup_runner):
    r,p,repo,d=running(setup_runner)
    p.task['execution_lease']=None
    r.state['jobs']['t1']['intent']={'name':'release_claim','args':{'request_id':'stable','task_id':'t1','lease_id':'l1','lease_version':1}}
    run(r.recover('t1',d['run_id'],True))
    assert [args for name,args in p.calls if name=='release_claim'][0]['request_id']=='stable'


def test_cli_preserve_worktree_is_explicit_opt_in():
    spec=importlib.util.spec_from_file_location('resume_cli',Path(__file__).resolve().parents[2]/'scripts/codex_runner.py')
    cli=importlib.util.module_from_spec(spec);spec.loader.exec_module(cli)
    args=['--config','config.json','recover','--task','t1','--run','run']
    assert cli.parser().parse_args(args).preserve_worktree is False
    assert cli.parser().parse_args(args+['--preserve-worktree']).preserve_worktree is True


def handoff_running(setup_runner):
    r,p,repo,_=setup_runner
    (repo/'.gitignore').write_text('.agent-tmp/\n')
    r.config['worker_handoff']=True
    return running(setup_runner)


@pytest.mark.parametrize('when,change',[('materials','bytes'),('materials','head'),('claim','bytes'),('claim','head')])
def test_async_resume_changes_never_dispatch_or_lose_handoff(setup_runner, when, change):
    r,p,repo,d=handoff_running(setup_runner)
    (repo/'new.txt').write_text('unfinished')
    run(r.recover('t1',d['run_id'],True,preserve_worktree=True))
    before=len([n for n,_ in p.calls if n=='claim_task'])
    def mutate():
        (repo/'new.txt').write_text('changed during network')
        if change=='head': commit(repo)
    if when=='materials':
        async def materials(task):
            mutate()
            return []
        r.assignment_materials=materials
    else:
        original=p.call
        async def call(name,args):
            result=await original(name,args)
            if name=='claim_task': mutate()
            return result
        p.call=call
    result=run(r.scan())
    assert result['dispatches']==[]
    assert r.state['resumptions']['t1']['run_id']==d['run_id']
    assert len([n for n,_ in p.calls if n=='claim_task']) == before+(when=='claim')
    if when=='claim':
        assert r.state['jobs']['t1']['quarantined'] is True
        assert r.state['jobs']['t1']['base_head']==r.state['history'][-1]['base_head']
    assert run(r.scan())['dispatches']==[]


def test_oversize_assignment_rejected_before_claim_and_consumption(setup_runner):
    r,p,repo,d=handoff_running(setup_runner)
    # Large authorized task text itself can exceed the handoff JSON bound.
    p.task['description']='large'*430000
    r.state['jobs']['t1']['snapshot']=copy.deepcopy(p.task)
    (repo/'new.txt').write_text('unfinished')
    run(r.recover('t1',d['run_id'],True,preserve_worktree=True))
    before=len([n for n,_ in p.calls if n=='claim_task'])
    result=run(r.scan())
    assert result['dispatches']==[]
    assert len([n for n,_ in p.calls if n=='claim_task'])==before
    assert r.state['resumptions']['t1']['run_id']==d['run_id']
    assert result['issues'][0]['code']=='LOCAL_FILE_TOO_LARGE'


def test_snapshot_does_not_follow_parent_swapped_for_symlink(setup_runner,monkeypatch):
    import os
    r,p,repo,d=running(setup_runner)
    (repo/'folder').mkdir(); (repo/'folder/file.txt').write_text('inside')
    outside=repo.parent/'outside';outside.mkdir();(outside/'file.txt').write_text('secret')
    original=os.open
    swapped=False
    def open_swapping(path,flags,*args,**kwargs):
        nonlocal swapped
        if not swapped and (str(path)=='folder' or str(path).endswith('folder/file.txt')):
            swapped=True
            (repo/'folder').rename(repo/'old-folder')
            (repo/'folder').symlink_to(outside,target_is_directory=True)
        return original(path,flags,*args,**kwargs)
    monkeypatch.setattr(os,'open',open_swapping)
    with pytest.raises(RunnerError,match='RESUME_PATH_REJECTED'):
        r.worktree_fingerprint(repo)


def test_snapshot_accepts_sparse_content_above_old_50mib_limit(setup_runner):
    from task_center.agent_runner import runner as module
    r,p,repo,_=setup_runner
    assert module.RESUME_SNAPSHOT_MAX_BYTES == 256*1024*1024
    # Sparse file consumes no large allocation; the implementation still hashes every byte.
    with (repo/'historical-assets.bin').open('wb') as stream:
        stream.truncate(50*1024*1024+1)
    fingerprint=r.worktree_fingerprint(repo)
    assert fingerprint['files'][0]['size']==50*1024*1024+1
    assert len(fingerprint['files'][0]['sha256'])==64


def test_snapshot_aggregate_byte_boundary_is_inclusive(setup_runner, monkeypatch):
    from task_center.agent_runner import runner as module
    r,p,repo,_=setup_runner
    monkeypatch.setattr(module,'RESUME_SNAPSHOT_MAX_BYTES',12)
    (repo/'first').write_bytes(b'123456')
    (repo/'second').write_bytes(b'abcdef')
    assert len(r.worktree_fingerprint(repo)['files'])==2
    (repo/'second').write_bytes(b'abcdefg')
    with pytest.raises(RunnerError,match='RESUME_SNAPSHOT_TOO_LARGE'):
        r.worktree_fingerprint(repo)
