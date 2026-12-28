#!/usr/bin/env python3
"""Read the bound local assignment or record its completion. No network or platform credentials."""
import argparse
import sys
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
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
                if control.get('result_issue'):
                    matched['result_issue']=control['result_issue']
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


def complete(result, thread_id, data):
    worker=worker_module()
    assignment=result['assignment']
    directory=Path.cwd().resolve()
    allowed={'summary','test_evidence','verification_rounds','delivery_review','rework_response','artifact_paths','links','commit_sha','changed_files'}
    if not isinstance(data,dict) or set(data)-allowed:
        raise ValueError('RESULT_FIELDS_INVALID')
    if not data.get('summary') and data.get('rework_response'):
        data['summary']=data['rework_response']
    worker.validate_completion(data)
    paths=data.get('artifact_paths',[])
    if not isinstance(paths,list) or len(paths)>20:
        raise ValueError('ARTIFACTS_INVALID')
    isolated=assignment.get('execution_profile') in ('document-output-v1','report-output-v1')
    folder=assignment.get('execution_profile')=='folder-v1'
    if folder:
        data['source_records']=worker.source_records(directory,data.get('changed_files'),assignment['started_ns'])
    if (isolated or folder) and data.get('commit_sha'):
        raise ValueError('DOCUMENT_COMMIT_FORBIDDEN')
    for raw in paths:
        if not isinstance(raw,str) or Path(raw).is_absolute():
            raise ValueError('ARTIFACTS_INVALID')
        path=worker.project_path(directory/raw,directory)
        if not path.is_file() or not path.stat().st_size or (isolated and not path.is_relative_to(assignment['output_directory'])):
            raise ValueError('ARTIFACTS_INVALID')
        if assignment.get('allowed_artifact_extensions') and path.suffix.lower() not in assignment['allowed_artifact_extensions']:
            raise ValueError('DOCUMENT_FORMAT_UNSUPPORTED')
    if len(set(paths))!=len(paths):
        raise ValueError('ARTIFACTS_INVALID')
    if assignment['task'].get('require_file') and not paths:
        raise ValueError('REQUIRED_FILE_MISSING')
    if assignment.get('execution_profile')=='document-output-v1' and not any(
            Path(raw).suffix.lower() in ('.docx','.xlsx','.pptx') for raw in paths):
        raise ValueError('OFFICE_DOCUMENT_REQUIRED')
    if not isolated and not folder:
        def git(*args):
            return subprocess.run(['git','--no-optional-locks',*args],capture_output=True,timeout=20,
                                  creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        status=git('status','--porcelain=v1','-z','--untracked-files=all','--no-renames')
        if status.returncode:
            raise ValueError('GIT_CHECK_FAILED')
        paths={os.fsdecode(row[3:]) for row in status.stdout.split(b'\0') if row}
        if paths!=set(assignment.get('protected_paths',[])):
            raise ValueError('WORKSPACE_DIRTY')
        head=git('rev-parse','--verify','HEAD')
        sha=head.stdout.decode().strip() if not head.returncode else ''
        if data.get('commit_sha') and data['commit_sha']!=sha:
            raise ValueError('COMMIT_INVALID')
        if sha and sha!=assignment.get('base_head'):
            data['commit_sha']=sha
        elif assignment['task'].get('type') not in ('ticket','requirement'):
            raise ValueError('COMMIT_REQUIRED')
        else:
            data.pop('commit_sha',None)
    return write_result(result, thread_id, data, 'completed')


def blocked(result, thread_id, data):
    if (not isinstance(data, dict) or set(data) != {'summary'} or not isinstance(data['summary'], str)
            or not 1 <= len(data['summary'].strip()) <= 1000):
        raise ValueError('BLOCK_REASON_REQUIRED')
    return write_result(result, thread_id, {'summary': data['summary'].strip()}, 'blocked')


def write_result(result, thread_id, data, status):
    worker = worker_module()
    assignment = result['assignment']
    directory = Path.cwd().resolve()
    data.update(status=status,run_id=assignment['run_id'],thread_id=thread_id,
                requirements_sha256=assignment['requirements_sha256'])
    path=worker.project_path(result['result_path'],directory)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as output:
        tmp=Path(output.name)
        output.write(json.dumps(data,ensure_ascii=False).encode())
    try:
        current=worker.check_assignment(Path(result['assignment_path']),directory,thread_id)
        if current['requirements_sha256']!=data['requirements_sha256'] or current['run_id']!=data['run_id']:
            raise ValueError('REQUIREMENTS_CHANGED_REVERIFY')
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)
    return {'recorded':True,'status':status,'run_id':assignment['run_id']}


def main():
    if sys.platform == 'win32':
        sys.stdout.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser(description='读取本人任务单或记录本轮成果')
    parser.add_argument('--wait',type=float,default=0)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--complete',action='store_true',help='从标准输入读取成果 JSON，自动补齐绑定信息并写入本轮结果')
    mode.add_argument('--blocked',action='store_true',help='从标准输入读取仅含 summary 的阻塞原因，停止本轮，保留现场')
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
            if args.complete or args.blocked:
                raw=sys.stdin.buffer.read(1048577)
                if len(raw)>1048576:
                    raise ValueError('LOCAL_FILE_TOO_LARGE')
                record = blocked if args.blocked else complete
                result=record(result,binding,json.loads(raw.decode('utf-8-sig')))
            elif args.review is not None:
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
