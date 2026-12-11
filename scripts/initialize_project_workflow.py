#!/usr/bin/env python3
"""按来源补齐多负责人并回溯生成周报；显式执行，不随启动重置密码或发送邮件。"""
import argparse,json,sys
from pathlib import Path
from datetime import date,timedelta
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'/'src'))
from dotenv import load_dotenv
load_dotenv(ROOT/'.env')


def initialize(source,generate_reports=False):
    from sqlalchemy import select
    from task_center.core.database import SessionLocal
    from task_center.models import User,Task,ProjectMember,TaskOwner,Team,TeamMember,ImportRow,ImportBatch,AuditEvent
    from task_center.integrations.records import Setting
    from task_center.core.security import principal_for_user
    from task_center.services import TaskService
    from task_center.api import patch_project
    from task_center.identity import reset_initial_logins
    from task_center.import_workbook import parse_workbook
    parsed=parse_workbook(source);marker='workflow-source:'+parsed['source_sha256']
    with SessionLocal() as db:
        maint=db.scalar(select(User).where(User.username=='admin',User.role=='admin'))
        actor=principal_for_user(maint)
        users={u.name:u for u in db.scalars(select(User).where(User.name.in_(parsed['summary']['people'])))}
        changes=0
        if not db.get(Setting,marker):
            managers={}
            for record in parsed['records']:
                n=record['normalized']
                if not n:continue
                imported=db.scalar(select(ImportRow).join(ImportBatch,ImportBatch.id==ImportRow.batch_id).where(ImportBatch.source_sha256==parsed['source_sha256'],ImportRow.row_number==record['row_number'],ImportRow.task_id.is_not(None)))
                if not imported:raise ValueError('来源任务丢失')
                task=db.get(Task,imported.task_id)
                owners=[users[name].id for name in n['creators']] or [task.created_by]
                current=list(db.scalars(select(TaskOwner.user_id).where(TaskOwner.task_id==task.id)))
                if set(current)!=set(owners):
                    TaskService(db,actor).action(task.id,'set_owners',{'expected_version':task.version,'owner_ids':owners});changes+=1
                managers.setdefault(task.project_id,set()).update(owners)
            for pid,owners in managers.items():
                existing=set(db.scalars(select(ProjectMember.user_id).where(ProjectMember.project_id==pid,ProjectMember.role=='manager')))
                patch_project(pid,{'manager_ids':sorted(existing|owners)},actor=actor,db=db)
            db.add(Setting(key=marker,value={'source_sha256':parsed['source_sha256'],'task_owner_changes':changes,'source_task_count':parsed['summary']['valid_rows']}));db.commit()
        reset=reset_initial_logins(db,actor,[u.id for u in users.values()],'workflow-2026-12-11')
        result={'source_tasks':parsed['summary']['valid_rows'],'source_members':len(users),'owner_changes':changes,'new_password_resets':reset['reset'],'reports':0}
        if generate_reports:
            from task_center.extended import weekly_snapshot
            from task_center.integrations.personal_reporting import personal_snapshot
            luo=users.get('罗章成');report_actor=principal_for_user(luo)
            team=db.scalar(select(Team).where(Team.name=='成都研发部'))
            weeks=[date(2026,10,12)+timedelta(weeks=i) for i in range(9)]
            for week in weeks:
                weekly_snapshot(db,report_actor,team.id,week.isoformat(),[],True)
                for user in users.values():personal_snapshot(db,report_actor,team.id,user.id,week.isoformat(),True)
            result['reports']=len(weeks)*(len(users)+1)
            db.add(AuditEvent(actor_id=luo.id,action='reports.historical.generate',details={'start':'2026-10-12','last_week':'2026-12-07','personal_reports':9*len(users),'team_reports':9,'sent':False,'basis':'按现有源台账回溯生成，不代表历史时点留存快照'}));db.commit()
        return result

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--source',required=True,type=Path);parser.add_argument('--generate-reports',action='store_true');args=parser.parse_args()
    try:print(json.dumps(initialize(args.source,args.generate_reports),ensure_ascii=False))
    except Exception as error:
        print('初始化失败：'+type(error).__name__,file=sys.stderr);sys.exit(1)
