#!/usr/bin/env python3
"""Read only project-local assignment for this thread; stdlib only."""
import argparse
import sys
import importlib.util
import json
import os
from pathlib import Path
import time
from functools import cache


@cache
def worker_module():
    path = Path(__file__).with_name('worker.py')
    if not path.exists():
        path = Path(__file__).resolve().parents[3]/'backend/src/task_center/agent_runner/worker.py'
    spec = importlib.util.spec_from_file_location('devflow_local_worker', path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def context(directory, thread_id, wait=0):
    if not thread_id:
        raise ValueError('THREAD_ID_REQUIRED')
    worker = worker_module()
    directory = Path(directory).resolve()
    deadline = time.monotonic()+wait
    while True:
        pending = False
        matched = None
        stopped = False
        candidates = list((directory/'.agent-tmp/devflow').glob('*/control.json'))
        for path in candidates:
            try:
                path = worker.project_path(path, directory)
                control = worker.read_json(path)
            except (OSError,ValueError,worker.WorkerStopped):
                continue  # Unrelated damaged history cannot block a valid binding.
            if control.get('thread_id') == thread_id:
                # Rework keeps the same conversation but always gets a new run and checkpoint.
                if not control.get('allowed') or control.get('valid_until',0)<=time.time():
                    stopped = True
                    continue
                if matched:
                    raise ValueError('AMBIGUOUS_THREAD_BINDING')
                assignment = worker.check_assignment(path.parent/'assignment.json', directory, thread_id)
                matched = {'assigned':True, 'assignment':assignment, 'assignment_path':str(path.parent/'assignment.json'), 'result_path':str(path.parent/'result.json')}
            if not control.get('thread_id'):
                try:pending=pending or time.time()-(path.parent/'assignment.json').stat().st_mtime<900
                except OSError:pass
        if matched:
            return matched
        if stopped and not pending:
            raise worker.WorkerStopped('LOCAL_EXECUTION_STOPPED')
        if not pending or time.monotonic()>=deadline:
            raise ValueError('THREAD_BINDING_PENDING' if pending else 'THREAD_ASSIGNMENT_NOT_FOUND')
        time.sleep(0.25)


def main():
    if sys.platform == 'win32':
        sys.stdout.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser(description='只读当前会话的DevFlow任务信息')
    parser.add_argument('--wait',type=float,default=0)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--review',nargs='*',metavar='FILE',help='只读核查本轮 artifacts 内的成果，可追加 --stdin 检查交付说明')
    parser.add_argument('--stdin',action='store_true',help='配合 --review 从标准输入读取纯文本交付说明')
    mode.add_argument('--render',help='由调度器渲染任务消息；须为当前项目内assignment.json')
    args=parser.parse_args()
    try:
        if not 0<=args.wait<=30:raise ValueError('WAIT_INVALID')
        if args.stdin and args.review is None:
            raise ValueError('REVIEW_REQUIRED')
        if args.render:
            worker=worker_module()
            assignment=worker.read_json(worker.project_path(Path(args.render),Path.cwd()))
            print(worker.business_prompt(assignment['task']))
        else:
            binding = os.environ.get('DEVFLOW_WORKER_ID') or os.environ.get('CODEX_THREAD_ID','')
            result=context(Path.cwd(),binding,args.wait)
            if args.review is not None:
                worker=worker_module()
                root=Path(result['assignment_path']).parent/'artifacts'
                if not args.review and not args.stdin:
                    raise ValueError('REVIEW_INPUT_REQUIRED')
                if len(args.review)>20:
                    raise ValueError('TOO_MANY_ARTIFACTS')
                paths=[]
                for name in args.review:
                    path=worker.project_path(Path.cwd()/name,Path.cwd())
                    if not path.is_relative_to(root) or not path.is_file():
                        raise ValueError('REVIEW_OUTPUT_ONLY')
                    paths.append(path)
                prose=sys.stdin.buffer.read(1048577) if args.stdin else b''
                if len(prose)>1048576:
                    raise ValueError('LOCAL_FILE_TOO_LARGE')
                result={'quality_warnings':worker.review_delivery(prose.decode('utf-8-sig'),'',paths),
                        'automatic_check_only':True}
            print(json.dumps(result,ensure_ascii=False))
        return 0
    except Exception as error:
        code=str(error) if isinstance(error,(ValueError,worker_module().WorkerStopped)) else type(error).__name__
        print(json.dumps({'ok':False,'code':code,'retryable':code=='THREAD_BINDING_PENDING'}));return 1


if __name__=='__main__':raise SystemExit(main())
