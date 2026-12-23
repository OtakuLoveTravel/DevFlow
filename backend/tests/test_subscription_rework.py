import copy
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from task_center.agent_runner.runner import RunnerError
from test_agent_runner import setup_runner, run, commit
from test_worker_handoff import handoff, outcome


@pytest.mark.parametrize('separate_response',[True,False])
def test_rework_reuses_thread_and_accepts_one_verified_summary(handoff,separate_response):
    r,p,repo,clock,old_root=handoff
    outcome(old_root,commit(repo))
    assert run(r.scan())['submitted']
    clock[0]=time.time()
    p.task.update(status='in_progress',returned_for_changes=True,execution_lease=None,
                  latest_delivery={'id':'d1','version':1,'summary':'上次已完成导出',
                                   'reviews':[{'id':'r1','result':'reject','reason':'补齐日期筛选'}]})
    dispatch=run(r.scan(allow_rework=True))['dispatches'][0]
    assert dispatch['action']=='resume' and dispatch['thread_id']=='thread'
    assert '补齐日期筛选' in dispatch['prompt'] and '上次已完成导出' in dispatch['prompt']
    assert dispatch['run_id']!=old_root.name and not run(r.scan())['dispatches']
    with pytest.raises(RunnerError,match='THREAD_MISMATCH'):
        run(r.attach('t1',dispatch['run_id'],'different'))
    run(r.attach('t1',dispatch['run_id'],'thread'))
    root=r.handoff_root(r.state['jobs']['t1'])
    script=Path(__file__).resolve().parents[2]/'skills/devflow-task-worker/scripts/context.py'
    result=subprocess.check_output([sys.executable,str(script)],cwd=repo,env={**os.environ,'DEVFLOW_WORKER_ID':'thread'})
    assert json.loads(result)['assignment']['run_id']==root.name
    sha=commit(repo,'补齐日期')
    response='已补齐日期筛选并验证边界日期'
    outcome(root,sha,verification_rounds=[dict(command='pytest',exit_code=0,result='1 passed')],
            test_evidence='',**(dict(rework_response=response) if separate_response else dict(summary=response)))
    assert run(r.scan())['submitted']
    assert '已补齐日期筛选' in [args for name,args in p.calls if name=='submit_result'][-1]['summary']


def test_missing_original_never_opens_replacement(setup_runner):
    r,p,_,_=setup_runner
    p.task.update(status='in_progress',returned_for_changes=True,latest_delivery={
        'id':'d1','reviews':[{'result':'reject','reason':'重做'}]})
    result=run(r.scan())
    assert not result['dispatches'] and result['issues'][0]['code']=='REWORK_ORIGINAL_SESSION_REQUIRED'
    assert not any(n=='claim_task' for n,_ in p.calls)


