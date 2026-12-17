import json
import os
import sys
import time

import pytest

from task_center.agent_runner.cli_dispatch import tick
from task_center.agent_runner.runner import validate_config
from test_agent_runner import setup_runner, run, commit
from test_subscription_setup import module, resources
from test_worker_handoff import outcome


@pytest.mark.parametrize('client',['claude','codebuddy'])
def test_schedule_and_worker(setup_runner, tmp_path, monkeypatch, client):
    r, platform, repo, clock = setup_runner
    clock[0] = time.time()
    r.config['projects']['p1'].pop('codex_project_id')
    key, manifest, profile = resources(tmp_path)
    m = module()
    cfg = m.personal_config(manifest,profile,'成员甲',key,tmp_path,r.config['projects'],client)
    validate_config(cfg)
    schedule = m.schedule_descriptor(cfg,tmp_path/'config.json',tmp_path)
    assert schedule['kind']=='local_supervisor' and schedule['status']=='ACTIVE'
    assert schedule['scan_interval_seconds']==1800 and 'codex_supervisor.py' in schedule['command']
    r.config.update(client=client,worker_handoff=True)
    (repo/'.git/info/exclude').write_text('.agent-tmp/\n')
    commit(repo,'初始：基线')
    tool = tmp_path/client
    tool.write_text(f'#!{sys.executable}\n'+"""
import json, os, sys, subprocess
from pathlib import Path
if '--help' in sys.argv:
    print('--print --append-system-prompt --name --session-id --resume -r --output-format')
    sys.exit()
assert 'DEVFLOW_KEY' not in os.environ
context = json.loads(subprocess.check_output([os.environ['DEVFLOW_PYTHON'],os.environ['DEVFLOW_CONTEXT']]))
assert context['assigned']
print(json.dumps({'session_id':'actual-codebuddy-session'}))
Path('.agent-tmp/seen.json').write_text(json.dumps([sys.stdin.read(),sys.argv,os.environ['DEVFLOW_WORKER_ID']]))
""")
    tool.chmod(0o755)
    monkeypatch.setenv('PATH',str(tmp_path)+os.pathsep+os.environ['PATH'])
    monkeypatch.setenv('DEVFLOW_KEY','secret')
    children = {}
    result = run(tick(r,children,True))
    assert not result['issues']
    job = r.state['jobs']['t1']
    assert children[job['run_id']].wait(timeout=10)==0
    message,args,binding = json.loads((repo/'.agent-tmp/seen.json').read_text())
    assert 'references/delivery-review.md' in args[args.index('--append-system-prompt')+1]
    assert '开发任务' in message and 'result.json' not in message and binding==job['thread_id']
    assert (binding in args)==(client=='claude')
    root = repo/'.agent-tmp/devflow'/job['run_id']
    outcome(root,commit(repo),thread_id=binding)
    assert run(tick(r,children,True))['submitted']
    assert not children and job['state']=='pending_review'
    assert not run(tick(r,children,True))['dispatches']
    assert sum(name=='submit_result' for name,_ in platform.calls)==1
    platform.task.update(status='in_progress',returned_for_changes=True,execution_lease=None,
                         latest_delivery={'id':'d1','reviews':[{'result':'reject','reason':'日期格式需调整'}]})
    result=run(tick(r,children,True))
    assert not result['issues']
    second=r.state['jobs']['t1']
    assert children[second['run_id']].wait(timeout=10)==0
    message,args,actual=json.loads((repo/'.agent-tmp/seen.json').read_text())
    assert 'references/delivery-review.md' in args[args.index('--append-system-prompt')+1]
    assert actual==binding and '日期格式需调整' in message
    assert '--session-id' not in args
    if client=='claude':
        assert args[args.index('--resume')+1]==binding
    else:
        assert args[args.index('-r')+1]=='actual-codebuddy-session'
    outcome(r.handoff_root(second),commit(repo,'修正日期'),thread_id=binding,rework_response='已按要求调整并复验')
    assert run(tick(r,children,True))['submitted']


def test_missing_cli_never_claims(setup_runner,monkeypatch):
    r,p,_,_ = setup_runner
    r.config.update(client='claude',worker_handoff=True)
    monkeypatch.setattr('task_center.agent_runner.cli_dispatch.shutil.which',lambda _:None)
    assert run(tick(r,{},True))['issues']==[{'code':'CLI_NOT_INSTALLED'}]
    assert not any(name=='claim_task' for name,_ in p.calls)


def test_supervisor_consumes_manual_request_and_reports_incomplete_exit(setup_runner,monkeypatch):
    from contextlib import asynccontextmanager
    from task_center.agent_runner import cli_dispatch

    r,platform,repo,_ = setup_runner
    r.config.update(client='claude',worker_handoff=True)
    (repo/'.git/info/exclude').write_text('.agent-tmp/\n')
    commit(repo,'初始：基线')
    @asynccontextmanager
    async def connect(*args,**kwargs):
        yield platform
    monkeypatch.setattr(cli_dispatch,'connect',connect)
    # Python rejects the CLI arguments and exits without producing any evidence.
    monkeypatch.setattr(cli_dispatch,'executable',lambda _:sys.executable)
    children = {}
    r.state['last_scan_at'] = time.time()
    r.save()
    assert not run(cli_dispatch.cycle(r.config,children)).get('dispatches')
    request = r.root/'scan.request'
    request.write_text('{}')
    assert run(cli_dispatch.cycle(r.config,children))['dispatches']
    assert not request.exists()
    assert next(iter(children.values())).wait(timeout=10)!=0
    result = run(cli_dispatch.cycle(r.config,children))
    assert result['issues'][0]['code']=='CLI_EXIT_NO_RESULT' and not children
    assert any(name=='release_claim' for name,_ in platform.calls)
    assert not any(name=='submit_result' for name,_ in platform.calls)


@pytest.mark.parametrize('client',['claude','codebuddy'])
def test_cycle_reacts_to_result_before_timer(setup_runner, monkeypatch, client):
    from contextlib import asynccontextmanager
    from task_center.agent_runner import cli_dispatch
    r, platform, repo, clock = setup_runner
    clock[0] = time.time()
    r.config.update(client=client, worker_handoff=True)
    (repo/'.git/info/exclude').write_text('.agent-tmp/\n')
    commit(repo, '初始：基线')
    dispatch = run(r.scan())['dispatches'][0]
    run(r.attach('t1', dispatch['run_id'], 'thread'))
    outcome(repo/'.agent-tmp/devflow'/dispatch['run_id'], commit(repo))

    @asynccontextmanager
    async def connect(*args, **kwargs):
        yield platform

    monkeypatch.setattr(cli_dispatch, 'connect', connect)
    monkeypatch.setattr(cli_dispatch, 'executable', lambda _: sys.executable)
    assert run(cli_dispatch.cycle(r.config, {}))['submitted']
    assert not run(cli_dispatch.cycle(r.config, {})).get('submitted')
    assert sum(name == 'submit_result' for name, _ in platform.calls) == 1
