"""Project-local worker guard. Stdlib only; no credentials, network or state writes."""
import json
import os
from pathlib import Path
import stat
import time


class WorkerStopped(Exception):
    pass


def latest_rejection(task):
    """Only the latest delivery and its final decision can define this round."""
    delivery = task.get('latest_delivery') or {}
    reviews = delivery.get('reviews') or []
    if not reviews or reviews[-1].get('result') != 'reject':
        return None
    review = reviews[-1]
    reason = (review.get('reason') or '').strip()
    if not reason:
        return None
    return {'delivery_id':delivery.get('id'), 'version':delivery.get('version'),
            'review_id':review.get('id'), 'reason':reason,
            'summary':delivery.get('summary') or ''}


DOCUMENT_INSTRUCTIONS = '请交付可编辑的 Office 原件。说明书、手册和一般文档用 Word（.docx），数据表用 Excel（.xlsx），演示汇报用 PowerPoint（.pptx）。未指定格式时默认 Word。仅在明确要求时附加 PDF，不能只交 PDF。不要交付 Markdown（.md）、HTML、TXT 或 CSV。'


def business_prompt(task):
    parts = ['任务来源：DevFlow', str(task['title']).strip()]
    seen = {parts[-1]}
    rejection = latest_rejection(task)
    if rejection:
        parts.append('本轮退回意见\n' + rejection['reason'])
        summary = rejection['summary'].split('\n本地提交：')[0].split('\n文档附件独立交付')[0].strip()
        if summary:
            parts.append('上次交付摘要\n' + summary[:1200])
        parts.append('按最新要求逐项修正并复验，在交付时说明每项调整和验证结果。')
    for field, label in [('ai_instructions','任务要求'), ('description','任务说明'), ('acceptance_criteria','验收要求'), ('deliverable','交付内容')]:
        value = task.get(field)
        if isinstance(value, str) and value.strip() and value.strip() not in seen:
            parts.append(label+'：\n'+value.strip())
            seen.add(value.strip())
    if task.get('type') == 'document':
        parts.append(DOCUMENT_INSTRUCTIONS)
    return '\n\n'.join(parts)


def project_path(path, directory):
    root = Path(directory).resolve(strict=True)
    path = Path(path).absolute()
    if not path.is_relative_to(root) or '..' in path.relative_to(root).parts:
        raise WorkerStopped('LOCAL_PATH_OUTSIDE_PROJECT')
    current = root
    for part in path.relative_to(root).parts:
        current = current / part
        if current.is_symlink() or (os.name == 'nt' and current.is_junction()):
            raise WorkerStopped('LOCAL_SYMLINK_REJECTED')
    return path


def windows_read_fd(path):
    """Check the actual handle before reading, including ancestor junctions."""
    import ctypes
    from ctypes import wintypes
    import msvcrt
    path = Path(path).absolute()
    if path.is_symlink() or path.is_junction():
        raise WorkerStopped('LOCAL_SYMLINK_REJECTED')
    fd = os.open(path, os.O_RDONLY | os.O_BINARY)
    try:
        final_path = ctypes.WinDLL('kernel32', use_last_error=True).GetFinalPathNameByHandleW
        final_path.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
        final_path.restype = wintypes.DWORD
        buf = ctypes.create_unicode_buffer(32768)
        count = final_path(msvcrt.get_osfhandle(fd), buf, len(buf), 0)
        if not 0 < count < len(buf):
            raise WorkerStopped('LOCAL_FILE_INVALID')
        name = buf.value.removeprefix('\\\\?\\')
        if name.startswith('UNC\\'):
            name = '\\\\' + name[4:]
        if Path(name) != path:
            raise WorkerStopped('LOCAL_SYMLINK_REJECTED')
        return fd
    except BaseException:
        os.close(fd)
        raise


def read_json(path):
    if os.name == 'nt':
        fd = windows_read_fd(path)
    else:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise WorkerStopped('LOCAL_FILE_INVALID')
        data = stream.read(2097153)
    if len(data) > 2097152:
        raise WorkerStopped('LOCAL_FILE_TOO_LARGE')
    value = json.loads(data)
    if not isinstance(value, dict):
        raise WorkerStopped('LOCAL_FILE_INVALID')
    return value


def check_assignment(path, directory, thread_id, *, now=None):
    path = project_path(path, directory)
    assignment = read_json(path)
    control = read_json(project_path(path.parent/'control.json', directory))
    now = time.time() if now is None else now
    if (not thread_id or control.get('thread_id') != thread_id
            or not control.get('allowed') or control.get('valid_until', 0) <= now
            or control.get('run_id') != assignment.get('run_id')
            or control.get('requirements_sha256') != assignment.get('requirements_sha256')
            or Path(assignment.get('directory', '')).resolve() != Path(directory).resolve()):
        raise WorkerStopped('LOCAL_EXECUTION_STOPPED')
    return assignment
