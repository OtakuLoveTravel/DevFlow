"""Project-local worker guard. Stdlib only; no credentials, network or state writes."""
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
import stat
import time


class WorkerStopped(Exception):
    pass


def validate_completion(evidence):
    """执行会话写入前与调度送验前共用同一校验，允许复验覆盖之前的失败。"""
    if not isinstance(evidence.get('summary'),str) or not evidence['summary'].strip():
        raise ValueError('EVIDENCE_REQUIRED')
    links = evidence.get('links') or []
    if isinstance(links,str):
        links = [links]
    if not isinstance(links,list) or len(links)>100:
        raise ValueError('DELIVERY_LINK_INVALID')
    normalized = []
    for item in links:
        link = {'url':item.strip()} if isinstance(item,str) else item
        if not isinstance(link,dict) or not isinstance(link.get('url'),str):
            raise ValueError('DELIVERY_LINK_INVALID')
        try:
            url = urlsplit(link['url'])
        except ValueError:
            raise ValueError('DELIVERY_LINK_INVALID') from None
        if url.scheme not in ('http','https') or not url.hostname or url.username or url.password:
            raise ValueError('DELIVERY_LINK_INVALID')
        normalized.append(link)
    if 'links' in evidence:
        evidence['links']=normalized
    rounds = evidence.get('verification_rounds', [])
    if not isinstance(rounds,list) or any(
            not isinstance(v,dict) or type(v.get('exit_code')) is not int
            or any(not isinstance(v.get(k),str) or not v[k].strip() for k in ('command','result'))
            for v in rounds):
        raise ValueError('VERIFICATION_REQUIRED')
    if rounds and rounds[-1]['exit_code']!=0:
        raise ValueError('VERIFICATION_FAILED')
    if evidence.get('test_evidence') is not None and not isinstance(evidence['test_evidence'],str):
        raise ValueError('EVIDENCE_REQUIRED')


def latest_rejection(task):
    """Only the latest delivery and its final decision can define this round."""
    delivery = task.get('latest_delivery') or {}
    reviews = delivery.get('reviews') or []
    if not reviews or reviews[-1].get('result') not in ('reject','return_accepted'):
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