@pytest.mark.parametrize('plain_folder',[True,False])
def test_documents_share_repo_and_upload_separate_files(setup_runner,plain_folder):
    r,p,repo,clock=setup_runner
    (repo/'.git/info/exclude').write_text('.agent-tmp/\n')
    head=commit(repo,'文档基线')
    original_repo=repo
    if plain_folder:
        repo=original_repo.parent/'普通目录'
        repo.mkdir()
        r.config['projects']['p1']['directory']=str(repo)
        p.task['execution_context']=dict(local_directory=str(repo),customer_id='customer')
    r.config['worker_handoff']=True
    tasks={f't{i}':dict(copy.deepcopy(p.task),type='document',id=f't{i}') for i in range(1,8)}
    original=p.call
    async def call(name,args):
        if name=='list_my_tasks':
            return {'items':[copy.deepcopy(t) for t in tasks.values() if t['status'] in args['status']],'next_cursor':None}
        if name=='prepare_upload':
            return dict(upload_id='u1',upload_url='/u1',expires_at='2099-01-01T00:00:00+00:00')
        if name=='complete_upload':return {'file_id':'file1'}
        p.task=tasks[args['task_id']]
        return await original(name,args)
    async def put(url,content):
        assert content==b'report'
    p.call=call
    p.put=put
    dispatches=run(r.scan())['dispatches']
    assert len(dispatches)==6
    assert all('PowerPoint' in d['prompt'] and '默认 Word' in d['prompt'] for d in dispatches)
    assert not run(r.scan())['dispatches']
    assert not r.non_document_busy()
    first=r.state['jobs']['t1']
    run(r.attach('t1',first['run_id'],'thread'))
    root=r.handoff_root(first)
    assignment=json.loads((root/'assignment.json').read_text())
    assert '默认 Word' in assignment['delivery_instructions']
    assert set(assignment['allowed_artifact_extensions'])=={'.docx','.xlsx','.pptx','.pdf'}
    directory=Path(assignment['output_directory'])
    directory.mkdir()
    path=directory/'report.docx'
    path.write_bytes(b'report')
    name=str(path.relative_to(repo))
    record={'path':name,'sha256':hashlib.sha256(b'report').hexdigest(),'size':6}
    outcome(root,'',artifact_paths=[name],document_artifacts=[dict(record,sha256='0'*64)])
    assert run(r.scan())['issues'][0]['code']=='DOCUMENT_ARTIFACT_INVALID'
    assert not any(n=='prepare_upload' for n,_ in p.calls)
    outcome(root,'',artifact_paths=[name],**({} if plain_folder else dict(document_artifacts=[record])))
    assert run(r.scan())['submitted']
    report=next(a for n,a in p.calls if n=='submit_result')
    assert report['file_ids']==['file1'] and '本地提交' not in report['summary']
    assert record['sha256'] in report['summary']
    assert subprocess.check_output(['git','rev-parse','HEAD'],cwd=original_repo,text=True).strip()==head


from test_mcp import mcp_db, published_task


@pytest.mark.parametrize('after_acceptance', [False, True])
def test_platform_reject_resume_and_resubmit_with_persisted_runner(mcp_db,setup_runner,after_acceptance):
    from task_center.agent_runner.runner import Runner
    from task_center.models import Project, UserWorkspace, Task
    from task_center.services import TaskService
    from task_center.entrypoints.mcp.service import dispatch

    class Platform:
        async def call(self,name,args):
            return dispatch(mcp_db['token'], name,args)['data']

    r,_,repo,_=setup_runner
    (repo/'.git/info/exclude').write_text('.agent-tmp/\n')
    commit(repo,'基线')
    with mcp_db['factory']() as db:
        db.get(Project,'p1').git_url='https://git.example/repo.git'
        db.add(UserWorkspace(user_id='alice',project_id='p1',local_directory=str(repo)))
        db.commit()
    task=published_task(mcp_db,title='返工验证')
    ident=task['id']
    r.config.update(worker_handoff=True,user_id='alice')
    thread='original-thread'
    for index in range(3):
        r=Runner(r.config,Platform())
        result=run(r.scan())
        assert result['dispatches'],result['issues']
        d=result['dispatches'][0]
        assert d['action']==('resume' if index else 'create')
        if index:
            assert d['thread_id']==thread and f'补充第{index}项' in d['prompt']
        run(r.attach(ident,d['run_id'],thread))
        root=r.handoff_root(r.state['jobs'][ident])
        outcome(root,commit(repo,f'交付第{index}轮'),thread_id=thread,rework_response=f'第{index}项已验证')
        result=run(r.scan())
        assert len(result['submitted'])==1,result['issues']
        assert not run(r.scan())['dispatches']
        with mcp_db['factory']() as db:
            service=TaskService(db,mcp_db['admin'])
            latest=service.list_deliveries(ident)[0]
            assert latest['version']==index+1
            service.action(ident,'reject' if index<2 and not after_acceptance else 'accept',dict(
                expected_version=db.get(Task,ident).version,delivery_id=latest['id'],
                delivery_version=latest['version'],reason=f'补充第{index+1}项'))
        if after_acceptance and index < 2:
            assert run(r.scan())['archived'] == [ident]
            assert ident not in r.state['jobs']
            with mcp_db['factory']() as db:
                TaskService(db,mcp_db['admin']).action(ident,'return_accepted',dict(
                    expected_version=db.get(Task,ident).version,delivery_id=latest['id'],
                    delivery_version=latest['version'],reason=f'补充第{index+1}项'))
    final=run(r.scan())
    assert not final['dispatches'] and final['archived']==[ident]
    assert ident not in r.state['jobs'] and r.state['history'][-1]['state']=='accepted'


