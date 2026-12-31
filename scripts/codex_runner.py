#!/usr/bin/env python3
"""Local Codex dispatcher. All protocol operations go through platform MCP."""
import argparse
import asyncio
import json
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend' / 'src'))
from task_center.agent_runner.client import connect
from task_center.agent_runner.projects import desktop_projects, open_workspace
from task_center.agent_runner.runner import Runner, RunnerError, state_lock, validate_config, atomic_json


def parser():
    p = argparse.ArgumentParser(description='Codex 本地任务调度与状态回填')
    p.add_argument('--config', required=True)
    commands = p.add_subparsers(dest='command', required=True)
    commands.add_parser('wait-completion')
    for name in ('scan', 'supervise', 'status', 'inspect', 'probe', 'doctor'):
        command = commands.add_parser(name)
        if name == 'scan':
            command.add_argument('--completion', action='store_true')
            command.add_argument('--projects-stdin',action='store_true',
                                 help='从标准输入读取 list_projects 的 JSON，按工作区自动匹配或导入项目')
            command.add_argument('--resume-authorized', action='store_true',
                                 help='允许向已授权的原会话发送返工要求，否则按项目启动本轮会话')
    for name in ('check', 'progress', 'block', 'submit', 'finish', 'attach', 'fresh-rework', 'read-file', 'upload', 'recover'):
        command = commands.add_parser(name)
        command.add_argument('--task', required=True)
        command.add_argument('--run', required=True)
        command.add_argument('--thread', default=os.environ.get('CODEX_THREAD_ID', ''))
        if name in ('progress', 'block'):
            command.add_argument('--note', required=True)
        if name == 'progress':
            command.add_argument('--progress', required=True, type=int)
        if name in ('submit', 'finish'):
            command.add_argument('--evidence', required=True)
        if name == 'read-file':
            command.add_argument('--file-id', required=True)
        if name == 'upload':
            command.add_argument('--file', required=True)
        if name == 'recover':
            command.add_argument('--confirm-worker-stopped', action='store_true')
            command.add_argument('--preserve-worktree', action='store_true')
    return p


