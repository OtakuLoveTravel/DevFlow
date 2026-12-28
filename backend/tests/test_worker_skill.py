import importlib.util
import io
import json
from pathlib import Path
import os
import subprocess
import sys
import zipfile

import pytest

from test_worker_handoff import handoff
from test_agent_runner import setup_runner, run


def installer():
    p=Path(__file__).resolve().parents[2]/'skills/devflow-subscription/scripts/install_worker_skill.py'
    spec=importlib.util.spec_from_file_location('install_worker_test',p)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m


def package(tmp_path):
    from task_center.agent_subscription import bundle_bytes
    with zipfile.ZipFile(io.BytesIO(bundle_bytes())) as archive:archive.extractall(tmp_path)
    return tmp_path/'devflow-subscription/worker-skill'


def test_companion_install_preserves_existing_global_rules_and_runner(tmp_path):
    source=package(tmp_path/'download');home=tmp_path/'skills';codex=tmp_path/'codex';codex.mkdir()
    instructions=codex/'AGENTS.md';instructions.write_text('原有项目及Git偏好\n')
    runtime=home/'devflow-subscription';runtime.mkdir(parents=True);(runtime/'active-state').write_text('在途任务不变')
    m=installer();result=m.install(source,home,codex)
    assert (home/'devflow-task-worker/scripts/context.py').read_bytes()==(source/'scripts/context.py').read_bytes()
    assert instructions.read_text().startswith('原有项目及Git偏好\n')
    assert (runtime/'active-state').read_text()=='在途任务不变'
    assert m.install(source,home,codex)['unchanged']
    assert len(list(codex.glob('AGENTS.devflow-backup-*')))==1
    assert result['runner_untouched']


def test_companion_does_not_overwrite_an_unmanaged_skill(tmp_path):
    source=package(tmp_path/'download');home=tmp_path/'skills';target=home/'devflow-task-worker';target.mkdir(parents=True)
    (target/'SKILL.md').write_text('其他技能')
    with pytest.raises(ValueError,match='WORKER_SKILL_CONFLICT'):installer().install(source,home,tmp_path/'codex')
    assert (target/'SKILL.md').read_text()=='其他技能'


@pytest.mark.parametrize('text', ['<!-- devflow-worker:end -->中间<!-- devflow-worker:begin -->',
    '<!-- devflow-worker:begin --><!-- devflow-worker:begin --><!-- devflow-worker:end -->'])
def test_invalid_global_markers_never_modify_existing_rules(tmp_path,text):
    source=package(tmp_path/'download');codex=tmp_path/'codex';codex.mkdir();p=codex/'AGENTS.md';p.write_text(text)
    with pytest.raises(ValueError,match='INSTRUCTIONS_BLOCK_INVALID'):installer().install(source,tmp_path/'skills',codex)
    assert p.read_text()==text


def test_changed_companion_requires_idle_and_upgrades_atomically(tmp_path):
    source=package(tmp_path/'download');home=tmp_path/'skills';codex=tmp_path/'codex';m=installer()
    m.install(source,home,codex)
    original=(home/'devflow-task-worker/SKILL.md').read_bytes()
    (source/'SKILL.md').write_text('新执行约定')
    runtime=home/'devflow-subscription';runtime.mkdir();state=tmp_path/'state';state.mkdir()
    config=runtime/'config.json';config.write_text(json.dumps({'state_dir':str(state)}))
    (runtime/'.subscription.json').write_text(json.dumps({'config':str(config)}))
    (state/'state.json').write_text(json.dumps({'jobs':{'task':{'state':'running'}}}))
    with pytest.raises(ValueError,match='WORKER_SKILL_UPDATE_REQUIRES_IDLE'):m.install(source,home,codex)
    assert (home/'devflow-task-worker/SKILL.md').read_bytes()==original
    (state/'state.json').write_text(json.dumps({'jobs':{}}))
    m.install(source,home,codex)
    assert (home/'devflow-task-worker/SKILL.md').read_text()=='新执行约定'
    assert len(list(home.glob('.devflow-task-worker-backup-*')))==1


