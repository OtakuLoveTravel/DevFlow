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


def attach_roster(db, actor, desks, project_id):
    teams = {team.id: team for team in allowed_teams(db, actor)}
    accounts = select(User.id, User.name, User.role, User.active, User.responsibilities, User.gender)
    if not reads_organization(actor):
        visible = [user.id for user in allowed_users(db, actor)]
        accounts = accounts.where(User.id.in_(visible))
    if project_id:
        accounts = accounts.where(User.id.in_(select(ProjectMember.user_id).where(
            ProjectMember.project_id == project_id)))
    by_id = {desk['id']: desk for desk in desks}
    profiles = {}
    for uid, name, role, active, responsibilities, gender in db.execute(accounts):
        desk = by_id.get(uid)
        if desk is None:
            if not active:
                continue
            desk = dict(id=uid, name=name, complete=False, current=None, parallel=[], queue=[], waiting=[])
            desks.append(desk)
        # 停用登录不会撤销任务，保留原工位供核查和回放。
        profiles[uid] = desk['profile'] = dict(role=role, active=active, teams=[])
        if gender:
            profiles[uid]['gender'] = gender
        position = office_position(responsibilities)
        if position:
            profiles[uid]['position'] = position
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
    desks.sort(key=lambda item: (item['name'], item['id']))