def test_document_formats_checked_before_first_upload(handoff):
    from task_center.agent_runner.runner import UPLOAD_EXTENSIONS, DOCUMENT_EXTENSIONS
    from task_center.files import TYPES, DOCUMENT_EXTENSIONS as server_documents
    assert DOCUMENT_EXTENSIONS == server_documents
    assert UPLOAD_EXTENSIONS == set(TYPES)
    assert DOCUMENT_EXTENSIONS <= UPLOAD_EXTENSIONS
    r,p,repo,_,root=handoff
    p.task['type']='document'
    r.state['jobs']['t1']['snapshot']['type']='document'
    paths=[]
    for name in ('手册.DOCX','手册.HTML'):
        path=root/name
        path.write_text('部署说明')
        paths.append(str(path.relative_to(repo)))
    outcome(root,commit(repo),artifact_paths=paths)
    assert run(r.scan())['issues'][0]['code']=='DOCUMENT_FORMAT_UNSUPPORTED'
    assert not any(n in ('prepare_upload','submit_result') for n,_ in p.calls)


def test_document_mcp_rejects_html_before_allocating_upload(mcp_db):
    from task_center.core.errors import AppError
    from task_center.entrypoints.mcp.service import dispatch
    token=mcp_db['token']
    task=published_task(mcp_db,type='document',require_file=True)
    lease=dispatch(token,'claim_task',dict(request_id='lease',task_id=task['id'],expected_version=task['version']))['data']
    args=dict(task_id=task['id'],lease_id=lease['lease_id'],size=1,sha256='a'*64,content_type='text/plain')
    for suffix in ('.HTML','.htm','.png','.json','.md','.txt','.csv'):
        with pytest.raises(AppError) as error:
            dispatch(token,'prepare_upload',dict(args,request_id='reject'+suffix,filename='手册'+suffix))
        assert error.value.code=='DOCUMENT_FORMAT_UNSUPPORTED'
    assert dispatch(token,'prepare_upload',dict(args,request_id='ok',filename='手册.DOCX'))['data']['upload_id']


def test_rework_prompt_repeats_office_requirements():
    from task_center.agent_runner.worker import business_prompt
    prompt=business_prompt(dict(type='document',title='操作手册',latest_delivery={
        'reviews':[{'result':'reject','reason':'补充图表'}]}))
    assert all(text in prompt for text in ('补充图表','.docx','.xlsx','.pptx','不能只交 PDF','Markdown','HTML'))


@pytest.mark.asyncio
async def test_large_document_streaming_delivery(mcp_db,monkeypatch):
    from fastapi import FastAPI
    import httpx
    from task_center import files
    from task_center.core import database
    from task_center.entrypoints.mcp.api import router
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.agent_runner.runner import file_chunks, file_digest, valid_size
    from task_center.core.errors import AppError
    import zipfile
    base=mcp_db['tmp_path']
    for directory in ('files','tmp'):
        (base/directory).mkdir(exist_ok=True)
    monkeypatch.setattr(files,'DATA_DIR',base)
    monkeypatch.setattr(database,'DATA_DIR',base)
    task=published_task(mcp_db,type='document',require_file=True)
    token=mcp_db['token']
    claim=dispatch(token,'claim_task',dict(task_id=task['id'],request_id='claim',expected_version=task['version']))['data']
    common=dict(task_id=task['id'],lease_id=claim['lease_id'])
    app=FastAPI()
    app.include_router(router)
    ids=[]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer '+token}) as client:
        for path in (base/'手册.pdf',base/'演示.PPTX'):
            if path.suffix=='.pdf':
                from pypdf import PdfWriter
                writer=PdfWriter()
                writer.add_blank_page(width=100,height=100)
                with path.open('wb') as stream:
                    stream.write(b'%PDF-1.4\n')
                    stream.seek(21*1024*1024)
                    writer.write(stream)
            else:
                with zipfile.ZipFile(path,'w') as archive:
                    archive.writestr('ppt/presentation.xml','<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"/>')
                    archive.writestr('ppt/media/example.bin',bytes(21*1024*1024))
            assert path.stat().st_size>20*1024*1024 and valid_size(path)
            prepared=dispatch(token,'prepare_upload',dict(common,request_id=path.name,filename=path.name,
                size=path.stat().st_size,sha256=file_digest(path),content_type=files.TYPES[path.suffix.lower()]))['data']
            response=await client.put(prepared['upload_url'],content=file_chunks(path))
            assert response.status_code==200,response.text
            completed=dispatch(token,'complete_upload',dict(request_id='finish'+path.name,
                lease_id=claim['lease_id'],upload_id=prepared['upload_id']))['data']
            ids.append(completed['file_id'])
            args=dict(common,expected_version=claim['version'],file_ids=ids.copy(),summary='验证文档交付')
            if len(ids)==1:
                with pytest.raises(AppError) as error:
                    dispatch(token,'submit_result',dict(args,request_id='pdf-only'))
                assert error.value.code=='OFFICE_DOCUMENT_REQUIRED'
        assert dispatch(token,'submit_result',dict(args,request_id='final'))['data']['status']=='pending_review'


