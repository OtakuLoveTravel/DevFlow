import pytest
from test_api import api_ctx
from task_center.models import User,WebSession
from task_center.core.security import Principal,verify_password
from task_center.core.errors import AppError

def test_explicit_initialization_is_once_preserves_mail_and_revokes_sessions(api_ctx):
    from task_center.identity import reset_initial_logins,initial_password
    c,login,factory,_=api_ctx
    with factory() as db:
        u=db.get(User,'alice');u.name='成员甲';u.email='member@example.com';u.email_verified=True;db.commit()
        db.add(WebSession(user_id=u.id,token_hash='session-old',csrf='x',expires_at='2099-01-01'));db.commit()
        result=reset_initial_logins(db,Principal('admin','admin','管理'),['alice'],'test-once')
        assert result['reset']==1 and initial_password()=='123456'
        db.refresh(u);assert u.username=='成员甲' and verify_password('123456',u.password_hash) and u.must_change_password
        assert u.email=='member@example.com' and u.email_verified
        assert db.query(WebSession).filter_by(token_hash='session-old').first() is None
        from task_center.core.security import hash_password
        u.password_hash=hash_password('Changed123!');u.must_change_password=False;db.commit()
        assert reset_initial_logins(db,Principal('admin','admin','管理'),['alice'],'test-once')['reset']==0
        db.refresh(u);assert verify_password('Changed123!',u.password_hash)

def test_initialization_rejects_member_and_duplicate_chinese_names(api_ctx):
    from task_center.identity import reset_initial_logins
    _,_,factory,_=api_ctx
    with factory() as db:
        with pytest.raises(AppError) as e:reset_initial_logins(db,Principal('alice','member','甲'),['alice'],'bad')
        assert e.value.code=='FORBIDDEN'
        db.get(User,'alice').name=db.get(User,'bob').name='重名';db.commit()
        with pytest.raises(AppError) as e:reset_initial_logins(db,Principal('admin','admin','管理'),['alice','bob'],'duplicate')
        assert e.value.code=='IDENTITY_CONFLICT'
