"""按本人登记的本机目录查找 Codex 工作区，不依赖项目名称或 DevFlow 项目清单。"""
import json
from pathlib import Path
import subprocess
import sys


def desktop_projects(stream):
    """读取当前调度会话 list_projects 的本机项目，不持久化客户端目录清单。"""
    data = stream.read(2*1024*1024+1)
    if len(data)>2*1024*1024:
        raise ValueError('PROJECT_LIST_TOO_LARGE')
    value = json.loads(data)
    rows = value.get('projects') if isinstance(value,dict) else value
    if not isinstance(rows,list):
        raise ValueError('PROJECT_LIST_INVALID')
    primary, other = {}, {}
    for row in rows:
        if (not isinstance(row,dict) or row.get('hostId')!='local' or row.get('projectKind')!='local'
                or not isinstance(row.get('projectId'),str) or not row['projectId'].strip()):
            continue
        roots = row.get('rootPaths')
        for index,raw in enumerate([row.get('path'), *(roots if isinstance(roots,list) else [])]):
            if not isinstance(raw,str) or not Path(raw).is_absolute():
                continue
            try:
                path = Path(raw).resolve(strict=True)
            except (ValueError,OSError,RuntimeError):
                continue
            (primary if index==0 else other).setdefault(path,set()).add(row['projectId'])
    # 同目录存在独立项目时，优先于仅将它列为附加目录的多根项目。
    return {**other, **primary}


def open_workspace(directory):
    """打开工作区后仍由客户端回读项目 ID，命令成功不等同于已加入项目列表。"""
    if sys.platform!='darwin':
        return 'open_in_client'
    # 按应用标识打开本机文件夹，不依赖应用名称、CLI 或安装器。
    try:
        result = subprocess.run(['/usr/bin/open','-g','-b','com.openai.codex',str(directory)], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=20)
    except (OSError,subprocess.TimeoutExpired):
        return 'check_client'
    return 'opening' if result.returncode==0 else 'open_in_client'
