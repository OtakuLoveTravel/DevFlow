from io import BytesIO
from zipfile import ZipFile
import pytest
from task_center.core.errors import AppError
from task_center.files import validate_and_parse

@pytest.mark.parametrize('attr',["TargetMode='External'",'TargetMode="External"',"TargetMode = 'External'"])
def test_external_relationship_xml_variants_rejected(attr):
    from docx import Document
    raw=BytesIO();Document().save(raw)
    source=ZipFile(BytesIO(raw.getvalue()));target=BytesIO()
    with ZipFile(target,'w') as out:
        for item in source.infolist():out.writestr(item,source.read(item.filename))
        out.writestr('word/_rels/extra.xml.rels',f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="x" Target="https://example.com" {attr}/></Relationships>')
    with pytest.raises(AppError) as e:validate_and_parse('doc.docx',target.getvalue())
    assert e.value.code=='FILE_REJECTED'

@pytest.mark.asyncio
async def test_file_parsing_runs_off_http_event_loop(tmp_path,monkeypatch):
    import threading
    from fastapi import UploadFile
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from task_center.core.database import Base
    from task_center.core.security import Principal
    from task_center.models import User
    from task_center import files
    engine=create_engine(f'sqlite:///{tmp_path}/files.sqlite3')
    Base.metadata.create_all(engine);(tmp_path/'files').mkdir();monkeypatch.setattr(files,'DATA_DIR',tmp_path)
    parsed_threads=[];parse=files.validate_and_parse
    def observe(*args):
        parsed_threads.append(threading.get_ident());return parse(*args)
    monkeypatch.setattr(files,'validate_and_parse',observe)
    with Session(engine) as db:
        db.add(User(id='admin',email='test@example.local',name='管理员',password_hash='x',role='admin'));db.commit()
        await files.save_upload(db,Principal('admin','admin','管理员'),UploadFile(filename='材料.txt',file=BytesIO(b'synthetic document')),kind='source')
    assert parsed_threads and parsed_threads[0]!=threading.get_ident()
    engine.dispose()


@pytest.mark.parametrize('target,tag,allowed', [
    ('https://example.org/manual', 'w:hyperlink', True),
    ('https://example.org/image', 'a:blip', False),
    ('file:///tmp/example', 'w:hyperlink', False),
    ('https://user@example.org/', 'w:hyperlink', False),
    ('javascript:alert(1)', 'w:hyperlink', False),
])
def test_docx_only_allows_passive_https_hyperlinks(target, tag, allowed):
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    doc = Document()
    p = doc.add_paragraph('技术参数')
    rel = doc.part.relate_to(target, RT.HYPERLINK, is_external=True)
    node = OxmlElement(tag)
    node.set(qn('r:id' if tag == 'w:hyperlink' else 'r:link'), rel)
    p._p.append(node)
    raw = BytesIO()
    doc.save(raw)
    if allowed:
        _, text, status, _ = validate_and_parse('核对表.docx', raw.getvalue())
        assert status == 'parsed' and '技术参数' in text and target not in text
    else:
        with pytest.raises(AppError, match='外部引用'):
            validate_and_parse('核对表.docx', raw.getvalue())


@pytest.mark.parametrize('suffix',['docx','xlsx','pptx','pdf'])
def test_office_and_pdf_retain_storage_quota_without_20_mib_limit(monkeypatch,suffix):
    from task_center import files
    size=80*1024*1024
    files.check_upload_size('test.'+suffix,size)
    with pytest.raises(AppError):
        files.check_upload_size('test.csv',size)
    monkeypatch.setattr(files,'MAX_STORAGE',size-1)
    with pytest.raises(AppError):
        files.check_upload_size('test.'+suffix,size)


def test_pptx_rejects_renamed_documents_and_embedded_programs():
    for payload in ['word/document.xml','ppt/vbaProject.bin']:
        buf=BytesIO()
        with ZipFile(buf,'w') as archive:
            if payload.startswith('ppt/'):
                archive.writestr('ppt/presentation.xml','<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"/>')
            archive.writestr(payload,b'invalid')
        with pytest.raises(AppError):
            validate_and_parse('slides.pptx',buf.getvalue())
