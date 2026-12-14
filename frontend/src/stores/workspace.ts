import {setLocale} from '../i18n'
import { defineStore } from 'pinia'
import { api, setCsrfToken } from '../api/client'
import type { Row } from '../domain'

export const useWorkspace=defineStore('workspace',{
 state:()=>({
   user:null as Row|null,workspaces:[] as Row[],teams:[] as Row[],projects:[] as Row[],users:[] as Row[],
   templates:[] as Row[],milestones:[] as Row[],customers:[] as Row[],projectCustomers:[] as Row[],
   projectId:'',customerId:'',teamId:'',ready:false,requestId:0
 }),
 actions:{
  clearSession(){
    const next=this.requestId+1
    this.$reset()
    this.requestId=next
    setCsrfToken('')
  },
  async refresh(){
    const request=++this.requestId
    const data=await api('/bootstrap')
    if(request!==this.requestId)return
    // 初始化已带回授权成员、团队和客户关联，避免再请求两次相同的项目和团队清单。
    const projects=data.projects||[],teams=data.teams||[]
    const workspaces=await api('/workspaces').catch(()=>[])
    // 完整的账号及授权范围一次更新，退出前发起的请求不能恢复旧会话。
    if(request!==this.requestId)return
    if(data.user?.locale==='en-US'||data.user?.locale==='zh-CN')setLocale(data.user.locale)
    this.$patch({
      user:data.user,teams,projects,workspaces,users:data.users||[],templates:data.templates||[],
      milestones:data.milestones||[],customers:data.customers||[],projectCustomers:data.project_customers||[],
      ready:true
    })
    if(data.csrf_token)setCsrfToken(data.csrf_token)
  },
  async enter(data:Row){
    setCsrfToken(data.csrf_token||'')
    const user=data.user||data
    if(user.must_change_password){
      this.user=user
      this.ready=true
    }else await this.refresh()
  },
  async restore(){
    this.clearSession()
    try{await this.enter(await api('/auth/me'))}
    catch{this.clearSession();this.ready=true}
  },
  async login(identifier:string,password:string){
    const data=await api('/auth/login','POST',{identifier,password})
    this.clearSession()
    try{await this.enter(data)}
    catch(error){this.clearSession();this.ready=true;throw error}
  },
  async changePassword(current_password:string,new_password:string){
    await api('/auth/password/change','POST',{current_password,new_password})
    await this.refresh()
  },
  async logout(){
    await api('/auth/logout','POST')
    this.clearSession()
    this.ready=true
  }
 }
})