def test_recovered_rework_uses_history_for_same_rejected_delivery(handoff):
    from task_center.agent_runner.runner import Runner
    r,p,repo,clock,root=handoff
    outcome(root,commit(repo))
    assert run(r.scan())['submitted']
    p.task.update(status='in_progress',execution_lease=None,returned_for_changes=True,
                  latest_delivery={'id':'d1','version':2,'created_by':'u1',
                                   'reviews':[{'result':'reject','reason':'请补充部署说明'}]})
    d=run(r.scan())['dispatches'][0]
    run(r.attach('t1',d['run_id'],'thread'))
    run(r.recover('t1',d['run_id'],True))
    p.task['execution_lease']=None
    r=Runner(r.config,p)
    for field,value in [('version',3),('id','other'),('created_by','another')]:
        old=p.task['latest_delivery'][field]
        p.task['latest_delivery'][field]=value
        assert r.archived_binding(p.task) is None
        p.task['latest_delivery'][field]=old
    p.task['type']='document'
    dispatch=run(r.scan())['dispatches'][0]
    assert dispatch['action']=='resume' and dispatch['thread_id']=='thread'
    assert dispatch['run_id']!=d['run_id'] and '请补充部署说明' in dispatch['prompt']
    assert r.state['jobs']['t1']['execution_profile']=='document-output-v1'
    assert not run(r.scan())['dispatches']


@pytest.mark.parametrize('first',['document','development'])
def test_same_repo_document_and_one_developer_can_run_together(setup_runner,first):
    r,p,repo,clock=setup_runner
    (repo/'.git/info/exclude').write_text('.agent-tmp/\n')
    commit(repo,'基线')
    r.config['worker_handoff']=True
    kinds=[first,'development' if first=='document' else 'document','development']+['document']*5
    tasks={f't{i}':dict(copy.deepcopy(p.task),type=kind,id=f't{i}') for i,kind in enumerate(kinds)}
    original=p.call
    async def call(name,args):
        if name=='list_my_tasks':
            return {'items':[copy.deepcopy(t) for t in tasks.values() if t['status'] in args['status']],'next_cursor':None}
        if name=='prepare_upload':
            return dict(upload_id='u1',upload_url='/u1',expires_at='2099-01-01T00:00:00+00:00')
        if name=='complete_upload':return {'file_id':'file1'}
        p.task=tasks[args['task_id']]
        return await original(name,args)
    async def put(url,content):
        assert content==b'report'
    p.call=call
    p.put=put
    dispatched=run(r.scan())['dispatches']
    assert len(dispatched)==6 and 't2' not in r.state['jobs']
    assert sum(j.get('execution_profile')=='document-output-v1' for j in r.state['jobs'].values())==5
    doc=r.state['jobs']['t0' if first=='document' else 't1']
    run(r.attach(doc['task_id'],doc['run_id'],'thread'))
    root=r.handoff_root(doc)
    directory=root/'artifacts'
    directory.mkdir()
    path=directory/'report.docx'
    path.write_bytes(b'report')
    name=str(path.relative_to(repo))
    record={'path':name,'sha256':hashlib.sha256(b'report').hexdigest(),'size':6}
    commit(repo,'开发任务提交')
    (repo/'developer.txt').write_text('开发中的未提交内容')
    outcome(root,'',artifact_paths=[name],document_artifacts=[record])
    result=run(r.scan())
    assert result['submitted'][0]['task_id']==doc['task_id']
    assert [d['task_id'] for d in result['dispatches']]==['t7']
    assert not result['issues'] and 't2' not in r.state['jobs']


