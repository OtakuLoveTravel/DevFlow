<script setup lang="ts">
import {computed, ref, watch} from 'vue'
import {newRequestId} from '../browserCrypto'
import {api} from '../api/client'
import {locale} from '../i18n'
import {useWorkspace} from '../stores/workspace'
import {fmtDate,statusLabel} from '../domain'
import OffboardingImpact, {type Impact} from './OffboardingImpact.vue'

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
 impact?:Impact
 blockers:{name:string,kind:string}[]
 tasks:{id:string, number:string, title:string, roles:string[], candidates:string[], delivery_version:number|null,status:string}[]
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
 relays:['Codex 接力授权','Codex relay grants'],intents:['待确认操作','Pending confirmations'],
 oauth:['OAuth 授权记录','OAuth grants'],verify:['复查访问和任务','Verify access and task transfers'],
 sources:['开发活动来源','Activity sources'],
 integrations:['事件订阅','Event subscriptions'],rules:['自动规则','Automation rules'],
 sessions:['网页登录','Web sessions'],credentials:['独立凭证','Credentials'],devices:['设备','Devices'],leases:['任务领取记录','Task claims'],
 dispatches:['派单','Dispatches'],accounts:['发信账号','Senders'],subscriptions:['报告订阅','Subscriptions'],
 notifications:['待发邮件','Outbox'],projects:['项目关系','Project memberships'],teams:['团队关系','Team memberships'],
 assignee_id:['执行','Assigned'],acceptor_id:['验收','Review'],collaborator_ids:['协作','Collaborate'],owner_ids:['负责','Owner'],
 access:['撤销访问','Revoke access'],memberships:['移除成员关系','Remove memberships']
}
const label=(id:string)=>labels[id]?tr(...labels[id]):id
const name=(id:string)=>store.users.find(row=>row.id===id)?.name||id
const affected=computed(()=>Object.entries(plan.value?.counts??{}).filter(([,n])=>n>0))
const finished=computed(()=>plan.value&&!plan.value.active&&!plan.value.tasks.length&&!affected.value.length
 &&plan.value.history?.[0]?.status==='complete'&&plan.value.history[0].completed.includes('verify'))
