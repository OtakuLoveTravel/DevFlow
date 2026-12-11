export type Row = Record<string, any>
export const statuses: Record<string,string> = {paused:'已暂停',draft:'草稿',todo:'待开始',in_progress:'进行中',pending_review:'待验收',accepted:'已验收',cancelled:'已取消'}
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
 if(manager&&['todo','in_progress','pending_review'].includes(task.status))result.push('pause')
 if(manager&&task.status==='paused')result.push('resume')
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

export function endExclusive(value:string){const date=new Date(value+'T00:00:00Z');date.setUTCDate(date.getUTCDate()+1);return date.toISOString().slice(0,10)}
export function weeklyReportData(report:Row|null|undefined):Row{
 if(!report||typeof report!=='object')return {}
 for(const key of ['data','snapshot','content']){
  const value=report[key]
  if(value&&typeof value==='object'&&!Array.isArray(value))return value
 }
 return report
}
export function taskFieldDefinitions(type:string,fields:Row={}):{key:string;label:string}[]{
 const aliases:Record<string,string[]>={problem:['问题'],dependencies:['依赖'],steps:['复现步骤'],expected:['预期结果'],actual:['实际结果']}
 const result=(typeFields[type]||[]).map(field=>{
  const candidates=[field.key,field.label,...(aliases[field.key]||[])]
  const key=candidates.find(key=>Object.hasOwn(fields,key))||field.key
  return {key,label:field.label}
 })
 for(const key of Object.keys(fields))if(!result.some(field=>field.key===key))result.push({key,label:key})
 return result
}
export function editableTaskPatch(original:Row,edited:Row):Row{
 const allowed=['customer_id','title','type','priority','assignee_id','acceptor_id','description','deliverable','acceptance_criteria','estimated_minutes','start_date','due_date','test_date','review_date','release_date','require_file','fields','collaborator_ids','dependency_ids','source_file_ids','template_file_ids','milestone_id','recommendation_id']
 return Object.fromEntries(allowed.filter(key=>Object.hasOwn(edited,key)&&JSON.stringify(original[key]??null)!==JSON.stringify(edited[key]??null)).map(key=>[key,edited[key]]))
}
export function applyRecommendationBatch(form:Row,response:Row[]|Row):Row[]{
 const candidates:Row[]=Array.isArray(response)?response:response.candidates||[]
 const recommendationId=(!Array.isArray(response)&&response.recommendation_id)||candidates.find(candidate=>candidate.recommendation_id)?.recommendation_id
 if(recommendationId)form.recommendation_id=recommendationId
 else delete form.recommendation_id
 return candidates
}
