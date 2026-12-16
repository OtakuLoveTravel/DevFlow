from datetime import UTC, datetime, timedelta
import pytest
from sqlalchemy import select
from task_center.content06 import Revision
from task_center.core.errors import AppError
from task_center.feature06 import invoke
from task_center.knowledge import Feedback, cited_task_ids
from task_center.models import Task, Customer
from test_mcp import mcp_db


@pytest.fixture
def cases(mcp_db):
    admin, alice = mcp_db['admin'], mcp_db['alice']
    with mcp_db['factory']() as db:
        db.add(Customer(id='another',name='客户'))
        db.flush()
        for name in ('source','target','hidden','customer','draft','cancelled','other'):
            db.add(Task(id=name,number='TC-'+name,title='标题-'+name,
                        project_id='p2' if name=='other' else 'p1',owner_team_id='team1',
                        status={'source':'accepted','draft':'draft','cancelled':'cancelled'}.get(name,'in_progress'),
                        created_by='admin',assignee_id='admin' if name=='hidden' else 'alice',
                        customer_id='another' if name=='customer' else None))
        db.flush()
        def call(name,**kwargs):
            return invoke(db,alice,name,dict(project_id='p1',**kwargs))
        draft = call('save_knowledge_draft',request_id='save',source_id='source',source_version=1,
                     symptom='现象',cause='原因',solution='方案',verification='验证',caution='注意',applies='v1')
        case = invoke(db,admin,'review_knowledge',dict(project_id='p1',request_id='review',
                        entry_id=draft['id'],decision='publish'))
        db.commit()
        yield db, alice, call, case['id']


def test_only_named_tasks_count_and_both_ends_require_access(cases):
    db, actor, call, entry = cases
    end = datetime.now(UTC)+timedelta(days=1)
    def cited(start=None,stop=end):
        return cited_task_ids(db,actor,'p1',{'target','source'},start,stop)
    old = dict(action='cite',entry_id=entry,request_id='old',note='TC-target')
    assert 'task_id' not in Feedback(project_id='p1',**old).model_dump()
    call('knowledge_feedback',**old)
    assert not cited()
    args = dict(action='cite',entry_id=entry,request_id='new',note='first',task_id='target')
    first = call('knowledge_feedback',**args)
    assert call('knowledge_feedback',**args) == first
    at = datetime.fromisoformat(db.get(Revision,first['id']).created_at)
    assert not cited(stop=at)
    assert cited(start=at)=={'target'}
    assert not cited(start=at+timedelta(seconds=1))
    call('knowledge_feedback',**dict(args,request_id='again',note='second'))
    assert cited()=={'target'}
    feedback = call('knowledge_inbox')['items'][0]['feedback']
    assert len(feedback)==3 and sum(f.get('task_number')=='TC-target' for f in feedback)==2
    assert 'feedback' not in call('export_knowledge')['items'][0]
    task = db.get(Task,'target')
    task.assignee_id='admin'
    db.commit()
    assert not cited()
    with pytest.raises(AppError):
        call('knowledge_feedback',**args)
    assert call('knowledge_inbox')['items'][0]['feedback']==[{'action':'cite','note':'TC-target'}]
    task.assignee_id='alice'
    db.get(Task,'source').version=2
    db.commit()
    assert not cited()
    with pytest.raises(AppError):
        call('knowledge_feedback',**old)
    assert not call('knowledge_inbox')['items']


def test_invalid_target_or_action_does_not_create_feedback(cases):
    db, actor, call, entry = cases
    for key in ('source','other','customer','hidden','draft','cancelled','missing','target'):
        with pytest.raises(AppError):
            call('knowledge_feedback',action='helpful' if key=='target' else 'cite',
                 request_id=key,entry_id=entry,task_id=key)
    assert not db.scalar(select(Revision).filter_by(kind='feedback'))
    Revision.__table__.drop(db.connection())
    assert not cited_task_ids(db,actor,'p1',{'target'},None,datetime.now(UTC))
