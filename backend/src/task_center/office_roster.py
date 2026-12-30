"""网页办公室的账号信息，仅补充当前成员有权查看的通讯录和团队。"""
from sqlalchemy import select

from task_center.api import allowed_teams, allowed_users
from task_center.core.security import reads_organization
from task_center.models import ProjectMember, TeamMember, User


# 只读取明确声明的职务。账号权限、任务名和职责正文不能推导职务。
def office_position(responsibilities):
    titles = {
        '老板': 'owner', '董事长': 'owner', 'owner': 'owner',
        '总经理': 'general', 'general manager': 'general',
        '经理': 'manager', '部门经理': 'manager', 'manager': 'manager',
        '主管': 'lead', 'supervisor': 'lead', '前台': 'reception', 'receptionist': 'reception',
    }
    lines = (responsibilities or '').strip().splitlines()
    for line in lines:
        key, sep, value = line.replace('：', ':').partition(':')
        if sep and key.strip().lower() in ('职务', '职位', 'job title'):
            return titles.get(value.strip().lower())
    return titles.get(lines[0].strip().lower()) if len(lines) == 1 else None


def attach_roster(db, actor, snapshot: dict, project_id: str | None, *, existing_only: bool = False) -> None:
    """任务直达和项目插件只筛选原有工位，不补充其他成员或账号资料。"""
    # 协作流包含历史交接双方，不能直接用作实时花名册。
    by_id = {desk['id']: desk for desk in snapshot['desks']}
    accounts = select(User.id, User.name, User.role, User.responsibilities, User.gender).where(User.active.is_(True))
    if not reads_organization(actor):
        visible = [user.id for user in allowed_users(db, actor)]
        accounts = accounts.where(User.id.in_(visible))
    if project_id:
        accounts = accounts.where(User.id.in_(select(ProjectMember.user_id).where(
            ProjectMember.project_id == project_id)))
    if existing_only:
        accounts = accounts.where(User.id.in_(by_id))
    desks = []
    profiles = {}
    for uid, name, role, responsibilities, gender in db.execute(accounts.order_by(User.name, User.id)):
        desk = by_id.pop(uid, None)
        if desk is None:
            desk = dict(id=uid, name=name, complete=False, current=None, parallel=[], queue=[], waiting=[])
        desks.append(desk)
        if existing_only:
            continue
        profiles[uid] = desk['profile'] = dict(role=role, active=True, teams=[])
        if gender:
            profiles[uid]['gender'] = gender
        position = office_position(responsibilities)
        if position:
            profiles[uid]['position'] = position
    snapshot['desks'] = desks
    # 只保留可见任务中的原有署名，不带出账号资料或没有参与任务的停用成员。
    participants = {uid for h in snapshot['handoffs'] for uid in (h['from_id'], h['to_id'])}
    snapshot['history_people'] = [
        dict(id=uid, name=d['name']) for uid, d in by_id.items()
        if uid in participants or d['current'] or d['queue'] or d['waiting']
    ]
    if existing_only:
        return
    teams = {team.id: team for team in allowed_teams(db, actor)}
    memberships = {key: {} for key in teams}
    for team_id, uid, role in db.execute(select(
            TeamMember.team_id, TeamMember.user_id, TeamMember.role
    ).where(TeamMember.team_id.in_(teams), TeamMember.user_id.in_(profiles))):
        memberships[team_id][uid] = role
    for team in sorted(teams.values(), key=lambda item: (item.name, item.id)):
        roles = memberships[team.id]
        if team.manager_id in profiles:
            roles[team.manager_id] = 'manager'
        for uid, role in roles.items():
            profiles[uid]['teams'].append(dict(id=team.id, name=team.name, role=role))
