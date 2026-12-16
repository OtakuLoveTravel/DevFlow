"""A truncated recording must not be presented as a successful partial transcription."""
import io
import wave

import pytest

from task_center import recognition06
from task_center.core.errors import AppError


@pytest.mark.parametrize('missing_bytes', [1, 32000])
def test_incomplete_pcm_rejected_before_loading_voice_model(monkeypatch, missing_bytes):
    memory = io.BytesIO()
    with wave.open(memory, 'wb') as output:
        output.setparams((1, 2, 16000, 0, 'NONE', ''))
        output.writeframes(bytes(64000))
    monkeypatch.setattr(recognition06, 'capabilities', lambda: {'audio': True})
    monkeypatch.setattr(recognition06, '_model', lambda _: pytest.fail('Model should not be loaded'))
    with pytest.raises(AppError, match='录音不完整') as error:
        recognition06.recognize('audio', memory.getvalue()[:-missing_bytes])
    assert error.value.status == 422
