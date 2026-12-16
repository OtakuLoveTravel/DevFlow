"""经本人点击的本地识别。仅使用管理员配置的本机程序、模型，不下载数据。"""
import io
import json
import os
from pathlib import Path
import threading
import wave
from functools import lru_cache
from importlib.util import find_spec

from task_center.content06 import Input, require
from task_center.core.errors import AppError

MAX_AUDIO = 10 * 1024 * 1024
_LOCK = threading.Lock()


class Picture(Input):
    file_id: str
    customer_id: str | None = None


def _configured(key, directory=False):
    path = Path(os.environ.get(key,''))
    return path.is_absolute() and (path.is_dir() if directory else path.is_file() and os.access(path,os.X_OK))


def capabilities():
    return dict(screenshot=_configured('DEVFLOW_TESSERACT') and all(
        find_spec(module) is not None for module in ('PIL','pytesseract')),
        audio=_configured('DEVFLOW_VOSK_MODEL',True) and find_spec('vosk') is not None)


def _ocr(raw):
    from PIL import Image
    import pytesseract
    with Image.open(io.BytesIO(raw),formats=('PNG','JPEG')) as image:
        require(image.width*image.height <= 12_000_000,'图片过大，请裁剪后重试',422)
        pytesseract.pytesseract.tesseract_cmd=os.environ['DEVFLOW_TESSERACT']
        return pytesseract.image_to_string(image.convert('RGB'),lang='chi_sim+eng',timeout=25)


@lru_cache(maxsize=1)
def _model(path):
    from vosk import Model
    return Model(model_path=path)


def _voice(raw):
    with wave.open(io.BytesIO(raw),'rb') as wav:
        require(wav.getnchannels()==1 and wav.getsampwidth()==2 and wav.getframerate()==16000
                and wav.getcomptype()=='NONE' and 0<wav.getnframes()<=300*16000,
                '需要 5 分钟以内的单声道 16 kHz、16 位 PCM WAV 文件',422)
        # wave permits a short read if the payload ends before its declared frame count.
        # Verify the last frame before handing any partial audio to the recognizer.
        wav.setpos(wav.getnframes()-1)
        require(len(wav.readframes(1))==2,'录音不完整，请重新选择原文件',422)
        wav.rewind()
        from vosk import KaldiRecognizer
        rec=KaldiRecognizer(_model(os.environ['DEVFLOW_VOSK_MODEL']),16000)
        parts=[]
        while chunk:=wav.readframes(4000):
            if rec.AcceptWaveform(chunk):
                parts.append(json.loads(rec.Result()).get('text',''))
        parts.append(json.loads(rec.FinalResult()).get('text',''))
        return '\n'.join(line for line in parts if line)


def recognize(kind,raw):
    require(capabilities().get(kind),'未启用本地识别，请手动补充文字',422)
    require(_LOCK.acquire(blocking=False),'识别服务忙，请稍后重试',409)
    try:
        text=(_ocr if kind=='screenshot' else _voice)(raw).strip()
        require(len(text)<=50000,'识别内容过长，请分段处理',422)
        return dict(text=text,manual=not text)
    except AppError:
        raise
    except Exception:
        raise AppError('RECOGNITION_FAILED','本地识别失败，请检查文件格式或手动补充文字',422) from None
    finally:
        _LOCK.release()


def screenshot(db,actor,a):
    from task_center import material_drafts, file_preview
    require(not actor.agent_id and actor.role!='viewer')
    file=material_drafts.authorized(db,actor,a.project_id,a.file_id,None,a.customer_id)
    require(file.filename.lower().endswith(('.png','.jpg','.jpeg')),'请使用 PNG 或 JPEG 截图',422)
    _,raw=file_preview.read_file(db,actor,file.id)
    return recognize('screenshot',raw)
