"""F10 任务继续须等待项目恢复，项目恢复本身不排期。"""
import pytest
from sqlalchemy import select, func
from task_center.models import Project, PlanVersion, TaskEvent
from task_center.services import TaskService
from task_center.core.errors import AppError
from task_center.integrations.records import Notification
from test_api import api_ctx
from test_core import ctx
from test_resume_schedule import paused, day
from test_rule_r03 import change_project
from test_ticket_workflow import TASKS, action, draft
from test_workbook_import import database, importer, workbook


@pytest.mark.parametrize('origin', ['todo','in_progress','pending_review'])
def test_resume_project_guard(ctx, origin):
    db = ctx[0]
    lead, _, row = paused(ctx, origin)
    ident = row['id']
    project = db.get(Project,row['project_id'])
    project.status = 'paused'
    db.commit()
    def totals():
        return [db.scalar(select(func.count()).select_from(m)) for m in (PlanVersion, TaskEvent, Notification)]
    before = totals()
    params = dict(expected_version=row['version'], start_date=day(1), due_date=day(2))
    with pytest.raises(AppError) as err:
        lead.action(ident,'resume',params)
    assert err.value.code == 'PROJECT_PAUSED'
    item = lead.get_task(ident)
    assert 'resume' not in item['allowed_actions'] and 'reassign' in item['allowed_actions']
    assert item['version']==row['version'] and item['due_date']==row['due_date']
    project.status = 'active'
    db.commit()
    assert totals()==before and lead.get_task(ident)['status']=='paused'
    assert lead.action(ident,'resume',params)['status']==origin
    after = totals()
    assert after[0]==before[0]+1 and after[2]<=before[2]+1
    with pytest.raises(AppError):
        lead.action(ident,'resume',params)
    assert totals()==after


def test_old_dialog_between_project_changes(api_ctx):
    c,login,_,_=api_ctx
    login('admin')
    row=action(c,action(c,draft(c).json(),'publish'),'pause',reason='等进场')
    change_project(c,'paused')
    url=TASKS+'/'+row['id']
    result=c.post(url+'/resume',json={'expected_version':row['version']})
    assert result.status_code==409 and result.json()['code']=='PROJECT_PAUSED'
    assert 'resume' not in c.get(url).json()['allowed_actions']
    change_project(c,'active')
    assert c.get(url).json()['status']=='paused'


def test_import_requires_explicit_dates(tmp_path):
    db,actor=database(tmp_path)
    project=Project(id='p',name='产品A',status='paused')
    db.add(project)
    db.commit()
    mod=importer()
    data=mod.parse_workbook(workbook(tmp_path))
    ident=mod.apply_workbook(db,actor,data,tmp_path/'volume')['created_task_ids'][1]
    svc=TaskService(db,actor)
    row=svc.get_task(ident)
    params={'expected_version':row['version']}
    for status, code in [('paused','PROJECT_PAUSED'),('active','VALIDATION_ERROR')]:
        project.status=status
        db.commit()
        with pytest.raises(AppError) as err:
            svc.action(ident,'resume',params)
        assert err.value.code==code
    result=svc.action(ident,'resume',dict(params,start_date=day(),due_date=day(2)))
    assert result['status']=='todo' and result['fields']['source']==row['fields']['source']
    db.close()
