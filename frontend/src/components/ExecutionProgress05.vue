<script setup lang="ts">
import {computed} from 'vue'
import {fmtDate} from '../domain'
import {label,stepName,tr} from '../execution05'
const props=defineProps<{view:any,task:any}>()
const status=computed(()=>props.view.status)
const progress=computed(()=>props.view.progress)
const result=computed(()=>progress.value?.delivery)
const review=computed(()=>result.value?.review)
const finished=computed(()=>['accepted','cancelled'].includes(status.value.phase))
const active=computed(()=>status.value.sessions.filter((s:any)=>s.current&&['running','waiting','starting','stopping'].includes(s.state)))
const transfers=computed(()=>progress.value?.transfers||[])
const latest=computed(()=>transfers.value.at(-1))
function name(id:string){return progress.value?.names?.[id]||tr('姓名未记录','Name unavailable')}
const assignee=computed(()=>progress.value?name(progress.value.assignee):props.task.assignee_name||tr('姓名未记录','Name unavailable'))
const next=computed(()=>{
 const phase=status.value.phase
 if(finished.value)return ''
 if(phase==='paused')return tr('等待恢复任务','Waiting for the task to resume')
 if(status.value.policy?.route)return tr('需要人工处理','Manual intervention required')
 const pending=props.view.pending_handoff
 if(pending&&pending.version!==status.value.version)return tr('任务已变更，交接需重新核对','Task changed. Review the handoff again.')
 if(pending?.state==='frozen')return tr('等待原会话停止并同步','Waiting for the original session to stop and sync')
 if(pending?.state==='ready')return tr('等待新会话接收','Awaiting pickup by a new session')
 if(props.view.frozen)return tr('等待交接','Handoff in progress')
 const nodes=props.view.flow?.nodes||[]
 if(nodes.some((n:any)=>n.id===props.task.id&&!n.ready)){
   const responsible=nodes.filter((n:any)=>n.id!==props.task.id&&n.ready&&!n.blocked&&['todo','in_progress','pending_review'].includes(n.status))
    .map((n:any)=>props.view.members?.find((m:any)=>m.id===(n.status==='pending_review'?n.reviewer_id:n.owner_id))?.name).filter(Boolean)
   return [tr('等待前置任务','Waiting for prerequisites'),...new Set(responsible)].join(' · ')
 }
 if(phase==='pending_review')return tr('等待验收','Awaiting review')+' · '+name(progress.value?.reviewer)
 if(props.task.blocked_reason)return tr('等待解除阻塞','Waiting for a blocker to clear')
 if(phase==='todo')return tr('开始处理','Start work')
 if(review.value&&['reject','return_accepted'].includes(review.value.result))return tr('修改后重新提交','Revise and resubmit')
 if(phase==='in_progress')return tr('提交成果','Submit work')
 return ''
})
</script>
<template>
  <div class="facts">
    <strong>{{label(status.phase)}}</strong>
    <span>{{tr('执行人','Assignee')}} · {{assignee}}</span>
    <span v-if="next">{{tr('下一步','Next')}} · {{next}}</span>
  </div>
  <template v-if="!finished&&status.phase==='in_progress'">
    <p v-for="s in active" :key="s.cursor">{{name(s.by)}} · {{stepName(s.step_id)}} · {{label(s.state)}}<template v-if="s.summary"> · {{s.summary}}</template></p>
    <p v-if="!active.length&&!view.frozen" class="minor">{{tr('暂无正在执行的步骤上报','No current step activity reported')}}</p>
  </template>
  <div v-if="result" class="delivery">
    <p><strong>{{finished||status.phase==='pending_review'?tr('交付成果','Delivery'):tr('上次提交','Previous submission')}}</strong>
      <span class="minor">{{name(result.author)}} · {{fmtDate(result.at)}}</span></p>
    <p v-if="result.summary" class="text">{{result.summary}}</p>
    <p v-if="review"><strong>{{review.result==='accept'?tr('验收通过','Accepted'):tr('已退回','Returned')}}</strong>
      <span class="minor">{{name(review.by)}} · {{fmtDate(review.at)}}</span></p>
    <p v-if="review?.reason" class="text">{{review.reason}}</p>
  </div>
  <p v-if="latest"><strong>{{tr('最近交接','Latest handoff')}}</strong>
    {{name(latest.by)}} · {{label(latest.action)}} · {{fmtDate(latest.at)}}</p>
</template>
<style scoped>
.facts{display:flex;align-items:baseline;flex-wrap:wrap;gap:6px 18px;margin:8px 0 12px}
.facts strong{color:var(--accent)}
.delivery{margin:12px 0}
.minor{font-size:13px;color:var(--muted)}
strong{margin-right:8px}
p{margin:7px 0;overflow-wrap:anywhere}
.text{white-space:pre-wrap}
</style>
