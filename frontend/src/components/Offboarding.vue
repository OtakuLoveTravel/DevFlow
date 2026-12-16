<script setup lang="ts">
import {computed, ref, watch} from 'vue'
import {newRequestId} from '../browserCrypto'
import {api} from '../api/client'
import {locale} from '../i18n'
import {useWorkspace} from '../stores/workspace'
import {statusLabel} from '../domain'

interface Result {
 status:string
 pending:string[]
 completed:string[]
 error?:string
 at:string
 actor_id:string
}
interface Plan {
 name:string
 user_id:string
 active:boolean
 role:string
 preview_version:string
 in_flight:number
 counts:Record<string,number>
 blockers:{name:string,kind:string}[]
 tasks:{id:string, number:string, roles:string[], candidates:string[], delivery_version:number|null,status:string}[]
 history:Result[]
}
const store=useWorkspace()
const user=ref(''), role=ref(''), busy=ref(false), plan=ref<Plan>(), error=ref('')
const projects=ref<{name:string,tasks:number,manages:boolean}[]>([])
const replacements=ref<Record<string,string>>({}), approved=ref(false)
const candidates=computed(()=>store.users.filter(row=>row.id!==store.user?.id))
const en=computed(()=>locale.value==='en-US')
const tr=(zh:string,english:string)=>en.value?english:zh
const labels:Record<string,[string,string]>={
 member:['项目成员','Member'],manager:['主管','Manager'],admin:['组织管理员','Admin'],viewer:['组织只读','Organization viewer'],
 delegated:['为他人签发的凭证','Credentials issued for others'],
 sources:['开发活动来源','Activity sources'],
 integrations:['事件订阅','Event subscriptions'],rules:['自动规则','Automation rules'],
 sessions:['网页登录','Web sessions'],credentials:['独立凭证','Credentials'],devices:['设备','Devices'],leases:['执行租约','Leases'],
 dispatches:['派单','Dispatches'],accounts:['发信账号','Senders'],subscriptions:['报告订阅','Subscriptions'],
 notifications:['待发邮件','Outbox'],projects:['项目关系','Project memberships'],teams:['团队关系','Team memberships'],
 assignee_id:['执行','Assigned'],acceptor_id:['验收','Review'],collaborator_ids:['协作','Collaborate'],owner_ids:['负责','Owner'],
 access:['撤销访问','Revoke access'],memberships:['移除成员关系','Remove memberships']
}
const label=(id:string)=>labels[id]?tr(...labels[id]):id
const name=(id:string)=>store.users.find(row=>row.id===id)?.name||id
const ready=computed(()=>plan.value && !plan.value.blockers.length && plan.value.tasks.every(t=>t.candidates.includes(replacements.value[t.id])))
const url=()=>'/offboarding/'+encodeURIComponent(user.value)
async function scope(){
 projects.value=[]
 if(!role.value)return
 const data=await api(url()+'/permissions/'+role.value)
 projects.value=data.projects
}
async function preview(){
 plan.value=undefined
 projects.value=[]
 role.value=''
 replacements.value={}
 approved.value=false
 if(!user.value)return
 const data:Plan=await api(url())
 plan.value=data
 role.value=data.role
 await scope()
}
async function run(action:()=>Promise<void>){
 if(busy.value)return
 busy.value=true
 error.value=''
 try{await action()}catch(e){error.value=(e as Error).message}
 finally{busy.value=false}
}
async function confirm(){
 const current=plan.value
 if(!current||!approved.value||!ready.value||current.user_id!==user.value)return
 approved.value=false
 await api(url()+'/confirm','POST',{request_id:newRequestId(),preview_version:current.preview_version,replacements:replacements.value})
 plan.value=undefined
 await store.refresh()
 await preview()
}
watch(replacements,()=>{approved.value=false},{deep:true})
</script>

