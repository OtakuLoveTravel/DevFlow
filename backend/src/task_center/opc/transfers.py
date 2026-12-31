"""经本人两次选择，复制白名单内的内容到普通团队草稿。"""
import re
from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.models import Project, ProjectMember, ProjectTeam, Team, TeamMember, now, uid
from task_center.opc.execution import require
from task_center.opc.goals import Goals, digest, missing
from task_center.opc.models import Transfer
from task_center.opc.service import _version
from task_center.services import TaskService


COPY_FIELDS=("title","acceptance_criteria","due_date")
_SENSITIVE=re.compile(r"opc:[pct]:|/(?:api/v1/)?(?:opc|files)(?:/|\b)|[0-9a-f]{32}|"
                      r"\b(?:bearer|lease_id|api_key|access_token|refresh_token)\b", re.I)


def view(row):
    return dict(id=row.id,version=row.version,status=row.status,scope=row.packet["scope"],
                copy=row.packet["copy"],target=row.packet["target"],fingerprint=row.fingerprint,
                draft_number=row.draft_number,created_at=row.created_at,decided_at=row.decided_at)


def transfer_view(svc,space,goal,result):
    result["transfers"]=[view(row) for row in svc.db.scalars(select(Transfer).filter_by(
        goal_id=goal.id,operator_id=svc.actor.id).order_by(Transfer.created_at.desc()))]
    if space.status=="active":
        result["allowed_actions"].append("transfer")


class Transfers(Goals):
    def _targets(self):
        # 只列接收项目和团队名。沿用团队侧的可见性和建单权限。
        service=TaskService(self.db,self.actor)
        visible=service._visible_projects_query().with_only_columns(Project.id)
        q=select(Project.id,Project.name,Team.id,Team.name).select_from(ProjectTeam).join(
            Project,Project.id==ProjectTeam.project_id).join(Team,Team.id==ProjectTeam.team_id).where(
            Project.id.in_(visible),Project.status=="active").order_by(Project.name,Team.name,Project.id,Team.id)
        return [dict(project_id=pid,project_name=pname,team_id=tid,team_name=tname)
                for pid,pname,tid,tname in self.db.execute(q) if service.can_create_tasks(pid)]

    def _goal(self,goal_id):
        space=self.home()
        goal=self.find(space,goal_id)
        self.task(space,goal)
        return space,goal

    def targets(self,goal_id):
        self._goal(goal_id)
        return dict(items=self._targets(),fields=COPY_FIELDS)

    def packet(self,goal,pid,tid,fields):
        target=next((t for t in self._targets() if t["project_id"]==pid and t["team_id"]==tid),None)
        if not target:
            raise AppError("TRANSFER_FORBIDDEN","无该项目建单权限或主责团队不可用",403)
        require(fields and len(set(fields))==len(fields) and set(fields)<=set(COPY_FIELDS),
                "TRANSFER_FIELDS","请选择允许分享的字段",422)
        values=dict(title=goal.title,acceptance_criteria="\n".join(goal.criteria),due_date=goal.due_at[:10])
        copy={k:values[k] for k in fields}
        require(not any(_SENSITIVE.search(v) for v in copy.values()),"TRANSFER_FIELDS","请取消含内部引用的字段",422)
        members=self.db.execute(select(ProjectMember.user_id,ProjectMember.role).where(
            ProjectMember.project_id==pid).order_by(ProjectMember.user_id)).all()
        team=self.db.execute(select(TeamMember.user_id,TeamMember.role).where(
            TeamMember.team_id==tid).order_by(TeamMember.user_id)).all()
        scope=dict(project_members=len(members),team_members=len(team),visibility="team_draft_rules")
        return dict(target=target,copy=copy,scope=scope,
                    audience=digest([[list(r) for r in members],[list(r) for r in team]]))

    def preview_transfer(self,goal_id,data):
        with self._transaction():
            space,goal=self._goal(goal_id)
            receipt=self._receipt("transfer_preview",data.request_id,goal.id,digest(data.model_dump()))
            _version(goal.version,data.expected_version)
            packet=self.packet(goal,data.project_id,data.team_id,data.fields)
            fingerprint=digest([goal.id,goal.version,packet])
            if receipt.result_id:
                row=self.db.scalar(select(Transfer).filter_by(id=receipt.result_id,goal_id=goal.id,operator_id=self.actor.id))
                require(row and row.fingerprint==fingerprint,"TRANSFER_CHANGED","接收范围已变化，请重新预览")
            else:
                row=Transfer(id=uid(),goal_id=goal.id,operator_id=self.actor.id,created_at=now(),version=1,
                             goal_version=goal.version,packet=packet,fingerprint=fingerprint,status="preview")
                self.db.add(row)
                self._save(receipt,space.id,row.id)
            return view(row)

    def decide(self,goal_id,transfer_id,action,data):
        with self._transaction():
            space,goal=self._goal(goal_id)
            request=self._receipt("transfer_decide",data.request_id,goal.id,transfer_id,action,digest(data.model_dump()))
            row=self.db.scalar(select(Transfer).filter_by(id=transfer_id,goal_id=goal.id,operator_id=self.actor.id))
            if not row:
                missing()
            require(row.fingerprint==data.fingerprint,"TRANSFER_CHANGED","请确认已预览的内容")
            confirm=action=="confirm"
            require(data.confirmed==confirm,"OWNER_CONFIRMATION","请本人明确确认移交内容")
            target_state="confirmed" if confirm else "cancelled"
            if row.status==target_state:
                _version(row.version-1,data.expected_version)
                self._save(request,space.id,row.id)
                return view(row)
            _version(row.version,data.expected_version)
            require(row.status=="preview","TRANSFER_CLOSED","此次移交已结束")
            if confirm:
                _version(goal.version,row.goal_version)
                target=row.packet["target"]
                packet=self.packet(goal,target["project_id"],target["team_id"],list(row.packet["copy"]))
                require(digest([goal.id,goal.version,packet])==row.fingerprint,
                        "TRANSFER_CHANGED","内容或接收范围已变化，请重新预览")
                draft={"title":"待补充的文档任务",**packet["copy"],"type":"document",
                       "project_id":target["project_id"],"owner_team_id":target["team_id"]}
                # 普通团队会话与个人侧回执同一写事务。完全不使用个人主单的会话或对象。
                previous=self.db.info.get("defer_commit")
                self.db.info["defer_commit"]=True
                try:
                    result=TaskService(self.db,self.actor).create_task(draft)
                finally:
                    if previous is None:
                        self.db.info.pop("defer_commit",None)
                    else:
                        self.db.info["defer_commit"]=previous
                row.draft_number=result["number"]
            row.status,row.version,row.decided_at=target_state,row.version+1,now()
            self._save(request,space.id,row.id)
            return view(row)
