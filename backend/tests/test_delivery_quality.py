"""Offline worker checks; synthetic files only. No external runtime dependencies."""
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import time
import zipfile

import pytest

from task_center.agent_runner.worker import quality_checklist, review_delivery
from test_agent_runner import setup_runner, run, commit
from test_worker_handoff import handoff, outcome
from test_worker_skill import package


@pytest.mark.parametrize('kind,title,expected', [
    ('requirement','客户管理界面',{'REQ','CODE','UI'}), ('ticket','投诉处理',{'REPRO','REG','REPLY'}),
    ('bug','导出按钮异常',{'REPRO','REG','UI','CODE'}), ('development','后端接口',{'CODE'}),
    ('document','表格及汇报材料',{'DOC','SHEET','SLIDE'}),
])
def test_checklist(kind,title,expected):
    task=dict(type=kind,title=title,acceptance_criteria='可检索\n\n可导出',
              latest_delivery={'reviews':[{'result':'return_accepted','reason':'复查'}]})
    items=quality_checklist(task)
    assert all(set(item)=={'id','check','evidence'} and item['evidence'] for item in items)
    ids={row['id'] for row in items}
    assert ids >= expected|{'A1','A2','TEXT','REWORK'}
    if kind=='document':
        assert 'CODE' not in ids


def office(path,content):
    with zipfile.ZipFile(path,'w') as archive:
        for name,data in content.items():
            archive.writestr(name,data)
    return path


def test_word_paragraphs_ppt_slides_and_referenced_cells(tmp_path):
    doc=office(tmp_path/'客户保密.docx',{'word/document.xml':
        '<document xmlns="urn:w"><p><r><t>项目甲内部资料</t></r></p><p><r><t>希望这对</t></r><r><t>您有帮助</t></r></p></document>'})
    ppt=office(tmp_path/'客户保密.pptx',{'ppt/slides/slide3.xml':
        '<sld xmlns="urn:p"><p><t>点击此处添加标题</t></p></sld>',
        'ppt/notesSlides/notesSlide1.xml':'<p><t>【待填写】</t></p>'})
    xlsx=office(tmp_path/'客户保密.xlsx',{'xl/sharedStrings.xml':
        '<sst><si><t>Hope this helps</t></si><si><t>【待填写】</t></si></sst>',
        'xl/worksheets/sheet2.xml':
        '<worksheet><row><c t="s"><v>1</v></c><c t="inlineStr"><is><t>作为一个AI助手</t></is></c>'
        '<c t="str"><f>TEXT()</f><v>【待补充】</v></c></row></worksheet>'})
    files=[doc,ppt,xlsx]
    before=[path.read_bytes() for path in files]
    warnings=review_delivery('数据未变。','',files)
    assert len(warnings)==4
    assert '附件1，段落2' in warnings[0] and '幻灯片部件3' in warnings[1]
    assert '工作表部件2第1格' in warnings[2] and '工作表部件2第2格' in warnings[3]
    assert all(x not in str(warnings) for x in ['项目甲','客户保密',str(tmp_path),'希望这对','点击此处'])
    assert before==[path.read_bytes() for path in files]


def test_no_false_positives_or_file_execution(tmp_path):
    doc=tmp_path/'正常.md'
    doc.write_text('首先进行回归，然后核对来源。控制器使用闭环反馈。\n```text\n【待填写】\n```\n系统尚未上线。')
    assert review_delivery('已修正截至日期，未修改公式。','因此，请复核材料。',[doc])==[]
    malformed=office(tmp_path/'外部引用.docx',{'word/document.xml':
        '<!DOCTYPE foo [<!ENTITY x SYSTEM "file:///missing">]><document><p><t>&x;</t></p></document>'})
    oversized=office(tmp_path/'超限.pptx',{'ppt/slides/slide1.xml':b'x'*(4*1024*1024+1)})
    unsupported=tmp_path/'截图.png'
    unsupported.write_bytes(b'fake')
    hints=review_delivery('','',[malformed,oversized,unsupported])
    assert len(hints)==3 and all('人工核对' in hint for hint in hints)
    many=tmp_path/'many.txt'
    many.write_text('【待填写】\n'*100)
    assert len(review_delivery('','',[many]))==10


