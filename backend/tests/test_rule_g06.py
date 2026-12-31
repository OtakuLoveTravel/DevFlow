"""G06 清单下载以当前筛选重验，失配整批拒绝，两种格式保留勾选顺序。"""
from io import BytesIO

from docx import Document
from openpyxl import load_workbook
import pytest

from task_center.models import Customer, ProjectCustomer, Task
from test_api import api_ctx
from test_resume_schedule import day
from test_rule_f08 import reopen, submit
from test_rule_r01 import finished, linked
from test_rule_r03 import change_project
from test_ticket_workflow import action, draft


def download(c, rows, fmt='xlsx', **params):
    return c.get('/api/v1/exports',params=dict(task_ids=','.join(t['id'] for t in rows),format=fmt,**params))


def numbers(response,fmt):
    assert response.status_code==200, response.text[:200]
    if fmt=='docx':
        return [p.text.split()[0] for p in Document(BytesIO(response.content)).paragraphs if p.text.startswith('TC-')]
    book = load_workbook(BytesIO(response.content),read_only=True)
    try:
        return [row[0] for row in list(book['任务明细'].values)[1:]]
    finally:
        book.close()


@pytest.mark.parametrize('fmt',['xlsx','docx'])
@pytest.mark.parametrize('case',['review','personal_review','in_progress','date','status','claimable'])
def test_changed_after_selection(api_ctx,case,fmt):
    c,login,factory,_=api_ctx
    parent,_=finished(c,login,'development')
    task=linked(c,parent,False,title='核对用户列',due_date=day(1),assignee_id=None if case=='claimable' else 'alice')
    filters={}
    if 'review' in case:
        task=submit(c,task)
        filters=dict(quick_filter='review',mine=case=='personal_review')
    elif case in ('in_progress','status'):
        task=action(c,task,'start')
        filters={'quick_filter' if case=='in_progress' else 'status':'in_progress'}
    elif case=='date':
        filters=dict(date_field='due_date',date_start=day(1),date_end=day(1))
    else:
        filters=dict(claimable=True,quick_filter='claimable')
    assert numbers(download(c,[task],fmt,**filters),fmt)==[task['number']]
    if 'review' in case:
        reopen(c,parent)
        with factory() as db:
            assert db.get(Task,task['id']).version == task['version']
    elif case=='date':
        action(c,task,'reschedule',due_date=day(9),reason='改期')
    elif case=='claimable':
        login('bob')
        action(c,task,'claim')
        login('admin')
    else:
        action(c,task,'submit',summary='状态变化')
    failed=download(c,[task],fmt,**filters)
    assert failed.status_code==404 and failed.json()['code']=='NOT_FOUND'


@pytest.mark.parametrize('fmt',['xlsx','docx'])
def test_project_customer_keyword_and_order_recheck_all_rows(api_ctx,fmt):
    c,login,factory,_=api_ctx
    parent,_=finished(c,login,'development')
    with factory() as db:
        db.add(Customer(id='customer', name='演练客户'))
        db.flush()
        db.add(ProjectCustomer(project_id='project',customer_id='customer'))
        db.commit()
    def item(i,p=None):
        row=draft(c,title=f'复核列 {i}',customer_id='customer',acceptor_id='admin',
                  dependency_ids=[p['id']] if p else []).json()
        return submit(c,action(c,row,'publish'))
    a,b,d=item(1),item(2,parent),item(3)
    params=dict(quick_filter='review',project_id='project',customer_id='customer',q='复核列')
    assert numbers(download(c,[d,b,a],fmt,**params),fmt)==[t['number'] for t in (d,b,a)]
    reopen(c,parent)
    assert download(c,[d,b,a],fmt,**params).status_code==404
    assert numbers(download(c,[d,a],fmt,**params),fmt)==[d['number'],a['number']]


def test_date_filters_respect_shanghai_midnight_completion_precedence_and_empty(api_ctx):
    c,login,factory,_=api_ctx
    task,_=finished(c,login,'development')
    with factory() as db:
        t=db.get(Task,task['id'])
        t.created_at='2026-12-20T16:00:00+00:00'
        t.updated_at='2026-12-20T15:59:59+00:00'
        t.accepted_at='2026-12-20T16:00:00+00:00'
        t.completed_at='2026-12-20'
        t.due_date=None
        db.commit()
    for field,expected in [('created_at',200),('completed_at',200),('updated_at',404),('due_date',404)]:
        r=download(c,[task],date_field=field,date_start='2026-12-21',date_end='2026-12-21')
        assert r.status_code==expected
    assert download(c,[task],date_field='latest_delivery_at',date_end='2000-01-01').status_code==404


@pytest.mark.parametrize('params',[dict(quick_filter='unknown'),dict(date_field='fields',date_start=day()),
                                    dict(date_start='2026-02-30',date_field='due_date'),
                                    dict(date_start=day(3),date_end=day(2),date_field='due_date'),
                                    dict(date_end=day())])
def test_invalid_selection_filters_are_not_ignored(api_ctx,params):
    c,login,_,_=api_ctx
    login('admin')
    assert download(c,[draft(c).json()],**params).status_code==400
    assert c.get('/api/v1/exports',params=params).status_code==400


def test_personal_group_hold_and_paused_review(api_ctx):
    c,login,_,_=api_ctx
    login('admin')
    task=submit(c,action(c,draft(c,acceptor_id='admin').json(),'publish'))
    plan=c.get('/api/v1/today/plan').json()
    response=c.post('/api/v1/today/preferences',json=dict(request_id='g06-hold',version=plan['version'],
        day=plan['day'],task_id=task['id'],waiting='等待补表'))
    assert response.is_success
    assert download(c,[task],mine=True,quick_filter='review').status_code==404
    assert download(c,[task],mine=True,quick_filter='waiting').status_code==200
    assert download(c,[task],quick_filter='review').status_code==200
    change_project(c,'paused')
    assert download(c,[task],quick_filter='review').status_code==404
    assert download(c,[task],mine=True,quick_filter='waiting').status_code==200
