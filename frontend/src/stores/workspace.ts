import {locale,setLocale,type Locale} from '../i18n'
import {memberLabel} from '../leave'
import {draftKey} from '../personal'
import { defineStore } from 'pinia'
import { api, setCsrfToken } from '../api/client'
import type { Row } from '../domain'
import {beginPage,broadcastChange,type WorkspaceMode} from '../workspaceBoundary'

export type OpcHome={
 enabled:true;owner_id:string;device_busy:boolean;customers:{id:string;name:string}[]
 space:null|{id:string;owner_id:string;name:string;timezone:string;status:'active'|'archived';version:number}
}

type Choice = {id:string; project_id:string; customer_id:string|null}
type DeliveryText = {summary:string; test_evidence:string; links_text:string}

// 仅在本次登录的页面内保留本人输入。任务内容、文件选择和他人资料不进入暂存区。
function typedText(data:Row):DeliveryText{
  return {summary:data.summary||'',test_evidence:data.test_evidence||'',links_text:data.links_text||''}
}

// The latest choice comes first, then frequency, then recency. Keep unused options stable.
function rankedOptions(rows:Row[], choices:Choice[], field:'project_id'|'customer_id'){
  const counts=new Map<string,number>()
  for(const item of choices){
    const id=item[field]
    if(id)counts.set(id,(counts.get(id)||0)+1)
  }
  if(!counts.size)return rows
  const [latest,...others]=counts.keys()
  others.sort((a,b)=>counts.get(b)!-counts.get(a)!)
  const rank=new Map([latest,...others].map((id,index)=>[id,index]))
  return [...rows].sort((a,b)=>(rank.get(a.id)??rank.size)-(rank.get(b.id)??rank.size))
}

