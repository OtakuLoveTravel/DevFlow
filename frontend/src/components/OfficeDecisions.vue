<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {locale} from '../i18n'
import {decisionQueue,unknownSignal,type OfficeSnapshot,type OfficeNode} from '../office'
import {tr,taskPage} from '../execution05'
const props=defineProps<{snapshot:OfficeSnapshot}>()
const emit=defineEmits<{task:[id:string],execution:[id:string]}>()
const page=ref(1),unassigned=ref(false)
const all=computed(()=>decisionQueue(props.snapshot))
const waiting=computed(()=>all.value.filter(item=>item.node.needs_claim))
const visible=computed(()=>taskPage(unassigned.value?waiting.value:all.value,page.value,5))
const names=computed(()=>new Map(props.snapshot.desks.map(d=>[d.id,d.name])))
watch(unassigned,()=>{page.value=1})
watch(()=>waiting.value.length,n=>{if(!n)unassigned.value=false})
function reason(n:OfficeNode){
 if(n.needs_review)return tr('交付待复核','Review previous delivery')
 if(n.transfer)return n.transfer==='ready'?tr('等待接手','Waiting for handoff'):tr('等待停机','Awaiting shutdown')
 if(n.status==='paused')return tr('任务暂停','Task paused')
 if(n.blocked)return n.missing?.length?tr('等待前置任务','Waiting for prerequisites'):tr('阻塞','Blocked')
 if(n.needs_claim)return tr('待认领','Unassigned')
 if(unknownSignal(n))return tr('会话信号未知，请核实','Session signal unknown. Verify activity.')
 return tr('待验收','Awaiting review')
}
function owner(n:OfficeNode){
 const id=n.needs_review||n.status==='pending_review'?n.acceptor_id:n.assignee_id
 return id?names.value.get(id):''
}
function time(value:string){
 return new Date(value).toLocaleString(locale.value,{timeZone:'Asia/Shanghai',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})
}
function canCheck(n:OfficeNode){
 return !!(n.can_coordinate||n.assignee_id===props.snapshot.viewer_id)
}
</script>
<template>
 <details v-if="all.length" class="decisions">
  <summary><b>{{tr('待协调与验收','Needs attention')}} ({{all.length}})</b>
   <span>{{reason(all[0].node)}} · {{all[0].node.title}}</span>
  </summary>
  <div v-if="waiting.length||visible.pages>1" class="pages">
   <label v-if="waiting.length"><input v-model="unassigned" type="checkbox">{{tr('只看待认领','Unassigned only')}} ({{waiting.length}})</label>
   <template v-if="visible.pages>1">
    <button :disabled="visible.index===1" @click="page=visible.index-1">{{tr('上一页','Previous')}}</button>
    {{visible.index}} / {{visible.pages}}
    <button :disabled="visible.index>=visible.pages" @click="page=visible.index+1">{{tr('下一页','Next')}}</button>
   </template>
  </div>
  <div class="decision" v-for="{node:n,since,affected} in visible.rows" :key="n.id">
   <div>
    <button class="subject" @click="emit('task',n.id)">{{n.number}} · {{n.title}}</button>
    <small>{{reason(n)}}<template v-if="owner(n)"> · {{owner(n)}}</template>
     <template v-if="affected"> · {{tr('影响后续任务','Blocked downstream tasks')}} {{affected}}</template>
     · {{unknownSignal(n)&&!n.blocked&&!n.transfer?tr('最后上报','Last signal'):since?tr('开始等待','Waiting since'):tr('更新','Updated')}} {{time(since||n.updated_at)}}
    </small>
   </div>
   <button v-if="canCheck(n)&&!n.needs_review&&n.status!=='pending_review'" @click="emit('execution',n.id)">
    {{unknownSignal(n)?tr('核实进展','Check activity'):tr('执行进度','Execution')}}
   </button>
   <button v-else @click="emit('task',n.id)">{{(n.needs_review||n.status==='pending_review')&&(n.acceptor_id===snapshot.viewer_id||n.can_coordinate)?tr('核对交付','Review delivery'):tr('查看任务','View task')}}</button>
  </div>
 </details>
</template>
<style scoped>
.decisions{min-width:0;padding:4px 0;font-size:14px}
summary{cursor:pointer;line-height:24px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
summary span,small{color:var(--muted);font-size:13px}
summary span{margin-left:14px}
small{display:block;overflow-wrap:anywhere}
.pages,.decision{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:6px 0}
.decision{border-top:1px solid var(--line)}
.decision>div{flex:1 1 205px;min-width:0}
button{color:var(--accent);font:inherit;border:none;cursor:pointer;background:transparent;padding:4px 0;text-align:left;overflow-wrap:anywhere}
button:disabled{opacity:.5}
.pages{justify-content:flex-end}
.pages label{margin-right:auto}
</style>
