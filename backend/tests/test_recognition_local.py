"""Opt-in, process-local recognition tests with synthetic fixtures and actual local engines."""
import io
import os
from pathlib import Path
import wave

from fastapi.testclient import TestClient
import pytest

from task_center import files
from task_center.models import File, Task
from test_mcp import mcp_db
from test_plugin_pairing import login

BASE = '/api/v1/feature-06'
pytestmark = pytest.mark.skipif(
    os.getenv('DEVFLOW_TEST_RECOGNITION') != '1',
    reason='Requires local recognition engines and synthetic fixtures, see verification-recognition.md',
)


@pytest.fixture(scope='module')
def web_app():
    # Register all feature tables before the isolated SQLite fixture creates its schema.
    from task_center.main import app
    return app


@pytest.fixture
def session(web_app, mcp_db, tmp_path, monkeypatch):
    monkeypatch.setattr(files, 'DATA_DIR', tmp_path)
    (tmp_path/'files').mkdir(exist_ok=True)
    client = TestClient(web_app)
    headers = login(client)
    result = client.post(BASE+'/options', json={'project_id':'p1'}, headers=headers)
    assert result.status_code == 200, result.text
    yield client, headers, result.json()['recognition']
    client.close()
    with mcp_db['factory']() as db:
        assert db.query(Task).count() == 0


@pytest.mark.parametrize('kind', ['png', 'jpeg'])
def test_real_screenshot_from_source_upload(session, kind):
    from PIL import Image, ImageDraw, ImageFont

    client, headers, enabled = session
    assert enabled['screenshot']
    image = Image.new('RGB', (850, 240), 'white')
    label = ImageDraw.Draw(image)
    font = ImageFont.truetype(os.environ['DEVFLOW_TEST_FONT'], 58)
    label.text((40, 20), '修复导出问题', font=font, fill='black')
    label.text((40, 125), 'DEVFLOW 2026', font=font, fill='black')
    stream = io.BytesIO()
    image.save(stream, format=kind.upper())
    upload = client.post('/api/v1/files', headers=headers, data={'kind':'source'},
                         files={'file': ('demo.'+kind, stream.getvalue(), 'image/'+kind)})
    assert upload.status_code == 200, upload.text
    payload = {'project_id':'p1', 'file_id': upload.json()['id']}
    path = BASE+'/recognize_screenshot'
    assert client.post(path, headers=headers, json={**payload, 'project_id':'p2'}).status_code == 403
    result = client.post(path, headers=headers, json=payload)
    assert result.status_code == 200, result.text
    assert result.headers['cache-control'] == 'no-store'
    body = result.json()
    assert not body['manual']
    assert ''.join(body['text'].split()) == '修复导出问题DEVFLOW2026', body['text']
    candidate = client.post(BASE+'/extract_material', headers=headers,
                            json={**payload, 'source':'screenshot', 'text':body['text']})
    assert candidate.status_code == 200
    assert ''.join(candidate.json()['items'][0]['original'].split()) == '修复导出问题'


def test_real_english_digits_and_silent_recording(session, mcp_db):
    client, headers, enabled = session
    assert enabled['audio']
    path = BASE+'/recognize/audio'

    def post(raw, project='p1'):
        return client.post(path, params={'project_id':project}, headers=headers,
                           files={'file':('digits.wav',raw,'audio/wav')})

    raw = Path(os.environ['DEVFLOW_TEST_DIGITS']).read_bytes()
    assert post(raw, project='p2').status_code == 403
    result = post(raw)
    assert result.status_code == 200, result.text
    assert result.headers['cache-control'] == 'no-store'
    body = result.json()
    assert not body['manual']
    assert body['text'].split() == 'one two three four five six seven eight nine zero'.split(), body['text']
    assert post(raw[:-32000]).status_code == 422
    silence = io.BytesIO()
    with wave.open(silence, 'wb') as output:
        output.setparams((1, 2, 16000, 0, 'NONE', ''))
        output.writeframes(bytes(32000))
    assert post(silence.getvalue()).json() == {'text':'', 'manual':True}
    with mcp_db['factory']() as db:
        assert db.query(File).count() == 0


def test_real_mandarin_task_transcription(session, mcp_db, monkeypatch):
    client, headers, _ = session
    monkeypatch.setenv('DEVFLOW_VOSK_MODEL', os.environ['DEVFLOW_TEST_CHINESE_MODEL'])
    path = BASE+'/recognize/audio'
    raw = Path(os.environ['DEVFLOW_TEST_CHINESE_WAV']).read_bytes()
    result = client.post(path, params={'project_id':'p1'}, headers=headers,
                         files={'file': ('spoken-task.wav', raw, 'audio/wav')})
    assert result.status_code == 200, result.text
    assert result.headers['cache-control'] == 'no-store'
    body = result.json()
    assert not body['manual']
    transcript = ''.join(body['text'].split())
    # Recognition is an editable suggestion. Measure the named sample without assuming exact punctuation.
    print('简中合成样本转写（去空格）', transcript)
    assert '周五' in transcript and '产品经理' in transcript
    reviewed = '请在周五之前修复导出问题。\n测试完成后通知产品经理。'
    preview = client.post(BASE+'/extract_material', headers=headers,
                          json={'project_id':'p1', 'source':'audio', 'text':reviewed})
    assert preview.status_code == 200
    assert [row['original'] for row in preview.json()['items']] == reviewed.splitlines()
    with mcp_db['factory']() as db:
        assert db.query(File).count() == 0
