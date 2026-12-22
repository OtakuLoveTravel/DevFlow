"""快照读取只校验现时权限，不重复构建动态任务详情或重算工时。"""
from copy import deepcopy
import pytest
from test_extended import ext_ctx,ext_draft
from task_center.core.security import principal_for_user
from task_center.core.errors import AppError
from task_center.models import ProjectMember,Task
from task_center.services import TaskService
from task_center.integrations.records import ReportSnapshot
from task_center.extended import weekly_snapshot


def captured(ext_ctx):
    db,admin,*_=ext_ctx
    task=ext_draft(db,admin);db.get(Task,task['id']).status='todo';db.commit()
    report=weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',[],True)
    return db,admin,report


def test_cached_weekly_checks_access_without_dynamic_task_details(ext_ctx,monkeypatch):
    db,admin,first=captured(ext_ctx);snapshot=db.get(ReportSnapshot,first['snapshot_id']);stored=deepcopy(snapshot.data)
    def forbidden(*args,**kwargs):raise AssertionError('cached report must not rebuild dynamic task details')
    monkeypatch.setattr(TaskService,'task_dict',forbidden)
    again=weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07')
    assert again['snapshot_id']==first['snapshot_id'] and again['weekly_totals']==first['weekly_totals']
    assert snapshot.data==stored


def test_cached_weekly_still_rejects_current_project_access_revoked(ext_ctx,monkeypatch):
    db,admin,first=captured(ext_ctx);admin.role='manager';db.execute(ProjectMember.__table__.delete().where(ProjectMember.project_id=='project',ProjectMember.user_id==admin.id));db.commit()
    monkeypatch.setattr(TaskService,'task_dict',lambda *args:pytest.fail('permission check must not load dynamic details'))
    with pytest.raises(AppError) as denied:weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07')
    assert denied.value.code in ('NOT_FOUND','FORBIDDEN','SNAPSHOT_SCOPE_CHANGED')


def test_cached_weekly_still_rejects_missing_captured_task(ext_ctx,monkeypatch):
    db,admin,first=captured(ext_ctx)
    def missing(self,ident,write=False):raise AppError('NOT_FOUND','任务不存在或无权访问',404)
    monkeypatch.setattr(TaskService,'_load',missing)
    with pytest.raises(AppError) as denied:weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07')
    assert denied.value.code=='NOT_FOUND'


def test_latest_snapshot_sorts_only_ids_and_loads_one_document(ext_ctx):
    from task_center.integrations.records import latest_snapshot
    from sqlalchemy import event
    db,admin,report=captured(ext_ctx)
    statements=[]
    def capture(conn,cursor,statement,params,context,many):statements.append(statement)
    event.listen(db.get_bind(),'before_cursor_execute',capture)
    try: result=latest_snapshot(db,'team:2026-12-07')
    finally:event.remove(db.get_bind(),'before_cursor_execute',capture)
    assert result.id==report['snapshot_id']
    sorts=[sql.lower() for sql in statements if 'order by' in sql.lower()]
    assert sorts and all('report_snapshots.data' not in sql and 'limit' in sql for sql in sorts)
