from task_center.core.security import principal_for_user
from task_center.models import Task, TaskDependency
from task_center.team_flow import build_team_flow
from test_extended import ext_ctx
from test_team_flow import task


def test_next_steps_respect_join_scope_and_current_owner(ext_ctx):
    db,admin,*_=ext_ctx
    db.add_all([task('source','accepted'),task('join',assignee='bob'),task('ready'),
                task('unassigned',assignee=None),task('closed','accepted'),task('stopped','cancelled'),
                task('review','pending_review',acceptor_id='admin'),task('paused','paused'),
                task('private_input',type='bug'),task('private_next',type='bug')])
    db.flush()
    for key in ('join','ready','unassigned','closed','stopped','review','paused','private_next'):
        db.add(TaskDependency(task_id=key,depends_on_id='source'))
    db.add(TaskDependency(task_id='join',depends_on_id='private_input'))
    db.commit()

    def read():
        data=build_team_flow(db,principal_for_user(admin),'project',task_types=['development'])
        assert 'private_' not in str(data)
        assert {e['to_id'] for e in data['edges']}=={'join','ready','unassigned','closed','stopped','review','paused'}
        node=next(n for n in data['nodes'] if n['id']=='source')
        assert set(node['next_actions'])=={'join','ready','unassigned','review','paused'}
        return {r['task_id']:(r['state'],r['owner_id']) for r in node['next_steps']}

    assert read()==dict(join=('waiting','bob'),ready=('ready','alice'),unassigned=('unassigned',None),
                        review=('review','admin'),paused=('paused','alice'))
    db.get(Task,'private_input').status='accepted'
    db.commit()
    assert read()['join']==('ready','bob')
