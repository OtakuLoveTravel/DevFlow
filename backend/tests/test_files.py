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
