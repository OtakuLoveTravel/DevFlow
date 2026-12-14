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
from task_center.agent_runner.runner import Runner, RunnerError, state_lock, validate_config, atomic_json


def parser():
    p = argparse.ArgumentParser(description='Codex 本地任务调度与状态回填')
    p.add_argument('--config', required=True)
    commands = p.add_subparsers(dest='command', required=True)
    for name in ('scan', 'supervise', 'status', 'inspect'):
        commands.add_parser(name)
    for name in ('check', 'progress', 'block', 'submit', 'finish', 'attach', 'read-file', 'upload', 'recover'):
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
    return p


async def execute(args, config):
    if args.command == 'status':
        runner = Runner(config, None)
        return {'paused':runner.paused(), 'jobs': runner.public_jobs(), 'observed': runner.state.get('observed'), 'last_scan_at': runner.state.get('last_scan_at')}
    paused = config.get('paused', False) or (Path(config['state_dir'])/'PAUSED').exists()
    if paused and args.command in {'scan','supervise'}:
        return {'paused':True, 'dispatches':[], 'issues':[]}
    if paused and args.command != 'inspect':
        raise RunnerError('RUNNER_PAUSED')
    if args.command == 'finish':
        return await Runner(config, None).finish(args.task,args.run,Path.cwd(),args.thread,json.loads(Path(args.evidence).read_text()))
    token = Path(config['token_file']).read_text().strip()
    async with connect(config['mcp_url'], token, account_name=config.get('account_name')) as platform:
        runner = Runner(config, platform)
        if args.command == 'inspect':
            rows = await runner.pages(['draft','todo','in_progress','pending_review'])
            return {'tasks': [{'id': r['id'], 'number':r.get('number'), 'title':r['title'], 'status':r['status'], 'assignee_id':r.get('assignee_id'), 'project_id':r['project_id']} for r in rows]}
        if args.command == 'scan':
            if Path.cwd().resolve() != Path(config['controller_directory']).resolve():
                raise RunnerError('CONTROLLER_PROJECT_MISMATCH')
            result = await runner.scan()
            # Recover the exact dispatch payload after output loss without re-dispatching it.
            atomic_json(Path(config['state_dir'])/'last-scan.json',result)
            return result
        if args.command == 'supervise':
            return await runner.supervise()
        if args.command == 'recover':
            if Path.cwd().resolve() != Path(config['controller_directory']).resolve():
                raise RunnerError('CONTROLLER_PROJECT_MISMATCH')
            return await runner.recover(args.task,args.run,args.confirm_worker_stopped)
        if args.command == 'attach':
            job = runner.state['jobs'].get(args.task)
            if not job or job['run_id'] != args.run or not args.thread:
                raise RunnerError('RUN_MISMATCH')
            if job.get('thread_id') and job['thread_id'] != args.thread:
                raise RunnerError('THREAD_MISMATCH')
            if job['state'] not in {'dispatching','dispatch_uncertain','running'}:
                raise RunnerError('EXECUTION_STOPPED')
            job['thread_id'] = args.thread
            runner.save()
            return {'attached':True, 'task_id':args.task, 'thread_id':args.thread}
        common = (args.task, args.run, Path.cwd(), args.thread)
        if args.command == 'check':
            return await runner.worker_check(*common)
        if args.command == 'progress':
            return await runner.progress(*common, args.progress, args.note)
        if args.command == 'block':
            return await runner.block(*common, args.note)
        if args.command == 'submit':
            return await runner.submit(*common, json.loads(Path(args.evidence).read_text()))
        if args.command == 'read-file':
            return await runner.read_file(*common, args.file_id)
        if args.command == 'upload':
            return await runner.upload(*common, args.file)


def main():
    args = parser().parse_args()
    # Suppress HTTP/protocol logging, which can otherwise disclose inputs or URLs.
    logging.disable(logging.CRITICAL)
    stage = 'config'
    try:
        config = json.loads(Path(args.config).read_text())
        config['_config_path'] = str(Path(args.config).resolve())
        stage = 'validation'
        validate_config(config)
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
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
