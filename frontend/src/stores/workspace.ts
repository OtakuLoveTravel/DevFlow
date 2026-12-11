import { defineStore } from 'pinia'
import { api, setCsrfToken } from '../api/client'
import type { Row } from '../domain'
export const useWorkspace=defineStore('workspace',{
 state:()=>({user:null as Row|null,teams:[] as Row[],projects:[] as Row[],users:[] as Row[],templates:[] as Row[],milestones:[] as Row[],projectId:'',teamId:'',ready:false}),
 actions:{
  async refresh(){const data=await api('/bootstrap');this.user=data.user;this.teams=data.teams||[];this.projects=data.projects||[];this.users=data.users||[];this.templates=data.templates||[];this.milestones=data.milestones||[];if(data.csrf_token)setCsrfToken(data.csrf_token);this.ready=true},
  async restore(){try{const me=await api('/auth/me');this.user=me.user||me;if(me.csrf_token)setCsrfToken(me.csrf_token);await this.refresh()}catch{this.user=null;this.ready=true}},
  async login(email:string,password:string){const data=await api('/auth/login','POST',{email,password});setCsrfToken(data.csrf_token||'');this.user=data.user||data;await this.refresh()},
  async logout(){await api('/auth/logout','POST');this.user=null;setCsrfToken('')}
 }
})
