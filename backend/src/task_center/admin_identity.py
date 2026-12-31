"""显式合并并移除初始化维护账号，保留真实组织管理员与历史记录。"""
from sqlalchemy import select,text,inspect
from task_center.core.errors import AppError
from task_center.models import User,AuditEvent,now


def _quoted(name):
    return '"'+name.replace('"','""')+'"'


def merge_maintenance_admin(db,actor,old_user_id):
    """调用前备份，事务失败全回滚。绝不转移会话/验证令牌或修改目标密码。"""
    if actor.agent_id or actor.role!='admin':raise AppError('FORBIDDEN','仅真实组织管理员可合并初始化账户',403)
    target=db.get(User,actor.id)
    if not target or not target.active or target.role!='admin' or target.username!='罗章成' or target.name!='罗章成':raise AppError('FORBIDDEN','此维护操作仅用于已确认的真实组织管理员',403)
    if old_user_id==target.id:raise AppError('VALIDATION_ERROR','不能删除当前真实管理员')
    old=db.get(User,old_user_id)
    if old is None:return {'already_merged':True,'deleted_user_id':old_user_id,'administrator_id':target.id}
    if old.username!='admin' or old.role!='admin':raise AppError('VALIDATION_ERROR','仅可合并初始化维护账户，不能删除其他业务成员')
    db.commit()
    if db.bind.dialect.name=='sqlite':db.connection().exec_driver_sql('BEGIN IMMEDIATE')
    inspector=inspect(db.bind);tables=inspector.get_table_names();columns={name:{c['name'] for c in inspector.get_columns(name)} for name in tables}
    ids={'old':old.id,'new':target.id}
    # 本工具随后会用原始 SQL 重定向历史外键。不得隐式继承个人空间或原试点资格。
    if ('opc_pilots' in tables and db.scalar(text(
            'SELECT 1 FROM opc_pilots WHERE user_id=:old OR changed_by=:old LIMIT 1'),ids)
            or 'opc_spaces' in tables and db.scalar(text('SELECT 1 FROM opc_spaces WHERE owner_id=:old'),ids)
            or 'teams' in tables and db.scalar(text(
                "SELECT 1 FROM teams WHERE manager_id=:old AND substr(id,1,6)='opc:t:' LIMIT 1"),ids)):
        db.rollback()
        raise AppError('OPC_IDENTITY_CONFLICT','维护账号涉及个人空间或试点记录，不能合并',409)
    # Old identity's authentication material must disappear, never become a new
    # working session or credential for the real administrator.
    if 'agent_credentials' in tables:
        cred_ids=[r[0] for r in db.execute(text('SELECT id FROM agent_credentials WHERE user_id=:old'),ids)]
        for ident in cred_ids:
            for table in ('task_leases','agent_uploads','idempotency_records'):
                if table in tables and 'credential_id' in columns[table]:db.execute(text(f'DELETE FROM {_quoted(table)} WHERE credential_id=:credential'),{'credential':ident})
        db.execute(text('DELETE FROM agent_credentials WHERE user_id=:old'),ids)
        if 'created_by' in columns['agent_credentials']:db.execute(text('UPDATE agent_credentials SET active=0 WHERE created_by=:old'),ids)
    for table in ('web_sessions','email_verifications','user_workspaces'):
        if table in tables:db.execute(text(f'DELETE FROM {_quoted(table)} WHERE user_id=:old'),ids)
    # Avoid duplicate unique membership/ownership pairs, while retaining the
    # stronger role already held by either identity.
    for table,key in (('team_members','team_id'),('project_members','project_id'),('task_owners','task_id'),('task_collaborators','task_id')):
        if table not in tables:continue
        old_rows=list(db.execute(text(f'SELECT * FROM {_quoted(table)} WHERE user_id=:old'),ids).mappings())
        for row in old_rows:
            existing=db.execute(text(f'SELECT * FROM {_quoted(table)} WHERE user_id=:new AND {_quoted(key)}=:scope'),{**ids,'scope':row[key]}).mappings().first()
            if existing:
                if 'role' in columns[table] and row.get('role')=='manager':db.execute(text(f'UPDATE {_quoted(table)} SET role=\'manager\' WHERE id=:id'),{'id':existing['id']})
                db.execute(text(f'DELETE FROM {_quoted(table)} WHERE id=:id'),{'id':row['id']})
    user_columns={'user_id','created_by','updated_by','owner_id','actor_id','manager_id','assignee_id','acceptor_id','reviewer_id','recipient_user_id','subject_user_id'}
    changed={}
    for table in tables:
        if table in ('users','alembic_version'):continue
        for column in sorted(columns[table]&user_columns):
            result=db.execute(text(f'UPDATE {_quoted(table)} SET {_quoted(column)}=:new WHERE {_quoted(column)}=:old'),ids)
            if result.rowcount:changed[table+'.'+column]=result.rowcount
    # JSON participant/assignment indexes reference users without SQL FKs.
    for table,column in (('date_efforts','participants'),('deployments','deployer_ids'),('deployments','implementation_owner_ids'),('report_subscriptions','subject_user_ids')):
        if table not in tables or column not in columns[table]:continue
        import json
        pk='task_id' if table=='date_efforts' else 'id'
        for ident,raw in db.execute(text(f'SELECT {_quoted(pk)},{_quoted(column)} FROM {_quoted(table)}')).all():
            values=json.loads(raw) if isinstance(raw,str) else (raw or [])
            if old.id in values:
                replacement=list(dict.fromkeys(target.id if value==old.id else value for value in values))
                db.execute(text(f'UPDATE {_quoted(table)} SET {_quoted(column)}=:value WHERE {_quoted(pk)}=:id'),{'value':json.dumps(replacement),'id':ident})
    db.delete(old)
    db.add(AuditEvent(actor_id=target.id,action='user.maintenance-admin.merge',details={'removed_user_id':old_user_id,'target_user_id':target.id,'reference_counts':changed,'password_preserved':True,'old_auth_deleted':True,'old_private_directories_not_inherited':True}))
    try:db.commit()
    except Exception:db.rollback();raise
    db.expire_all()
    return {'already_merged':False,'deleted_user_id':old_user_id,'administrator_id':target.id,'reference_counts':changed}