async def execute(args, config):
    if config.get('protocol') == 'opc_step_v1':
        from task_center.agent_runner.opc_steps import command
        return await command(args.command,config)
    if args.command=='doctor':
        import shutil
        if sys.version_info<(3,12):raise RunnerError('PYTHON_3_12_REQUIRED')
        if not shutil.which('git'):raise RunnerError('GIT_MISSING')
    if args.command == 'doctor' and config.get('client','codex')!='codex':
        from task_center.agent_runner.cli_dispatch import executable
        executable(config['client'])
    if args.command in ('status','doctor'):
        runner = Runner(config, None)
        return {'paused':runner.paused(), 'jobs': runner.public_jobs(), 'observed': runner.state.get('observed'), 'last_scan_at': runner.state.get('last_scan_at')}
    paused = config.get('paused', False) or (Path(config['state_dir'])/'PAUSED').exists()
    if paused and args.command in {'scan','supervise'}:
        if args.command == 'supervise':
            return await Runner(config, None).supervise()
        return {'paused':True, 'dispatches':[], 'issues':[]}
    if paused and args.command not in ('inspect','probe'):
        raise RunnerError('RUNNER_PAUSED')
    if args.command=='scan' and config.get('client','codex')!='codex':
        if Path.cwd().resolve()!=Path(config['controller_directory']).resolve():
            raise RunnerError('CONTROLLER_PROJECT_MISMATCH')
        # Only the persistent supervisor owns CLI processes and reaps their exits.
        atomic_json(Path(config['state_dir'])/'scan.request',{'client':config['client']})
        return {'queued':True,'dispatches':[],'issues':[]}
    if args.command == 'finish':
        return await Runner(config, None).finish(args.task,args.run,Path.cwd(),args.thread,json.loads(Path(args.evidence).read_text(encoding='utf-8-sig')))
    token = Path(config['token_file']).read_text(encoding='utf-8-sig').strip()
    async with connect(config['mcp_url'], token, account_name=config.get('account_name'),
                           user_id=config.get('user_id'),credential_id=config.get('credential_id')) as platform:
        runner = Runner(config, platform)
        if args.command == 'probe':
            await platform.call('list_my_tasks', {'status':['todo'], 'limit':1})
            return {'ok':True}
        if args.command == 'inspect':
            rows = await runner.pages(['draft','todo','in_progress','pending_review'])
            return {'tasks': [{'id': r['id'], 'number':r.get('number'), 'title':r['title'], 'status':r['status'], 'assignee_id':r.get('assignee_id'), 'project_id':r['project_id']} for r in rows]}
        if args.command == 'scan':
            if Path.cwd().resolve() != Path(config['controller_directory']).resolve():
                raise RunnerError('CONTROLLER_PROJECT_MISMATCH')
            result = await runner.scan(allow_rework=args.resume_authorized, completion=args.completion,
                                       desktop=getattr(args,'desktop',None),open_project=open_workspace)
            # Recover the exact dispatch payload after output loss without re-dispatching it.
            if not result.get('skipped'):
                atomic_json(Path(config['state_dir'])/'last-scan.json',result)
            return result
        if args.command == 'supervise':
            return await runner.supervise()
        if args.command == 'recover':
            if Path.cwd().resolve() != Path(config['controller_directory']).resolve():
                raise RunnerError('CONTROLLER_PROJECT_MISMATCH')
            return await runner.recover(args.task,args.run,args.confirm_worker_stopped,preserve_worktree=args.preserve_worktree)
        if args.command == 'fresh-rework':
            if Path.cwd().resolve()!=Path(config['controller_directory']).resolve():
                raise RunnerError('CONTROLLER_PROJECT_MISMATCH')
            return await runner.fresh_rework(args.task,args.run,args.thread)
        if args.command == 'attach':
            return await runner.attach(args.task, args.run, args.thread)
        common = (args.task, args.run, Path.cwd(), args.thread)
        if args.command == 'check':
            return await runner.worker_check(*common)
        if args.command == 'progress':
            return await runner.progress(*common, args.progress, args.note)
        if args.command == 'block':
            return await runner.block(*common, args.note)
        if args.command == 'submit':
            return await runner.submit(*common, json.loads(Path(args.evidence).read_text(encoding='utf-8-sig')))
        if args.command == 'read-file':
            return await runner.read_file(*common, args.file_id)
        if args.command == 'upload':
            return await runner.upload(*common, args.file)


def main():
    if sys.platform == 'win32':
        sys.stdout.reconfigure(encoding='utf-8')
    args = parser().parse_args()
    # Suppress HTTP/protocol logging, which can otherwise disclose inputs or URLs.
    previous_logging = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    stage = 'config'
    try:
        config = json.loads(Path(args.config).read_text(encoding='utf-8-sig'))
        config['_config_path'] = str(Path(args.config).resolve())
        stage = 'validation'
        validate_config(config)
        if args.command=='scan' and args.projects_stdin:
            try:
                args.desktop=desktop_projects(sys.stdin.buffer)
            except ValueError:
                raise RunnerError('PROJECT_LIST_INVALID') from None
        if args.command == 'wait-completion' and config.get('protocol') != 'opc_step_v1':
            if config.get('client','codex') != 'codex' or Path.cwd().resolve() != Path(config['controller_directory']).resolve():
                raise RunnerError('CONTROLLER_PROJECT_MISMATCH')
            print(json.dumps({'reason': Runner.wait_completion(config)}))
            return 0
        stage = 'state_lock'
        with state_lock(config['state_dir']):
            stage = 'execution'
            result = asyncio.run(execute(args, config))
        print(json.dumps(result, ensure_ascii=False))
    except PermissionError as error:
        # Do not echo exception text: it may contain credential/config values.
        print(json.dumps({'ok': False, 'code': 'LOCAL_PERMISSION_DENIED',
            'stage': stage, 'errno': error.errno, 'requires_client_approval': True,
            'hint': '本地访问被拒绝，不代表平台授权撤销。先按客户端审批机制取得该Runner命令所需访问，再重跑原命令；成功check前禁止代码操作，不因此直接block或recover。'}, ensure_ascii=False))
        return 1
    except Exception as error:
        print(json.dumps({'ok':False,'code':Runner.error_code(error)},ensure_ascii=False))
        return 1
    finally:
        logging.disable(previous_logging)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