def test_corrupt_foreign_history_does_not_prevent_current_binding(handoff,tmp_path,monkeypatch):
    _,_,repo,_,root=handoff;source=package(tmp_path/'download')
    import time
    control=json.loads((root/'control.json').read_text());control['valid_until']=time.time()+120
    (root/'control.json').write_text(json.dumps(control))
    bad=root.parent/'old/control.json';bad.parent.mkdir();bad.write_text('{broken')
    spec=importlib.util.spec_from_file_location('worker_context_test',source/'scripts/context.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    original=Path.glob
    def glob(path,pattern):
        return iter([bad,root/'control.json']) if path==root.parent else original(path,pattern)
    monkeypatch.setattr(Path,'glob',glob)
    assert module.context(repo,'thread')['assignment']['task']['title']=='开发任务'


def test_packaged_worker_context_runs_without_mcp_and_renders_only_task(handoff,tmp_path):
    _,_,repo,clock,root=handoff
    source=package(tmp_path/'download');script=source/'scripts/context.py'
    control=json.loads((root/'control.json').read_text());import time
    control['valid_until']=time.time()+120;(root/'control.json').write_text(json.dumps(control))
    env={**os.environ,'CODEX_THREAD_ID':'thread'}
    r=subprocess.run([sys.executable,'-S',str(script)],cwd=repo,env=env,capture_output=True,text=True)
    assert r.returncode==0,r.stdout+r.stderr
    value=json.loads(r.stdout);assert value['assignment']['task']['title']=='开发任务'
    assert value['result_path']==str(root/'result.json')
    bad=subprocess.run([sys.executable,'-S',str(script)],cwd=repo,env={**env,'CODEX_THREAD_ID':'foreign'},capture_output=True,text=True)
    assert bad.returncode==1 and 'THREAD_ASSIGNMENT_NOT_FOUND' in bad.stdout
    r=subprocess.run([sys.executable,'-S',str(script),'--render',str(root/'assignment.json')],cwd=repo,capture_output=True,text=True)
    assert r.returncode==0 and '开发任务' in r.stdout and '任务来源：DevFlow' in r.stdout
    assert 'result.json' not in r.stdout and str(repo) not in r.stdout


def test_worker_reports_block_without_fabricating_delivery_or_accepting_foreign_identity(handoff,tmp_path):
    import time
    runner, _, repo, clock, root = handoff
    script = package(tmp_path/'download')/'scripts/context.py'
    clock[0] = time.time()
    runner.worker_control(runner.state['jobs']['t1'], allowed=True)
    def report(data):
        return subprocess.run([sys.executable,'-S',str(script),'--blocked'],cwd=repo,
            env={**os.environ,'DEVFLOW_WORKER_ID':'thread'},capture_output=True,text=True,input=json.dumps(data))
    for data in ({'summary':' '},{'summary':'需确认','thread_id':'fake'},{'summary':'需确认','commit_sha':'fake'}):
        assert report(data).returncode != 0
        assert not (root/'result.json').exists()
    result=report({'summary':'等待对方提供样表'})
    assert result.returncode==0, result.stdout+result.stderr
    assert json.loads(result.stdout)['status']=='blocked'
    scan = run(runner.scan(completion=True))
    assert scan['blocked']==['t1'] and not scan['submitted']
    assert report({'summary':'不再有权修改'}).returncode != 0


def test_delivery_review_is_packaged_and_restored_on_idle_upgrade(tmp_path):
    source = package(tmp_path/'download')
    home, codex = tmp_path/'skills', tmp_path/'codex'
    review = 'references/delivery-review.md'
    text = (source/review).read_text(encoding='utf-8')
    assert all(name in text for name in ('op7418/Humanizer-zh', 'blader/humanizer'))
    assert text.count('MIT License') == 2
    assert review in (source/'SKILL.md').read_text(encoding='utf-8')
    module = installer()
    module.install(source, home, codex)
    installed = home/'devflow-task-worker'/review
    assert installed.read_bytes() == (source/review).read_bytes()
    installed.unlink()  # Simulate the previous file set.
    runtime = home/'devflow-subscription'
    runtime.mkdir()
    config = runtime/'config.json'
    config.write_text(json.dumps({'state_dir': str(tmp_path/'state')}))
    (runtime/'.subscription.json').write_text(json.dumps({'config': str(config)}))
    module.install(source, home, codex)
    assert installed.read_bytes() == (source/review).read_bytes()
    assert module.install(source, home, codex)['unchanged']