<template>
 <details v-if="store.user?.role==='admin'" class="offboarding">
  <summary>{{tr('权限预览与离职交接','Access preview and offboarding')}}</summary>
  <fieldset :disabled="busy">
   <label>{{tr('成员','Member')}}
    <select v-model="user" @change="run(preview)">
     <option value="">{{tr('选择成员','Choose a member')}}</option>
     <option v-for="person in candidates" :key="person.id" :value="person.id">{{person.name}}</option>
    </select>
   </label>
   <button type="button" :disabled="!user" @click="run(preview)">{{tr('重新预览','Refresh preview')}}</button>
   <p v-if="error" role="alert">{{error}}</p>
   <template v-if="plan">
    <h4>{{plan.name}} · {{label(plan.role)}} · {{plan.active?tr('登录开启','Sign-in enabled'):tr('登录关闭','Sign-in disabled')}}</h4>
    <label>{{tr('模拟角色，不变更授权','Preview a role without granting access')}}
     <select v-model="role" @change="run(scope)">
      <option v-for="r in ['member','manager','viewer','admin']" :key="r" :value="r">{{label(r)}}</option>
     </select>
    </label>
    <p>{{tr('沿用已有项目与团队关系。主管仅管理获授权范围，组织只读可查看全组织业务。','Existing memberships apply. Managers need delegated scope. Viewers see organization-wide data.')}}</p>
    <ul><li v-for="(p,i) in projects" :key="i">{{p.name}} · {{tr('可见任务','Visible tasks')}} {{p.tasks}} {{p.manages?tr('可管理草稿','Draft manager'):''}}</li></ul>
    <h4>{{tr('离职影响清单','Offboarding impact')}}</h4>
    <div class="counts"><span v-for="(count,key) in plan.counts" :key="key">{{label(key)}} {{count}}</span></div>
    <p>{{tr('将关闭登录、要求复用账号前修改密码、撤销执行授权、停用发信账号及关联订阅、取消待发邮件、降为成员并移除项目与团队关系。已撤销的访问不会因接替失败而恢复。','Disables sign-in, requires a password change on reactivation, revokes execution access, disables senders and affected subscriptions, cancels queued mail, sets the role to member and removes memberships. Failed transfers never restore revoked access.')}}</p>
    <p v-if="plan.counts.delegated">{{tr('该成员为他人签发的凭证、关联设备与派单也将停用。请先为受影响的同事换发凭证。','Credentials issued for others, linked devices and dispatches will also stop. Reissue credentials for affected colleagues first.')}}</p>
    <p v-if="plan.in_flight">{{tr('正在发送的邮件可能已送达，请人工复核','Messages in flight may already have been delivered')}} · {{plan.in_flight}}</p>
    <p v-for="b in plan.blockers" :key="b.kind+b.name">{{b.name}} · {{b.kind==='handoff'?tr('请先完成在途交接','Finish outstanding handoff first'):tr('请先在组织管理中更换主管','Assign another manager in Organization first')}}</p>
    <label v-for="task in plan.tasks" :key="task.id">
     {{task.number}} · {{statusLabel(task.status)}} · {{task.roles.map(label).join(' / ')}}
     <span v-if="task.delivery_version">{{tr('交付','Delivery')}} v{{task.delivery_version}}</span>
     <select v-model="replacements[task.id]">
      <option v-for="id in task.candidates" :key="id" :value="id">{{name(id)}}</option>
     </select>
     {{task.candidates.length?tr('选择接替人','Choose replacement'):tr('缺少可用的项目成员','No eligible member')}}
    </label>
    <label><input type="checkbox" v-model="approved" :disabled="!ready">{{tr('我已核实接替人、外部执行已停止，同意完整离职','I verified replacements and stopped external work. I authorize full offboarding.')}}</label>
    <button type="button" :disabled="!approved||!ready" @click="run(confirm)">{{tr('确认离职并交接','Confirm offboarding')}}</button>
    <div v-for="r in plan.history" :key="r.at" role="status">
     {{new Date(r.at).toLocaleString(locale)}} · {{name(r.actor_id)}} · {{tr('成功步骤','Steps completed')}} {{r.completed.length}}
     <strong v-if="r.status==='retry'">{{tr('请解决首项问题后重新预览并确认重试','Resolve the first issue and refresh before retrying')}} {{r.error}} · {{r.pending.map(id=>plan?.tasks.find(t=>t.id===id)?.number||label(id)).join(' / ')}}</strong>
     <span v-else>{{tr('交接完成','Completed')}}</span>
    </div>
   </template>
  </fieldset>
 </details>
</template>

<style scoped>
.offboarding{border:1px solid #cadbd6;border-radius:10px;padding:14px;margin-block:16px;overflow-wrap:anywhere}
summary{font-weight:600;cursor:pointer}
fieldset{border:0;padding:0;min-width:0;margin:0;font-size:14px}
label,.counts{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:12px 0}
.counts span{padding:5px 9px;border-radius:6px;background:#edf6f2;color:#25594d}
select,button{max-width:100%;border:1px solid #afc5bf;background:white;color:#174d41;border-radius:6px;padding:7px}
button:enabled{cursor:pointer}
button:disabled{opacity:.55}
strong,[role=alert]{color:#a43b23}
[role=status]{margin-top:12px}
</style>
