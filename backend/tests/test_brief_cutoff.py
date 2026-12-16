"""手填凭证、跨日周月的期末报告与下载。均用合成任务。"""
from datetime import date
from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

from docx import Document
from openpyxl import load_workbook
import pytest
from sqlalchemy import select

from task_center import feature04 as f
from task_center.core.errors import AppError
from task_center.models import Delivery, Task, TaskEvent
from task_center.services import TaskService
from test_feature04 import ctx, ext_ctx  # noqa: F401

DAY = date(2021, 1, 31)
BEFORE = '2021-01-31T15:59:59Z'
AFTER = '2021-01-31T16:00:00Z'  # 北京时间周一、2 月 1 日零点


def test_manual_key_is_only_for_deduplication(ctx):
    db, admin, alice = ctx
    data = dict(kind='document', task_id='t', occurred_at='2026-12-13T16:00:00Z', evidence_ref='doc-42')
    def add(**overrides):
        return f.record(f.ActivityInput(**(data | overrides)), 'project', alice, db)['id']
    key = add()
    assert add(occurred_at='2026-12-14T00:00:00+08:00', message='DF-42') == key
    assert add(evidence_ref='doc-43') != key
    assert add(event_id='explicit') == add(event_id='explicit')
    for changes in [dict(kind='git'), dict(event_id='explicit', evidence_ref='doc-43')]:
        with pytest.raises(AppError):
            add(**changes)
    with pytest.raises(AppError):
        f.save(db, alice, 'project', f.ActivityInput(**data), {'t':db.get(Task,'t')}, hook=True)
    f.bind(f.Binding(name='org/repo'), 'project', admin, db)
    with pytest.raises(AppError):
        add(source='org/repo')
    report = f.report(db, alice, 'project', 'day', date(2026,12,14))
    assert sorted(fact['ref'] for fact in report['items'][0]['evidence']) == ['doc-42','doc-42','doc-43']
    assert 'manual:' not in str(report)
    f.correct(f.Correction(task_id=None, version=1, reason='任务归属有误'), 'project', key, alice, db)
    with pytest.raises(AppError):
        add()


def event(db, action, at, **details):
    db.add(TaskEvent(task_id='t', actor_id='alice', action=action, created_at=at, details=details))


def earlier(db):
    task = db.get(Task, 't')
    task.created_at = '2021-01-27T00:00:00Z'
    task.due_date = '2021-02-03'
    return task


def summaries(db, actor, english):
    for fmt in ['txt','docx','xlsx','pptx']:
        blob = f.download('project','week',DAY,fmt,False,None,english,actor,db).body
        if fmt == 'txt':
            yield blob.decode()
        elif fmt == 'docx':
            yield '\n'.join(p.text for p in Document(BytesIO(blob)).paragraphs)
        elif fmt == 'xlsx':
            yield '\n'.join(str(cell.value or '') for row in load_workbook(BytesIO(blob)).worksheets[1] for cell in row)
        else:
            with ZipFile(BytesIO(blob)) as deck:
                yield ''.join(''.join(ElementTree.fromstring(deck.read(path)).itertext()) for path in deck.namelist()
                              if path.startswith('ppt/slides/slide') and path.endswith('.xml'))


def test_submitted_sunday_accepted_monday(ctx):
    db, admin, alice = ctx
    task = earlier(db)
    task.due_date = str(DAY)
    task.status, task.progress, task.accepted_at = 'accepted', 100, AFTER
    event(db, 'submit', BEFORE, office_after={'status':'pending_review'})
    event(db, 'accept', AFTER)
    db.add(Delivery(task_id='t', version=1, summary='v1', created_at=BEFORE, created_by='alice'))
    db.commit()
    for cadence in ('day','week','month'):
        for actor, team in [(admin,True),(alice,False)]:
            old = f.preview('project',cadence,DAY,team,actor,db)
            assert old['standup']['submitted'] == ['DF-42'] and not old['standup']['accepted']
            row, = old['items']
            assert row['risk'] is None
            assert row['status'] == 'pending_review' and row['next_step'] == 'review' and not row['accepted_at']
            new = f.preview('project',cadence,date(2021,2,1),team,actor,db)
            assert new['standup']['accepted'] == ['DF-42'] and not new['standup']['submitted']
    for english in (True, False):
        for text in summaries(db,alice,english):
            assert ('Submitted for review' if english else '已送验，等待验收') in text
            assert '2021-02-01' not in text and ('Accepted' if english else '验收通过') not in text
    assert task.status == 'accepted' and task.accepted_at == AFTER


@pytest.mark.parametrize('legacy', (True,False))
def test_progress_does_not_move_across_weeks(ctx,legacy):
    db, admin, alice = ctx
    task = earlier(db)
    task.progress = 35
    if legacy:
        event(db,'progress',BEFORE,office_after={'status':'in_progress','blocked':False})
    else:
        TaskService(db,alice)._event(task,'progress')
        db.flush()
        saved = db.scalar(select(TaskEvent).filter_by(task_id='t',action='progress'))
        assert saved.details['office_after']['progress'] == 35
        saved.created_at = BEFORE
    task.progress, task.blocked_reason, task.due_date = 87, 'later-secret', '2021-02-19'
    event(db,'progress',AFTER,office_after={'status':'in_progress','progress':87,'blocked':True})
    event(db,'reschedule','2021-02-02T00:00:00Z',old_plan={'due_date':'2021-02-03'})
    db.commit()
    row, = f.preview('project','week',DAY,False,alice,db)['items']
    assert row['progress'] == (None if legacy else 35)
    assert row['due_date']=='2021-02-03' and not row['blocked_reason'] and not row['risk']
    for text in summaries(db,alice,False):
        assert '87%' not in text and 'later-secret' not in text and '2021-02-19' not in text
        assert ('进度比例未记录' if legacy else '35%') in text


def test_later_assignment_and_publication_do_not_create_work(ctx):
    db, admin, alice = ctx
    task = earlier(db)
    task.assignee_id = 'admin'
    event(db,'reassign',AFTER,old_assignee_id='alice')
    db.commit()
    assert not f.report(db,admin,'project','day',DAY)['items']
    assert f.report(db,admin,'project','day',DAY,True)['items']
    event(db,'publish',AFTER)
    db.commit()
    assert not f.report(db,admin,'project','day',DAY,True)['items']