def source_records(directory, names, started_ns):
    """非 Git 目录只核对会话明确列出的改动，不遍历或上传项目源码。"""
    if not isinstance(names, list) or not names or any(not isinstance(name,str) for name in names):
        raise ValueError('CHANGED_FILES_REQUIRED')
    root = Path(directory).resolve(strict=True)
    records = []
    for name in dict.fromkeys(names):
        relative = Path(name)
        if relative.is_absolute() or not relative.parts or any(
                part.lower() in ('.git','.agent-tmp') for part in relative.parts):
            raise ValueError('CHANGED_FILE_INVALID')
        path = project_path(root/relative,root)
        if not path.is_file() or path.stat().st_mtime_ns < started_ns:
            raise ValueError('CHANGED_FILE_INVALID')
        fd = windows_read_fd(path) if os.name=='nt' else os.open(path,os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise ValueError('CHANGED_FILE_INVALID')
            digest = hashlib.file_digest(stream,'sha256').hexdigest()
        records.append({'path':name,'sha256':digest})
    return records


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


def quality_checklist(task):
    """Generate evidence requests. Never mark an item as verified from its presence."""
    import re
    items = []

    def add(identifier, check, evidence):
        items.append(dict(id=identifier, check=check, evidence=evidence))

    criteria = str(task.get('acceptance_criteria') or '')
    lines = [line for line in criteria.splitlines() if line.strip()]
    for i, line in enumerate(lines[:12], 1):
        add('A'+str(i), '核对验收要求第%d项：%s' % (i, line[:100].strip()),
            '对应交付位置、验证方法、实际结果与限制；完整要求以原文为准')
    if not lines or len(lines)>12:
        add('A0', '逐项核对任务要求与完成范围' if not lines else '逐项核对第 13 项及其余验收要求',
            '每项列出交付位置、实际结果和未覆盖项')
    kind = task.get('type')
    if kind == 'requirement':
        add('REQ', '核对业务场景、范围和依赖，逐项对应方案与验收要求', '场景、变更位置及验证记录，注明未实现部分')
    if kind in ('bug','ticket'):
        add('REPRO', '复现原问题，区分已证实原因与推测', '环境、操作、预期、原现象；无法复现时写明限制')
        add('REG', '在相同条件复测，并验证相邻场景', '复测结果和回归证据')
    if kind == 'ticket':
        add('REPLY', '核对客户可见答复与研发记录，去除内部路径和敏感信息', '影响、当前处理结果和下一步；不得自行发送')
    if kind != 'document':
        add('CODE', '涉及代码时检查差异、权限边界、异常分支和回归', '变更文件、测试命令、退出码和未运行的验证')
    content = ' '.join(str(task.get(k) or '') for k in
                       ('title','description','ai_instructions','deliverable','acceptance_criteria')).lower()
    if re.search(r'界面|页面|前端|按钮|布局|看板|弹窗|\b(?:ui|frontend|dashboard|layout)\b',content):
        add('UI', '在实际入口检查主流程、空态、出错恢复、窄屏与键盘操作，保留现有设计语言',
            '入口和视口尺寸、实际点击结果、可复核截图或记录；标明模拟环境')
    if kind == 'document' or re.search(r'说明书|文档|手册|报告|演示稿|\b(?:docx?|pptx?|xlsx?)\b',content):
        add('DOC', '按读者核对可编辑原件、引文、图注、分页和版式', '最终文档的页码、来源、渲染检查及未核实信息')
    if re.search(r'表格|工作簿|统计表|电子表|数据表|\b(?:excel|xlsx?|csv)\b',content):
        add('SHEET', '复核表头、口径、单位、公式及关键总计，保留原始数据', '工作表、单元格范围、抽查值和独立复算结果')
    if re.search(r'幻灯片|演示稿|汇报材料|\b(?:pptx?|powerpoint)\b',content):
        add('SLIDE', '逐页检查结论、图表来源、字体和遮挡', '页码、核对依据及最终渲染结果')
    if latest_rejection(task):
        add('REWORK', '逐项核对本轮退回原因，复验受影响的成果', '在交付说明中写明反馈、修改位置及本轮验证')
    add('TEXT', '审校交付正文和送验说明，复核数字、否定、引用及适用范围',
        '记录实际调整、保留理由和人工待核项；自动预警不能证明通过')
    return items


# The transport may only receive fixed labels and generated numeric locations.
# Incoming text, paths, workbook names and raw XML attributes are never interpolated.
def _review_labels(text):
    import re
    patterns = (
        (r'作为(?:一个|一款|一名)?\s*(?:AI|人工智能)(?:助手|语言模型|模型)|\bas an ai (?:language model|assistant)\b',
         '疑似助手自述，请核对正文是否需要保留'),
        (r'希望(?:以上|这些|这)?.{0,12}对(?:您|你)有所?帮助|\b(?:i )?hope this helps\b|如果你还需要[，,]我可以',
         '疑似聊天结尾，请核对收件人和使用场景'),
        (r'以下是(?:我为|根据)(?:你|您|你的要求|您的要求).{0,12}(?:生成|撰写|整理)|当然可以[！!]\s*以下是',
         '疑似生成过程说明，请直接写交付内容'),
        (r'\[(?:待填写|待补充|请填写.{0,20}|填写项目名称|insert .{1,32} here)\]|【(?:待填写|待补充|请在此.{0,20})】|'
         r'点击此处添加(?:标题|文本)|click to add (?:title|text)|^\s*(?:TODO|TBD|待填写|待补充)\s*$',
         '疑似未替换的占位文字，请核对是否为有意保留的模板'),
    )
    for pattern, label in patterns:
        if re.search(pattern,text,re.IGNORECASE):
            yield label


def _office_text(stream, suffix):
    """Read only bounded Office text nodes. Never extract or resolve a relationship."""
    import re
    import zipfile
    from xml.etree import ElementTree as xml
    remaining = 4 * 1024 * 1024

    def parse(archive, name):
        nonlocal remaining
        entry = archive.getinfo(name)
        if entry.file_size > remaining or entry.flag_bits & 1:
            raise ValueError('OFFICE_LIMIT')
        with archive.open(entry) as source:
            data = source.read(remaining + 1)
        remaining -= len(data)
        if remaining < 0 or b'\x00' in data or b'<!DOCTYPE' in data or b'<!ENTITY' in data:
            raise ValueError('OFFICE_XML')
        return xml.fromstring(data)

    def text(node):
        return ''.join(t.text or '' for t in node.iterfind('.//{*}t'))

    with zipfile.ZipFile(stream) as archive:
        if len(archive.infolist()) > 2048:
            raise ValueError('OFFICE_LIMIT')
        if suffix == '.docx':
            doc = parse(archive,'word/document.xml')
            for i, p in enumerate(doc.iterfind('.//{*}p'),1):
                yield f'段落{i}', text(p)
            return
        names = archive.namelist()
        if suffix == '.pptx':
            slides = [n for n in names if re.fullmatch(r'ppt/slides/slide[0-9]{1,6}\.xml',n)]
            for name in slides:
                slide = parse(archive,name)
                if slide.get('show') not in ('0','false'):
                    number = int(name[16:-4])
                    for p in slide.iterfind('.//{*}p'):
                        yield f'幻灯片部件{number}', text(p)
            return
        shared = []
        if 'xl/sharedStrings.xml' in names:
            shared = [text(si) for si in parse(archive,'xl/sharedStrings.xml').findall('{*}si')]
        sheets = [n for n in names if re.fullmatch(r'xl/worksheets/sheet[0-9]{1,6}\.xml',n)]
        for name in sheets:
            sheet = parse(archive,name)
            number = int(name[19:-4])
            for i, cell in enumerate(sheet.iterfind('.//{*}c'),1):
                if cell.find('{*}f') is not None:
                    continue
                value = cell.findtext('{*}v','')
                if cell.get('t') == 's':
                    index = int(value)
                    if not 0 <= index < len(shared):
                        raise ValueError('OFFICE_INDEX')
                    value = shared[index]
                elif cell.get('t') == 'inlineStr':
                    value = text(cell)
                elif cell.get('t') != 'str':
                    continue
                yield f'工作表部件{number}第{i}格', value


def _artifact_text(path, original_suffix=None):
    # The platform stores objects by opaque key. The suffix never participates in the path.
    suffix = (path.suffix if original_suffix is None else original_suffix).lower()
    if suffix not in ('.docx','.pptx','.xlsx','.txt','.md','.csv','.json'):
        raise ValueError('MANUAL_REVIEW')
    fd = windows_read_fd(path) if os.name=='nt' else os.open(path,os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 12*1024*1024:
            raise ValueError('MANUAL_REVIEW')
        if suffix in ('.docx','.pptx','.xlsx'):
            yield from _office_text(stream,suffix)
        else:
            if info.st_size > 1024*1024:
                raise ValueError('MANUAL_REVIEW')
            in_code = False
            for i,line in enumerate(stream.read(1024*1024).decode('utf-8-sig').splitlines(),1):
                if suffix=='.md' and line.lstrip().startswith(('```','~~~')):
                    in_code = not in_code
                    continue
                if not in_code:
                    yield f'第{i}行',line


def review_delivery(summary, rework_response, paths, *, original_suffixes=None):
    """Advisory only, with bounded effort and no excerpts, names, paths or credentials."""
    warnings = []
    # Repeated references to one long Excel shared string must not amplify work indefinitely.
    remaining_chars = 8 * 1024 * 1024

    def inspect(location, value):
        if not isinstance(value,str):
            return
        for label in _review_labels(value):
            warning = f'{location}：{label}'
            if warning not in warnings and len(warnings)<10:
                warnings.append(warning)
    inspect('交付说明',summary)
    inspect('退回处理',rework_response)
    for number,path in enumerate(paths[:20],1):
        if len(warnings)>=10:
            break
        if remaining_chars <= 0:
            warnings.append('剩余附件：已达本轮文字核对上限，请人工复核')
            break
        seen = False
        try:
            suffix = original_suffixes[number-1] if original_suffixes is not None else None
            for i,(position,value) in enumerate(_artifact_text(path,suffix),1):
                remaining_chars -= len(value)
                if i>12000 or remaining_chars < 0:
                    raise ValueError('MANUAL_REVIEW')
                if value.strip():
                    seen = True
                    inspect(f'附件{number}，{position}',value)
                    if len(warnings)>=10:
                        break
            if not seen:
                raise ValueError('MANUAL_REVIEW')
        except Exception:
            # Unsupported, corrupt, too large or encrypted. File validation remains separate.
            warnings.append(f'附件{number}：未能完整提取正文，请打开原件人工核对')
    return warnings[:10]
