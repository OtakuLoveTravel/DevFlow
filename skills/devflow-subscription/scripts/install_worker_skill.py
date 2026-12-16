#!/usr/bin/env python3
"""Register the companion skill for future task threads; never modify Runner state."""
import argparse
import sys
from contextlib import ExitStack
import importlib.util
import json
import os
from pathlib import Path
import shutil
import tempfile
import uuid

BEGIN='<!-- devflow-worker:begin -->'
END='<!-- devflow-worker:end -->'


def atomic_text(path, text, mode=0o600):
    temporary=path.with_name('.'+path.name+'.'+uuid.uuid4().hex)
    fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL,mode)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:f.write(text);f.flush();os.fsync(f.fileno())
        os.replace(temporary,path)
    finally:temporary.unlink(missing_ok=True)


def install(source, skills_home, codex_home):
    source=Path(source).resolve(strict=True);skills_home=Path(skills_home).expanduser().resolve();codex_home=Path(codex_home).expanduser().resolve()
    names=['SKILL.md','references/result.md','references/delivery-review.md','scripts/context.py','scripts/worker.py']
    for name in names:
        p=source/name
        if p.is_symlink() or not p.is_file():raise ValueError('WORKER_SKILL_INCOMPLETE')
    target=skills_home/'devflow-task-worker'
    if target.is_symlink() or target.exists() and not (target/'.devflow-managed.json').is_file():raise ValueError('WORKER_SKILL_CONFLICT')
    codex_home.mkdir(parents=True,exist_ok=True);instructions=codex_home/'AGENTS.md'
    if instructions.is_symlink():raise ValueError('INSTRUCTIONS_SYMLINK_REJECTED')
    original=instructions.read_text(encoding='utf-8-sig') if instructions.exists() else ''
    if original.count(BEGIN)!=original.count(END) or original.count(BEGIN)>1 or BEGIN in original and original.index(BEGIN)>original.index(END):
        raise ValueError('INSTRUCTIONS_BLOCK_INVALID')
    block=BEGIN+'\n## DevFlow订阅开发任务\n\n当用户开场明确包含“任务来源：DevFlow”时，先读取 '+str(target/'SKILL.md')+' 并执行本地会话绑定检查，再开始代码操作。仅处理与当前CODEX_THREAD_ID及项目匹配的任务；其他会话不应用此约定。\n'+END
    updated=original[:original.index(BEGIN)]+block+original[original.index(END)+len(END):] if BEGIN in original else original.rstrip()+'\n\n'+block+'\n'
    skills_home.mkdir(parents=True,exist_ok=True)
    # A companion already in use is never updated.
    same=target.exists() and all((target/name).is_file() and not (target/name).is_symlink() and (target/name).read_bytes()==(source/name).read_bytes() for name in names)
    with ExitStack() as stack:
        if target.exists() and not same:
            root=skills_home/'devflow-subscription'
            record=json.loads((root/'.subscription.json').read_text(encoding='utf-8-sig'))
            config=json.loads(Path(record['config']).read_text(encoding='utf-8-sig'));state=Path(config['state_dir'])
            spec=importlib.util.spec_from_file_location('devflow_atomic_setup',Path(__file__).with_name('subscribe.py'))
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            state.mkdir(parents=True,exist_ok=True,mode=0o700)
            lock=stack.enter_context((state/'runner.lock').open('a'))
            try:module.lock_runner(lock)
            except BlockingIOError:raise ValueError('RUNNER_BUSY') from None
            jobs=json.loads((state/'state.json').read_text(encoding='utf-8-sig'))['jobs'] if (state/'state.json').exists() else {}
            if any(j.get('quarantined') or j.get('intent') or j['state'] in {'claiming','dispatching','dispatch_uncertain','running','ready_to_submit'} for j in jobs.values()):
                raise ValueError('WORKER_SKILL_UPDATE_REQUIRES_IDLE')
        if not same:
            staging=Path(tempfile.mkdtemp(prefix='.devflow-worker-',dir=skills_home))
            try:
                for name in names:
                    p=staging/name;p.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source/name,p)
                (staging/'.devflow-managed.json').write_text(json.dumps({'schema':1,'source':'DevFlow subscription'}))
                if target.exists() and os.name=='nt':
                    module.update_windows_files(staging,target,state,skills_home/('.devflow-task-worker-backup-'+uuid.uuid4().hex))
                elif target.exists():
                    module.atomic_exchange(staging,target)
                    staging.rename(skills_home/('.devflow-task-worker-backup-'+uuid.uuid4().hex))
                else:staging.rename(target)
            finally:
                if staging.exists():shutil.rmtree(staging)
    if updated!=original:
        if instructions.exists():shutil.copy2(instructions,codex_home/('AGENTS.devflow-backup-'+uuid.uuid4().hex+'.md'))
        atomic_text(instructions,updated,instructions.stat().st_mode&0o777 if instructions.exists() else 0o600)
    return {'worker_skill':str(target),'instructions':str(instructions),'unchanged':same and updated==original,'runner_untouched':True}


def main():
    if sys.platform == 'win32':
        sys.stdout.reconfigure(encoding='utf-8')
    p=argparse.ArgumentParser(description='安装开发任务Skill；不修改在途Runner与状态')
    p.add_argument('--source',required=True);p.add_argument('--skills-home',default=str(Path.home()/'.agents/skills'))
    p.add_argument('--codex-home',default=os.environ.get('CODEX_HOME',str(Path.home()/'.codex')))
    a=p.parse_args()
    try:print(json.dumps(install(a.source,a.skills_home,a.codex_home),ensure_ascii=False));return 0
    except Exception as e:print(json.dumps({'ok':False,'code':str(e) if isinstance(e,ValueError) else type(e).__name__}));return 1


if __name__=='__main__':raise SystemExit(main())
