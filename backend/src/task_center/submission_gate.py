"""服务器显式指定的普通依赖可在前置送验后放行。只读，绝不代办验收。"""
import json
import logging
import os
from functools import lru_cache
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import aliased

from task_center.delivery_origin import archived_sql
from task_center.models import Delivery, Task, TaskDependency, TaskReview


@lru_cache(maxsize=1)
def _scope(path):
    if not path:
        return None, {}
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        project, edges = data['project_id'], data['edges']
        if not (isinstance(project, str) and project and isinstance(edges, dict) and edges
                and all(child and isinstance(parents, list) and parents
                        and all(isinstance(p, str) and p and p != child for p in parents)
                        for child, parents in edges.items())):
            raise ValueError
        return project, edges
    except (OSError, ValueError, TypeError, KeyError):
        logging.getLogger(__name__).error('送验放行清单不可用，继续要求验收通过')
        return None, {}


def submitted_edges(db, ids):
    project, edges = _scope(os.getenv('TASK_CENTER_SUBMISSION_GATE_FILE'))
    if not edges or not (children := edges.keys() & set(ids)):
        return set()
    child, parent, newer = aliased(Task), aliased(Task), aliased(Delivery)
    # 最新交付须仍待验收。归档材料、历史交付及已退回的交付均不能放行。
    query = (select(TaskDependency.task_id, TaskDependency.depends_on_id)
             .join(child, child.id == TaskDependency.task_id)
             .join(parent, parent.id == TaskDependency.depends_on_id)
             .join(Delivery, Delivery.task_id == parent.id)
             .where(child.id.in_(children), child.project_id == project, parent.project_id == project,
                    parent.status == 'pending_review', Delivery.summary.is_not(None), ~archived_sql(),
                    ~select(newer.id).where(newer.task_id == Delivery.task_id,
                                            newer.version > Delivery.version).exists(),
                    ~select(TaskReview.id).where(TaskReview.delivery_id == Delivery.id).exists()))
    if hasattr(TaskDependency, 'source_round'):
        query = query.where(TaskDependency.source_round.is_(None))
    return {(c, p) for c, p in db.execute(query) if p in edges[c]}