export const useWorkspace=defineStore('workspace',{
 state:()=>({
   mode:'team' as WorkspaceMode,opcHome:null as OpcHome|null,opcError:'',
   user:null as Row|null,teams:[] as Row[],projects:[] as Row[],users:[] as Row[],
   templates:[] as Row[],milestones:[] as Row[],customers:[] as Row[],projectCustomers:[] as Row[],
   leavePeriods:[] as Row[],
   recentTaskChoices:[] as Choice[],
   deliveryEdits:new Map<string,{version:number,text:DeliveryText & {record_for?:Row}}>(),
   recoveredText:[] as DeliveryText[],
   projectId:'',customerId:'',teamId:'',ready:false,requestId:0,languageRevision:0,languageSaving:false
 }),
 getters:{
  projectOptions:state=>rankedOptions(state.projects,state.recentTaskChoices,'project_id'),
  customerOptions:state=>rankedOptions(state.customers,state.recentTaskChoices,'customer_id'),
  leaveByUser(state){
    const grouped=new Map<string,Row[]>()
    for(const period of state.leavePeriods){
      const items=grouped.get(period.user_id)||[]
      items.push(period)
      grouped.set(period.user_id,items)
    }
    return grouped
  },
  taskDefaults(state){
    const project=state.projects.find(p=>p.id===state.projectId)
    const customer=state.customers.find(c=>c.id===state.customerId)
    const match=state.recentTaskChoices.find(item=>
      (!project||item.project_id===project.id)&&(!customer||item.customer_id===customer.id)
      &&state.projects.some(p=>p.id===item.project_id))
    return {
      project_id:project?.id||match?.project_id||state.projects[0]?.id||'',
      customer_id:customer?.id||state.customers.find(c=>c.id===match?.customer_id)?.id||null
    }
  }
 },
 actions:{
  rememberDelivery(row:Row,data:Row,detached=false){
    if(!this.user?.id||!row.id)return
    this.deliveryEdits.delete(row.id)
    const text=typedText(data)
    if(!Object.values(text).some(value=>value.trim())&&(detached||!data.record_for))return
    if(detached)this.recoveredText.push(text)
    else this.deliveryEdits.set(row.id,{version:row.version,text:data.record_for?{...text,record_for:{...data.record_for}}:text})
  },
  deliveryText(row:Row){
    const draft=this.deliveryEdits.get(row.id)
    if(!draft)return
    if(draft.version!==row.version){
      this.rememberDelivery(row,draft.text,true)
      return
    }
    return {...draft.text}
  },
  prepareDelivery(row:Row,note:string){
    const saved=this.deliveryEdits.get(row.id)
    // 更新进度会递增任务版本，已有交付草稿优先，不能无提示覆盖。
    if(saved&&saved.version!==row.version-1)this.rememberDelivery(row,saved.text,true)
    const current=this.deliveryEdits.get(row.id)?.text
    this.rememberDelivery(row,{...current,summary:current?.summary||note.trim()})
  },
  assignmentLabel(person:Row,task?:Row){
    return memberLabel(person,this.leaveByUser.get(person.id)||[],task)
  },
  rememberTask(task:Row){
    if(!task?.id||!task.project_id||!this.user||task.created_by!==this.user.id)return
    const choice={id:task.id,project_id:task.project_id,customer_id:task.customer_id||null}
    this.recentTaskChoices=[choice,...this.recentTaskChoices.filter(c=>c.id!==task.id)].slice(0,100)
  },
  async changeLocale(next:Locale){
    if(this.languageSaving||locale.value===next)return
    const previous=locale.value
    const revision=++this.languageRevision
    const user=this.user
    setLocale(next)
    if(!user||user.must_change_password)return
    this.languageSaving=true
    try{
      await api('/auth/locale','POST',{locale:next})
      if(revision===this.languageRevision && this.user && this.user.id===user.id)this.user.locale=next
    }catch(error){
      if(revision!==this.languageRevision||this.user?.id!==user.id)return
      setLocale(previous)
      throw error
    }finally{
      if(revision===this.languageRevision)this.languageSaving=false
    }
  },
  clearSession(mode:WorkspaceMode='team'){
    const next=this.requestId+1
    const revision=this.languageRevision+1
    this.$reset()
    this.mode=mode
    beginPage(mode)
    this.languageRevision=revision
    this.requestId=next
    setCsrfToken('')
  },
  forgetTasks(ids:string[]){
    const removed=new Set(ids)
    this.recentTaskChoices=this.recentTaskChoices.filter(item=>!removed.has(item.id))
  },
  async refresh(){
    const request=++this.requestId
    if(this.mode==='opc'){
      const user=this.user?.id
      try{
        const home=await api('/opc/space')
        if(request!==this.requestId||this.user?.id!==user)return
        const valid=home.enabled&&home.owner_id===user&&(!home.space||home.space.owner_id===user)
        this.opcHome=valid?home:null
        this.opcError=valid?'':'unavailable'
      }catch(error){
        if(request!==this.requestId)return
        this.opcHome=null
        const code=(error as {code?:string}).code
        this.opcError=code==='OPC_MAPPING_INVALID'?'mapping':
          ['SESSION_CHANGED','UNAUTHENTICATED','FORBIDDEN','OPC_DISABLED'].includes(code||'')?'unavailable':'retry'
      }
      this.ready=true
      return
    }
    const revision=this.languageRevision
    const saving=this.languageSaving
    const data=await api('/bootstrap').catch(error=>{if(request===this.requestId)throw error})
    if(request!==this.requestId)return
    // 初始化已带回授权成员、团队和客户关联，避免再请求两次相同的项目和团队清单。
    const projects=data.projects||[],teams=data.teams||[]
    if(data.user?.id!==this.user?.id){
      this.deliveryEdits.clear()
      this.recoveredText=[]
    }
    // 语言写入前或写入期间发起的刷新仍可更新业务数据，不能覆盖新的本地选择。
    if(data.user && this.user && data.user.id===this.user.id &&
       (saving||this.languageSaving||revision!==this.languageRevision)){
      data.user.locale=this.user.locale
    }else if(data.user?.locale==='en-US'||data.user?.locale==='zh-CN')setLocale(data.user.locale)
    this.$patch({
      user:data.user,teams,projects,users:data.users||[],templates:data.templates||[],
      milestones:data.milestones||[],customers:data.customers||[],projectCustomers:data.project_customers||[],
      leavePeriods:data.leave_periods||[],
      recentTaskChoices:data.recent_task_choices||[],ready:true
    })
    if(data.csrf_token)setCsrfToken(data.csrf_token)
  },
  async enter(data:Row){
    setCsrfToken(data.csrf_token||'')
    const user=data.user||data
    beginPage(this.mode,user.id)
    if(user.must_change_password){
      this.user=user
      this.ready=true
    }else if(this.mode==='opc'){
      const {csrf_token,...identity}=data.user?await api('/auth/me'):data
      this.user=identity
      if(identity.locale==='en-US'||identity.locale==='zh-CN')setLocale(identity.locale)
      await this.refresh()
    }else await this.refresh()
  },
  async restore(mode:WorkspaceMode='team'){
    this.clearSession(mode)
    const request=this.requestId
    try{
      const me=await api('/auth/me')
      if(request===this.requestId)await this.enter(me)
    }catch(error){
      if((error as Error).name==='AbortError')return
      this.clearSession(mode);this.ready=true
    }
  },
  async login(identifier:string,password:string){
    const data=await api('/auth/login','POST',{identifier,password})
    this.clearSession(this.mode)
    try{await this.enter(data);broadcastChange('account')}
    catch(error){this.clearSession(this.mode);this.ready=true;throw error}
  },
  async changePassword(current_password:string,new_password:string){
    await api('/auth/password/change','POST',{current_password,new_password})
    if(this.mode==='opc'){await this.restore('opc');return}
    await this.refresh()
  },
  async logout(){
    await api('/auth/logout','POST')
    try { sessionStorage.removeItem(draftKey) } catch { /* 存储被禁用时仍需正常退出 */ }
    this.clearSession()
    broadcastChange('account')
    this.ready=true
  }
 }
})
