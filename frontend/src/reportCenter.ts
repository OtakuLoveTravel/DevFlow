import { t,locale } from './i18n'
import {today,weekStartDate,type Row} from './domain'

export const cadenceNames={get weekly(){return t('周报')},get monthly(){return t('月报')},get daily(){return t('日报')}}
export type Cadence=keyof typeof cadenceNames
export type ReportScope='personal'|'team'
export type SectionKey='completed'|'unfinished'|'next_plan'
export interface ProjectSection{
 project_id:string
 project_name:string
 points:string[]
 task_ids:string[]
}

export function validDate(value:unknown):value is string{
 if(typeof value!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(value))return false
 const d=new Date(value+'T12:00:00Z')
 return Number.isFinite(d.getTime())&&d.toISOString().slice(0,10)===value
}
export function periodStart(cadence:Cadence,value=today()){
 if(cadence==='weekly')return weekStartDate(value)
 if(cadence==='monthly')return value.slice(0,7)+'-01'
 return value
}
export function offsetPeriod(cadence:Cadence,value:string,by:number){
 const d=new Date(periodStart(cadence,value)+'T12:00:00Z')
 if(cadence==='monthly')d.setUTCMonth(d.getUTCMonth()+by)
 else d.setUTCDate(d.getUTCDate()+(cadence==='weekly'?7:1)*by)
 return d.toISOString().slice(0,10)
}
function chineseDate(value:string,year=true){
 return (year?value.slice(0,4)+'年':'')+Number(value.slice(5,7))+'月'+Number(value.slice(8,10))+'日'
}
export function periodLabel(start:string,endExclusive?:string){
 if(locale.value==='en-US'){
  const format=(value:string)=>new Intl.DateTimeFormat('en-US',{timeZone:'UTC',year:'numeric',month:'short',day:'numeric'}).format(new Date(value+'T12:00:00Z'))
  return endExclusive?format(start)+' – '+format(offsetPeriod('daily',endExclusive,-1)):format(start)
 }
 if(!endExclusive)return chineseDate(start)
 const end=offsetPeriod('daily',endExclusive,-1)
 return chineseDate(start)+'至'+chineseDate(end,start.slice(0,4)!==end.slice(0,4))
}

function ownsTeam(user:Row,team:Row){
 return user.id===team.manager_id||team.members?.some((m:Row)=>m.user_id===user.id&&['manager','supervisor'].includes(m.role))
}
export function mayViewTeam(user:Row,team:Row){
 return !user.agent_id&&(user.role==='admin'||user.role==='viewer'||(user.role==='manager'&&ownsTeam(user,team)))
}
// 团队列表还会包含仅因项目关联而可见的其他团队。按人员与项目交集提供选项，最终授权由报告接口复核。
export function reportSubjects(user:Row,team:Row,users:Row[],projects:Row[]){
 const members=new Set((team.members||[]).map((member:Row)=>member.user_id))
 if(team.manager_id)members.add(team.manager_id)
 if(!team.members&&!team.manager_id)members.add(user.id)
 const visibleProjects=projects.filter(project=>project.team_ids?.includes(team.id)&&(
  user.managed_project_ids?.includes(project.id)||project.members?.some((member:Row)=>
   member.user_id===user.id&&(member.role==='manager'||ownsTeam(user,team)))
 ))
 const people=users.some(u=>u.id===user.id)?users:[user,...users]
 return people.filter(candidate=>members.has(candidate.id)&&(
  user.role==='admin'||user.role==='viewer'||candidate.id===user.id||
  visibleProjects.some(project=>project.members?.some((m:Row)=>m.user_id===candidate.id))
 ))
}