const ready=computed(()=>plan.value && !error.value && !finished.value && role.value===plan.value.role && !plan.value.blockers.length && plan.value.tasks.every(t=>t.candidates.includes(replacements.value[t.id])))
const url=()=>'/offboarding/'+encodeURIComponent(user.value)
async function scope(){
 approved.value=false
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
 <section v-if="store.user?.role==='admin'" class="offboarding" :aria-label="tr('权限预览与离职交接','Access preview and offboarding')">
  <h3>{{tr('权限预览与离职交接','Access preview and offboarding')}}</h3>
  <p>{{tr('选择成员，查看他在各项目能做什么。仅停用登录请到「成员档案」。','Choose a member to inspect their access. To disable sign-in only, use Member profiles.')}}</p>
  <fieldset :disabled="busy">
   <div class="person">
   <label>{{tr('成员','Member')}}
    <select v-model="user" @change="run(preview)">
     <option value="">{{tr('选择成员','Choose a member')}}</option>
     <option v-for="person in candidates" :key="person.id" :value="person.id">{{person.name}}</option>
    </select>
   </label>
   <button type="button" :disabled="!user" @click="run(preview)">{{tr('重新预览','Refresh preview')}}</button>
   </div>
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
    <button type="button" v-if="role!==plan.role" @click="role=plan.role;run(scope)">{{tr('结束模拟，返回实际权限','End preview and return to current permissions')}}</button>
    <template v-else>
    <h4>{{tr('离职影响清单','Offboarding impact')}}</h4>
    <div class="counts" v-if="affected.length">
     <span v-for="[key,count] in affected" :key="key">{{label(key)}} {{count}}</span>
    </div>
    <p v-else>{{tr('没有需要撤销的关联记录。','No linked records to revoke.')}}</p>
    <OffboardingImpact v-if="plan.impact" :impact="plan.impact"/>
    <template v-if="!finished">
    <p>{{tr('将关闭登录、要求复用账号前修改密码、撤销执行授权、停用发信账号及关联订阅、取消待发邮件、降为成员并移除项目与团队关系。已撤销的访问不会因接替失败而恢复。','Disables sign-in, requires a password change on reactivation, revokes execution access, disables senders and affected subscriptions, cancels queued mail, sets the role to member and removes memberships. Failed transfers never restore revoked access.')}}</p>
    <p v-if="plan.counts.delegated">{{tr('该成员为他人签发的凭证、关联设备与派单也将停用。请先为受影响的同事换发凭证。','Credentials issued for others, linked devices and dispatches will also stop. Reissue credentials for affected colleagues first.')}}</p>
    <p v-if="plan.in_flight">{{tr('正在发送的邮件可能已送达，请人工复核','Messages in flight may already have been delivered')}} · {{plan.in_flight}}</p>
    <p v-for="b in plan.blockers" :key="b.kind+b.name">{{b.name}} · {{b.kind==='handoff'?tr('请先完成在途交接','Finish outstanding handoff first'):tr('请先在组织管理中更换主管','Assign another manager in Organization first')}}</p>
    <h4 v-if="plan.tasks.length">{{tr('待移交的任务','Tasks to transfer')}} · {{plan.tasks.length}}</h4>
    <label class="transfer" v-for="task in plan.tasks" :key="task.id">
     <span><b>{{task.title}}</b>
      <small>{{task.number}} · {{statusLabel(task.status)}} · {{task.roles.map(label).join(' / ')}}
       <span v-if="task.delivery_version"> · {{tr('交付','Delivery')}} v{{task.delivery_version}}</span>
      </small>
     </span>
     <select v-if="task.candidates.length" v-model="replacements[task.id]" :aria-label="tr('选择接替人','Choose replacement')+' '+task.number">
      <option :value="undefined" disabled>{{tr('选择接替人','Choose replacement')}}</option>
      <option v-for="id in task.candidates" :key="id" :value="id">{{name(id)}}</option>
     </select>
     <strong v-else>{{tr('缺少可用的项目成员','No eligible member')}}</strong>
    </label>
    <label><input type="checkbox" v-model="approved" :disabled="!ready">{{tr('我已核实接替人、外部执行已停止，同意完整离职','I verified replacements and stopped external work. I authorize full offboarding.')}}</label>
    <button type="button" :disabled="!approved||!ready" @click="run(confirm)">{{tr('确认离职并交接','Confirm offboarding')}}</button>
    </template>
    <div v-for="r in plan.history" :key="r.at" role="status">
     {{fmtDate(r.at)}} · {{name(r.actor_id)}} · {{tr('成功步骤','Steps completed')}} {{r.completed.length}}
     <strong v-if="r.status==='retry'">{{tr('请解决首项问题后重新预览并确认重试','Resolve the first issue and refresh before retrying')}} {{r.error==='OFFBOARDING_INCOMPLETE'?tr('仍有授权或任务未处理','Access or tasks remain'):r.error}} · {{r.pending.map(id=>plan?.tasks.find(t=>t.id===id)?.number||label(id)).join(' / ')}}</strong>
     <span v-else-if="r.completed.includes('verify')">{{tr('已复查，未发现遗留授权或待移交任务','Verified. No remaining access or tasks to transfer.')}}</span>
     <span v-else>{{tr('交接完成','Completed')}}</span>
    </div>
    </template>
   </template>
  </fieldset>
 </section>
</template>

<style scoped>
.offboarding{min-height:0;overflow:auto;flex:1;padding:8px 12px 24px 0;overflow-wrap:anywhere;line-height:1.55;scrollbar-gutter:stable}
h3{margin:0;font-size:16px}
h4{font-size:14px;margin:12px 0 6px}
h4:not(:first-of-type){border-top:1px solid #dae4df;padding-top:14px;margin-top:16px}
p{font-size:14px;margin:6px 0;color:#465d57}
.person{display:flex;align-items:center;gap:8px 14px;flex-wrap:wrap;margin-block:12px}
.person label{margin:0}
label.transfer{display:grid;grid-template-columns:minmax(0,1fr) minmax(140px,24%);border-bottom:1px solid #e4ece9;padding:10px 0;margin:0}
.transfer b{font-weight:500}
.transfer small{display:block;color:#546962;font-size:13px}
@media(max-width:600px){label.transfer{grid-template-columns:minmax(0,1fr);gap:6px}}
fieldset{max-width:960px;border:0;padding:0;min-width:0;margin:0;font-size:14px}
label,.counts{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:12px 0}
.counts{gap:6px 16px;font-variant-numeric:tabular-nums}
select,button{min-width:0;max-width:100%;font:inherit;border:1px solid #afc5bf;background:white;color:#174d41;border-radius:6px;padding:7px}
button:enabled{cursor:pointer}
button:disabled{opacity:.55}
strong,[role=alert]{color:#a43b23}
[role=status]{margin-top:12px}
</style>
