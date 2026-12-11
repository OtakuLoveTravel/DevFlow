from io import BytesIO
import base64
from docx import Document
from openpyxl import Workbook
from test_api import api_ctx
from task_center.models import File

PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jWZkAAAAASUVORK5CYII=')
def upload(c,name,raw):
 result=c.post('/api/v1/files',files={'file':(name,raw)},data={'kind':'output'});assert result.status_code==200,result.text;return result.json()['id']

def test_docx_preview_preserves_paragraph_table_picture_and_escapes_text(api_ctx):
 c,login,_,_=api_ctx;login('admin');doc=Document();doc.add_paragraph('一段正文<script>alert(1)</script>');doc.add_table(rows=1,cols=1).cell(0,0).text='表格内容';doc.add_picture(BytesIO(PNG));stream=BytesIO();doc.save(stream);ident=upload(c,'测试.docx',stream.getvalue())
 info=c.get('/api/v1/files/'+ident+'/preview');assert info.status_code==200 and info.json()['kind']=='document'
 result=c.get('/api/v1/files/'+ident+'/preview/content');assert result.status_code==200
 assert '一段正文' in result.text and '<table' in result.text and '表格内容' in result.text and 'data:image/png;base64,' in result.text
 assert '<script>' not in result.text and '&lt;script&gt;' in result.text
 assert "script-src 'none'" in result.headers['content-security-policy'] and 'sandbox' in result.headers['content-security-policy']
 assert result.headers['cache-control']=='no-store'
 assert result.headers['x-frame-options']=='SAMEORIGIN'
 assert "frame-ancestors 'self'" in result.headers['content-security-policy']
 assert c.get('/health/ready').headers['x-frame-options']=='DENY'

def test_preview_authorization_and_corrupt_file(api_ctx):
 c,login,factory,root=api_ctx;login('admin');ident=upload(c,'secret.txt',b'private content');login('alice')
 for suffix in ('/preview','/preview/content'):assert c.get('/api/v1/files/'+ident+suffix).status_code==404
 login('admin')
 with factory() as db:
  row=db.get(File,ident);row.filename='broken.docx';(root/'files'/row.storage_key).write_bytes(b'not a document');db.commit()
 bad=c.get('/api/v1/files/'+ident+'/preview/content');assert bad.status_code==422 and 'not a document' not in bad.text

def test_excel_preview_has_bounded_pages_safe_cells_and_valid_sheet(api_ctx):
 c,login,_,_=api_ctx;login('admin');book=Workbook();sheet=book.active;sheet.title='工作表';sheet.cell(1,1,'<img src=x onerror=alert(1)>')
 for n in range(2,122):sheet.cell(n,1,'第'+str(n)+'行')
 stream=BytesIO();book.save(stream);ident=upload(c,'任务.xlsx',stream.getvalue());info=c.get('/api/v1/files/'+ident+'/preview').json();assert info['pages']==3
 result=c.get('/api/v1/files/'+ident+'/preview/content?page=2');assert '第51行' in result.text and '第101行' not in result.text
 first=c.get('/api/v1/files/'+ident+'/preview/content');assert '&lt;img' in first.text and '<img src=x' not in first.text
 assert c.get('/api/v1/files/'+ident+'/preview/content?sheet=999').status_code==422

def test_image_preview_is_inline_and_text_is_escaped(api_ctx):
 c,login,_,_=api_ctx;login('admin');ident=upload(c,'image.png',PNG);result=c.get('/api/v1/files/'+ident+'/preview/content');assert result.content==PNG and result.headers['content-type']=='image/png';assert 'inline' in result.headers['content-disposition']
 ident=upload(c,'readme.txt',b'<script>no</script>');result=c.get('/api/v1/files/'+ident+'/preview/content');assert '<pre>' in result.text and '&lt;script&gt;' in result.text


def test_pdf_preview_inline_and_external_link_is_not_executed(api_ctx):
 from pypdf import PdfWriter
 c,login,_,_=api_ctx;login('admin');pdf=PdfWriter();pdf.add_blank_page(width=100,height=100);stream=BytesIO();pdf.write(stream);ident=upload(c,'document.pdf',stream.getvalue())
 result=c.get('/api/v1/files/'+ident+'/preview/content');assert result.status_code==200 and result.headers['content-type']=='application/pdf' and result.content.startswith(b'%PDF-')
 pdf.add_uri(0,'https://external.example.test',[0,0,50,50]);stream=BytesIO();pdf.write(stream);ident=upload(c,'linked.pdf',stream.getvalue())
 assert c.get('/api/v1/files/'+ident+'/preview/content').status_code==422