@pytest.mark.parametrize('authorized',[True,False])
def test_claim_order_across_pages_before_slot_limit(setup_runner,authorized):
    r,p,repo,_=setup_runner
    (repo/'.git/info/exclude').write_text('.agent-tmp/\n')
    commit(repo,'文档基线')
    r.config.update(worker_handoff=True,max_parallel_tasks=6)
    # Earlier pages contain lower priority work and an urgent but unavailable task.
    tasks={}
    for ident,priority,due in [
        ('low','low','2026-01-01'), ('unavailable','urgent','2026-01-01'),
        ('undated','high',None), ('later','high','2026-12-20'),
        ('normal','normal','2026-01-02'), ('urgent','urgent','2026-12-30'),
        ('earlier','high','2026-12-10'), ('return-low','low','2027-01-01'),
        ('return-high','high','2027-02-01')]:
        task=tasks[ident]=dict(copy.deepcopy(p.task),id=ident,type='document',priority=priority,due_date=due)
        if ident=='unavailable':
            task['allowed_actions']=[]
        if ident.startswith('return-'):
            task.update(status='in_progress',returned_for_changes=True,latest_delivery={
                'id':ident,'version':1,'reviews':[{'result':'reject','reason':'补充说明'}]})
            r.state['jobs'][ident]=dict(task_id=ident,state='pending_review',snapshot=task,
                thread_id='thread-'+ident,run_id='previous',directory=str(repo),
                project_id='desktop-p1',delivery_id=ident)
    original=p.call
    async def call(name,args):
        if name=='list_my_tasks':
            rows=[t for t in tasks.values() if t['status'] in args['status']]
            if args.get('cursor'):
                return {'items':copy.deepcopy(rows[4:]),'next_cursor':None}
            return {'items':copy.deepcopy(rows[:4]),'next_cursor':'next' if len(rows)>4 else None}
        p.task=tasks[args['task_id']]
        return await original(name,args)
    p.call=call
    result=run(r.scan(allow_rework=authorized))
    assert not result['issues']
    returns=['return-high','return-low']
    standard=['urgent','earlier','later','undated','normal','low']
    expected=(returns+standard)[:6]
    assert [d['task_id'] for d in result['dispatches']]==expected
    assert [a['task_id'] for n,a in p.calls if n=='claim_task']==expected
    for item in result['dispatches'][:2]:
        assert item['action']==('resume' if authorized else 'create')
        assert ('thread_id' in item)==authorized and '补充说明' in item['prompt']
    assert not result.get('deferred_rework')


def test_rework_restores_original_binding_after_replayed_claim_rejected(handoff):
    from task_center.agent_runner.client import PlatformError
    from task_center.agent_runner.runner import Runner
    runner,p,repo,_,root=handoff
    outcome(root,commit(repo))
    assert run(runner.scan())['submitted']
    p.task.update(status='in_progress',execution_lease=None,returned_for_changes=True,
                  latest_delivery={'id':'d1','version':1,'reviews':[{'result':'reject','reason':'补充说明'}]})
    p.timeout=True
    assert not run(runner.scan())['dispatches']
    runner=Runner(runner.config,p,now=runner.now)
    original=p.call
    async def reject(name,args):
        if name=='claim_task':
            raise PlatformError('VERSION_CONFLICT')
        return await original(name,args)
    p.call=reject
    run(runner.supervise())
    assert runner.state['jobs']['t1']['delivery_id']=='d1'
    p.call=original
    assert run(runner.scan())['dispatches'][0]['thread_id']=='thread'
