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
