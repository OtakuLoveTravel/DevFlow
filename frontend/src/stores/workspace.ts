import { defineStore } from 'pinia'
import { api, setCsrfToken } from '../api/client'
import type { Row } from '../domain'
export const useWorkspace=defineStore('workspace',{
 state:()=>({user:null as Row|null,workspaces:[] as Row[],teams:[] as Row[],projects:[] as Row[],users:[] as Row[],templates:[] as Row[],milestones:[] as Row[],customers:[] as Row[],projectCustomers:[] as Row[],projectId:'',customerId:'',teamId:'',ready:false}),
 actions:{
  async refresh(){const data=await api('/bootstrap');this.user=data.user;this.teams=data.teams||[];this.projects=data.projects||[];try{const [projects,teams]=await Promise.all([api('/projects'),api('/teams')]);this.projects=projects;this.teams=teams}catch{};this.users=data.users||[];this.templates=data.templates||[];this.milestones=data.milestones||[];this.customers=data.customers||[];this.projectCustomers=data.project_customers||[];if(data.csrf_token)setCsrfToken(data.csrf_token);try{this.workspaces=await api('/workspaces')}catch{};this.ready=true},
  async restore(){try{const me=await api('/auth/me');this.user=me.user||me;if(me.csrf_token)setCsrfToken(me.csrf_token);if(!this.user?.must_change_password)await this.refresh();this.ready=true}catch{this.user=null;this.ready=true}},
  async login(identifier:string,password:string){const data=await api('/auth/login','POST',{identifier,password});setCsrfToken(data.csrf_token||'');this.user=data.user||data;if(!this.user?.must_change_password)await this.refresh();this.ready=true},
  async changePassword(current_password:string,new_password:string){const data=await api('/auth/password/change','POST',{current_password,new_password});this.user=data.user||data;await this.refresh()},
  async logout(){await api('/auth/logout','POST');this.user=null;setCsrfToken('')}
 }
})
