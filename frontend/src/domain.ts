export type Row = Record<string, any>
export const statuses: Record<string,string> = {draft:'草稿',todo:'待开始',in_progress:'进行中',pending_review:'待验收',accepted:'已验收',cancelled:'已取消'}
export const types: Record<string,string> = {requirement:'需求',bug:'缺陷',development:'开发任务',document:'文件任务'}
export const priorities:Record<string,string> = {urgent:'紧急',high:'高',normal:'中',low:'低'}
export const statusLabel=(status:string)=>statuses[status]||status||'—'
export const isManager=(user:Row)=>['admin','manager','project_manager','team_manager','supervisor'].includes(user?.role)
export function allowedActions(task:Row,user:Row):string[]{
 if(Array.isArray(task.allowed_actions))return task.allowed_actions
 const result:string[]=[],manager=isManager(user), mine=task.assignee_id===user.id
 if(task.status==='draft'&&manager)result.push('publish')
 if(task.status==='todo'&&(mine||manager))result.push('start')
 if(task.status==='in_progress'&&(mine||manager))result.push('progress','submit')
 if(task.status==='pending_review'&&(manager||task.acceptor_id===user.id))result.push('accept','reject')
 if(manager&&['draft','todo','in_progress','pending_review'].includes(task.status))result.push('reassign','reschedule','cancel')
 if(manager&&task.status==='accepted')result.push('release')
 return result
}
export function isOverdue(task:Row,today=new Date().toLocaleDateString('en-CA',{timeZone:'Asia/Shanghai'})){return !!task.due_date&&!['accepted','cancelled','draft'].includes(task.status)&&task.due_date<today}
export const parseSkills=(value:string)=>[...new Set(value.split(/[,，\n]/).map(t=>t.trim()).filter(Boolean))]
export const fmtDate=(value?:string)=>value?new Date(value.length===10?`${value}T00:00:00+08:00`:value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',...(value.length>10?{hour:'2-digit',minute:'2-digit'}:{})}):'—'
export const hours=(minutes:number=0)=>`${(minutes/60).toFixed(minutes%60?1:0)} h`
export const today=()=>new Date().toLocaleDateString('en-CA',{timeZone:'Asia/Shanghai'})
export function nameOf(rows:Row[],id?:string){return rows.find(r=>r.id===id)?.name||'未分配'}
export const typeFields:Record<string,{key:string;label:string}[]>={requirement:[{key:'problem',label:'需要解决的问题'},{key:'affected_users',label:'受影响的人'},{key:'scope',label:'功能范围'},{key:'examples',label:'验收例子'}],bug:[{key:'steps',label:'复现步骤'},{key:'expected',label:'预期结果'},{key:'actual',label:'实际结果'},{key:'impact',label:'影响范围'},{key:'verification',label:'验证方式'}],development:[{key:'scope',label:'工作范围'},{key:'dependencies',label:'依赖任务/条件'},{key:'output',label:'预期产出'}],document:[{key:'template_version',label:'模板版本'},{key:'format',label:'交付格式'}]}
