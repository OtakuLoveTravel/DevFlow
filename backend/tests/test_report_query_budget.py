"""校验报告查询按批次读取，避免以机器耗时作为测试断言。"""
from contextlib import contextmanager
from copy import deepcopy
import json

import pytest
from sqlalchemy import delete, event

from test_api import api_ctx
from test_extended import ext_ctx
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.integrations.personal_reporting import personal_snapshot
from task_center.integrations.records import ReportSnapshot
from task_center.integrations.reporting import summary
from task_center.integrations.stage_reporting import stage_report
from task_center.models import (Delivery, File, PlanVersion, Task, TaskCollaborator, TaskEvent,
                                TaskOwner, WorkLog)
from task_center.services import TaskService

PERIOD = dict(team_id='team', start='2025-01-06', end='2025-01-13')


def populate(db, count, offset=0):
    for index in range(offset, offset+count):
        tid = f't{index}'
        db.add(Task(id=tid, title=f'任务 {index}', number=f'D-{index}', status='accepted',
                    project_id='project', owner_team_id='team', assignee_id='alice', acceptor_id='admin',
                    created_by='admin', start_date='2025-01-06', due_date='2025-01-07',
                    completed_at='2025-01-07', description='完整说明', fields={'extra':'额外字段'}))
        db.add_all([
            TaskEvent(task_id=tid, actor_id='alice', action='progress', details={'note':'进度说明'}),
            Delivery(task_id=tid, created_by='alice', version=1, summary='交付摘要'),
            PlanVersion(task_id=tid, version=1, reason='变更计划'),
            WorkLog(task_id=tid, user_id='alice',minutes=30,work_date='2025-01-07',note='本人记录'),
            WorkLog(task_id=tid, user_id='bob',minutes=15,work_date='2025-01-07',note='他人记录'),
            File(task_id=tid, kind='source', filename='样本.txt', shared=True, created_by='alice',
                 size=1, storage_key='stored-'+tid, sha256='a'*64),
        ])
    db.commit()


@contextmanager
def statements(db):
    queries = []
    engine = db.get_bind()
    def count(_conn,_cursor,sql,*args):
        queries.append(sql)
    event.listen(engine,'before_cursor_execute',count)
    try:
        yield queries
    finally:
        event.remove(engine,'before_cursor_execute',count)


@pytest.mark.parametrize('mode', ['full','compact','selected','team','personal','monthly'])
def test_query_count_does_not_grow_per_task(ext_ctx, mode):
    db,admin,alice,*_ = ext_ctx
    actor = principal_for_user(alice if mode=='personal' else admin)
    counts = []
    for size in (1,50):
        populate(db,1 if size==1 else size-1,0 if size==1 else 1)
        db.expire_all()
        with statements(db) as calls:
            if mode in ('full','compact','selected'):
                filters = dict(PERIOD)
                if mode=='selected':
                    filters['task_ids'] = [f't{i}' for i in reversed(range(size))]
                result = summary(db,actor,filters,compact=mode=='compact')
                assert result['totals']['total']==size
                assert 'actual_minutes' not in result['totals']
                if mode!='compact':
                    assert all(t['events'] and t['attachments'] and t['plans'] and t['deliveries'] for t in result['tasks'])
                if mode=='selected':
                    assert [t['id'] for t in result['tasks']]==filters['task_ids']
            else:
                result = stage_report(db,actor,'team','personal' if mode=='personal' else 'team',
                                      'monthly' if mode=='monthly' else 'weekly',date=PERIOD['start'])
                assert result['stage']['totals']['completed']==size
        counts.append(len(calls))
    assert counts[1] <= counts[0]+3 and counts[1] < 60, counts


def test_analysis_response_retains_metrics_and_drilldown_but_no_task_materials(api_ctx):
    client,login,factory,_ = api_ctx
    with factory() as db:
        populate(db,8)
    for user in ('alice','admin'):
        login(user)
        full=client.get('/api/v1/reports/summary',params=PERIOD).json()
        result=client.get('/api/v1/reports/summary',params=dict(PERIOD,compact='true')).json()
        assert 'worklogs' not in result and 'planned_entries' not in result
        for key in ('totals','by_member','by_customer','by_project'):
            assert result[key]==full[key]
        assert result['closure']['task_ids']==full['closure']['task_ids']
        for brief, task in zip(result['tasks'],full['tasks'],strict=True):
            assert not {'attachments','deliveries','events','fields','plans','description','worklogs'} & brief.keys()
            assert brief=={k:task[k] for k in brief}
        assert len(json.dumps(result)) < len(json.dumps(full)) / 2
        if user=='alice':
            assert '他人记录' not in str(result)


def test_member_effort_does_not_inherit_all_minutes_from_owner_or_old_version(ext_ctx):
    db,admin,alice,*_ = ext_ctx
    populate(db,1)
    db.get(Task,'t0').assignee_id='bob'
    db.add_all([TaskCollaborator(task_id='t0', user_id='alice'),TaskOwner(task_id='t0',user_id='alice')])
    db.commit()
    actor=principal_for_user(alice)
    first=personal_snapshot(db,actor,'team','alice',PERIOD['start'],generate=True)
    snapshot=db.get(ReportSnapshot,first['snapshot_id'])
    assert 'actual_minutes' not in snapshot.data['tasks'][0]
    old=deepcopy(snapshot.data)
    old['tasks'][0].update(actual_minutes=45,manual_minutes=45,raw_minutes=45)
    snapshot.data=old
    db.execute(delete(TaskOwner).filter_by(task_id='t0',user_id='alice'))
    db.commit()
    report=personal_snapshot(db,actor,'team','alice',PERIOD['start'],snapshot_id=snapshot.id)
    for row in (report['tasks'][0],report['task_details'][0],report['member_analysis'][0]['task_details'][0]):
        assert not any(key.endswith('_minutes') for key in row)
    assert '他人记录' not in str(report) and snapshot.data==old


def test_listing_scope_clears_cached_permissions_after_failure(ext_ctx):
    db,admin,alice,*_ = ext_ctx
    populate(db,1)
    svc=TaskService(db,principal_for_user(alice))
    with pytest.raises(AppError):
        with svc.task_list_scope(selected_ids=['t0','missing']):
            pytest.fail('缺少的任务必须整批拒绝')
    assert svc._view_cache is None
    with svc.task_list_scope() as rows:
        assert rows and 'outside' not in svc._view_cache['listed']
        assert 'worklogs' not in svc._view_cache and 'efforts' not in svc._view_cache
    assert svc._view_cache is None
