import pytest
from sqlalchemy import select
from test_api import api_ctx
from task_center.models import User,Team,TeamMember,ProjectMember,Task,TaskOwner,WebSession
from task_center.core.security import principal_for_user,hash_password,verify_password
from task_center.entrypoints.mcp.models import AgentCredential
from task_center.integrations.records import MailAccount
from task_center.core.errors import AppError

def test_merge_maintenance_admin_preserves_target_password_and_revokes_old_auth(api_ctx):
    from task_center.admin_identity import merge_maintenance_admin
    _,_,factory,_=api_ctx
    with factory() as db:
        old=db.get(User,'admin');old.username='admin';target=db.get(User,'alice');target.username=target.name='罗章成';target.role='admin';target.password_hash=hash_password('AlreadyChanged123!');target.must_change_password=False
        db.add_all([WebSession(user_id='admin',token_hash='old-session',csrf='old',expires_at='2099-01-01'),WebSession(user_id='alice',token_hash='keep-session',csrf='keep',expires_at='2099-01-01'),AgentCredential(id='old-cred',user_id='admin',created_by='admin',token_hash='old-credential',name='old',expires_at='2099-01-01')])
        db.add(MailAccount(id='mail',owner_id='admin',email='sender@example.com',name='发送配置',smtp_host='smtp.qq.com',status='active',team_ids=['team'],secret_env='SMTP_PASSWORD'))
        task=Task(id='history',number='TEST-HISTORY',title='历史任务',project_id='project',owner_team_id='team',created_by='admin',assignee_id='admin');db.add(task);db.flush();db.add_all([TaskOwner(task_id=task.id,user_id='admin'),TaskOwner(task_id=task.id,user_id='alice')]);db.commit()
        result=merge_maintenance_admin(db,principal_for_user(target),'admin')
        assert result['deleted_user_id']=='admin' and db.get(User,'admin') is None
        db.refresh(target);assert verify_password('AlreadyChanged123!',target.password_hash) and not target.must_change_password
        assert db.scalar(select(WebSession).where(WebSession.token_hash=='old-session')) is None
        assert db.scalar(select(WebSession).where(WebSession.token_hash=='keep-session')).user_id=='alice'
        assert db.get(AgentCredential,'old-cred') is None
        assert db.get(MailAccount,'mail').owner_id=='alice' and db.get(MailAccount,'mail').secret_env=='SMTP_PASSWORD'
        assert db.get(Team,'team').manager_id=='alice'
        assert db.get(Task,'history').created_by==db.get(Task,'history').assignee_id=='alice'
        assert list(db.scalars(select(TaskOwner.user_id).where(TaskOwner.task_id=='history')))==['alice']
        assert len(list(db.scalars(select(TeamMember).where(TeamMember.team_id=='team',TeamMember.user_id=='alice'))))==1
        assert merge_maintenance_admin(db,principal_for_user(target),'admin')['already_merged']

def test_admin_merge_rejects_wrong_identity_and_nonadmin(api_ctx):
    from task_center.admin_identity import merge_maintenance_admin
    _,_,factory,_=api_ctx
    with factory() as db:
        with pytest.raises(AppError) as e:merge_maintenance_admin(db,principal_for_user(db.get(User,'alice')),'admin')
        assert e.value.code=='FORBIDDEN'
        with pytest.raises(AppError) as e:merge_maintenance_admin(db,principal_for_user(db.get(User,'admin')),'admin')
        assert e.value.code in ('VALIDATION_ERROR','FORBIDDEN')