def test_installed_cli_checks_binding_and_artifact_boundary(tmp_path,handoff):
    _,_,repo,_,root=handoff
    source=package(tmp_path/'packaged')
    control=json.loads((root/'control.json').read_text())
    control['valid_until']=time.time()+120
    (root/'control.json').write_text(json.dumps(control))
    directory=root/'artifacts'
    directory.mkdir(exist_ok=True)
    out=directory/'保密.txt'
    out.write_text('【待填写】')
    assert json.loads((root/'assignment.json').read_text())['quality_checklist']
    def invoke(path,binding='thread'):
        args=[sys.executable,'-S',str(source/'scripts/context.py'),'--review',str(path),'--stdin']
        return subprocess.run(args,cwd=repo,env={**os.environ,'DEVFLOW_WORKER_ID':binding},
                              capture_output=True,input='希望这对您有帮助'.encode())
    result=invoke(out)
    assert result.returncode==0
    assert len(json.loads(result.stdout)['quality_warnings'])==2
    assert '保密' not in result.stdout.decode()
    assert invoke(root/'assignment.json').returncode==1
    assert invoke(out,'someone-else').returncode==1
    link=directory/'link.txt'
    link.symlink_to(root/'assignment.json')
    assert invoke(link).returncode==1
    packaged=source/'scripts/worker.py'
    assert packaged.read_bytes()==(Path(__file__).parents[1]/'src/task_center/agent_runner/worker.py').read_bytes()


@pytest.mark.parametrize('support',['current','legacy','error'])
def test_runner_negotiates_without_trusting_worker_text(handoff,support):
    runner,platform,repo,_,root=handoff
    path=root/'保密.txt'
    path.write_text('【待填写】')
    original=platform.call
    async def call(name,args):
        if name=='prepare_upload':
            return dict(upload_id='art',upload_url='/upload',expires_at='2099-01-01T00:00:00+00:00')
        if name=='complete_upload':
            return dict(file_id='out')
        return await original(name,args)
    async def put(url,content):
        assert content==path.read_bytes()
    async def list_tools():
        if support=='error':
            raise RuntimeError('offline')
        properties={'quality_warnings':{},'delivery_review':{}} if support=='current' else {}
        return SimpleNamespace(tools=[SimpleNamespace(name='submit_result',input_schema={'properties':properties})])
    platform.call=call
    platform.put=put
    platform.session=SimpleNamespace(list_tools=list_tools)
    outcome(root,commit(repo),summary='希望这对您有帮助',delivery_review='核对了文案',
            quality_warnings=['伪造原文'],artifact_paths=[str(path.relative_to(repo))])
    assert run(runner.scan())['submitted']
    body,=[args for name,args in platform.calls if name=='submit_result']
    assert body['summary'].startswith('希望这对您有帮助')
    assert '伪造原文' not in str(body)
    if support=='current':
        assert len(body['quality_warnings'])==2
        assert '保密' not in str(body['quality_warnings'])
        assert body['delivery_review']=='核对了文案'
    else:
        assert 'quality_warnings' not in body and 'delivery_review' not in body


def test_real_word_and_excel_outputs_remain_unchanged(tmp_path):
    from docx import Document
    from openpyxl import Workbook, load_workbook
    word=Document()
    word.add_paragraph('日期与统计范围')
    p=word.add_paragraph()
    p.add_run('希望以上')
    p.add_run('对您有所帮助！')
    doc=tmp_path/'brief.docx'
    word.save(doc)
    wb=Workbook()
    ws=wb.active
    ws['A1']='【待补充】'
    ws['B1']='=1+1'
    book=tmp_path/'report.xlsx'
    wb.save(book)
    warnings=review_delivery('','',[doc,book])
    assert len(warnings)==2 and '段落2' in warnings[0] and '工作表部件1' in warnings[1]
    assert load_workbook(book).active['B1'].value=='=1+1'
    assert Document(doc).paragraphs[1].text=='希望以上对您有所帮助！'


def test_repeated_shared_strings_have_bounded_inspection(tmp_path):
    xlsx=office(tmp_path/'repeated.xlsx',{'xl/sharedStrings.xml':
        '<sst><si><t>'+('x'*1024*1024)+'</t></si></sst>',
        'xl/worksheets/sheet1.xml':'<worksheet><row>'+('<c t="s"><v>0</v></c>'*32)+'</row></worksheet>'})
    warnings=review_delivery('','',[xlsx])
    assert len(warnings)==1 and '人工核对' in warnings[0]
