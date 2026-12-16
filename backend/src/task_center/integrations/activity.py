"""单仓库提交归集。调用方提供可信的仓库与项目绑定、当前授权候选和已保存的事件键。"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


class TaskCandidate(Protocol):
    id: str
    project_id: str
    number: str


@dataclass(frozen=True)
class GitCommit:
    sha: str
    message: str
    occurred_at: datetime


@dataclass(frozen=True)
class CommitActivity:
    source: str
    event_id: str
    project_id: str
    occurred_at: datetime
    task_id: str | None

    @property
    def key(self) -> tuple[str, str]:
        return self.source, self.event_id

    @property
    def evidence_ref(self) -> str:
        """在 source 所指仓库内用完整提交哈希定位证据。"""
        return self.event_id

    @property
    def needs_confirmation(self) -> bool:
        return self.task_id is None


_NUMBER = re.compile(
    r"(?<![\w-])(?:TC-[A-F0-9]{10}|TC-DEMO-[0-9]+|IMP-[A-F0-9]{12}-[0-9]+|DF-[0-9]+)(?![\w-])",
    re.ASCII | re.IGNORECASE,
)


def parse_task_numbers(message: str) -> tuple[str, ...]:
    """按首次出现顺序返回大写任务号，允许紧邻中文。"""
    return tuple(dict.fromkeys(token.upper() for token in _NUMBER.findall(message)))


def collect_git_commits(
    commits: Iterable[GitCommit],
    *,
    source: str,
    project_id: str,
    authorized_tasks: Iterable[TaskCandidate],
    seen: Iterable[tuple[str, str]] = (),
) -> list[CommitActivity]:
    """仅生成新增活动。source 是单仓库实例标识，seen 应来自该实例的可信记录。

    先检查全部引用是否唯一，再匹配本项目授权候选，避免忽略不可见的第二个号。
    不返回原文、候选列表或未命中原因，不写入任务或执行验收。
    """
    if not source.strip() or not project_id.strip():
        raise ValueError("缺少仓库或项目标识")

    candidates: dict[str, set[str]] = {}
    for task in authorized_tasks:
        if task.project_id == project_id:
            candidates.setdefault(task.number.upper(), set()).add(task.id)

    saved = set(seen)
    unique: dict[str, GitCommit] = {}
    for commit in commits:
        if not re.fullmatch(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", commit.sha):
            raise ValueError("需要完整提交哈希")
        if commit.occurred_at.utcoffset() is None:
            raise ValueError("提交时间必须包含时区")
        sha = commit.sha.lower()
        if (source, sha) in saved:
            continue
        previous = unique.setdefault(sha, commit)
        if previous.message != commit.message or previous.occurred_at != commit.occurred_at:
            raise ValueError("同一提交的内容或时间不一致")

    events = []
    for sha, commit in unique.items():
        numbers = parse_task_numbers(commit.message)
        task_id = None
        if len(numbers) == 1:
            ids = candidates.get(numbers[0])
            if ids and len(ids) == 1:
                task_id, = ids
        events.append(CommitActivity(source, sha, project_id, commit.occurred_at, task_id))
    return sorted(events, key=lambda event: (event.occurred_at, event.event_id))
