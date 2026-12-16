<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {locale,t} from '../i18n'
import {statusLabel} from '../domain'
import type {OfficeDesk,OfficeSnapshot} from '../office'
const props=defineProps<{snapshot:OfficeSnapshot,desk:OfficeDesk,initial?:string,tab?:string}>()
defineEmits<{open:[id:string]}>()
const names=computed(()=>new Map(props.snapshot.desks.map(d=>[d.id,d.name])))
const tasks=computed(()=>{
 const d=props.desk
 const ids=new Set([d.current,...d.parallel??[],...d.queue,...d.waiting].map(t=>t?.id))
 return props.snapshot.nodes.filter(n=>ids.has(n.id)||n.assignee_id===d.id||n.acceptor_id===d.id||
  n.deliveries.some(v=>v.from_id===d.id)||n.steps.some(s=>s.actor_id===d.id))
})
const index=ref(props.initial??''), point=ref('')
watch([()=>props.desk.id,()=>props.initial],()=>{index.value=props.initial??'';point.value=''})
const node=computed(()=>tasks.value.find(n=>n.id===index.value)??tasks.value.find(n=>n.id===props.desk.current?.id)??tasks.value[0])
const numbers=computed(()=>new Map(props.snapshot.nodes.map(n=>[n.id,n.number])))
const before=computed(()=>props.snapshot.edges.filter(e=>e.to_id===node.value?.id))
const steps=computed(()=>node.value?.steps??[])
const position=computed(()=>point.value?steps.value.findIndex(s=>s.id===point.value):-1)
const selected=computed(()=>steps.value[position.value])
const fmt=(date:string)=>new Date(date).toLocaleString(locale.value,{timeZone:'Asia/Shanghai'})
const labels:Record<string,string>={claim:'认领',set_owners:'负责人',session_signal:'会话上报',start:'开始',submit:'提交验收',reject:'退回',return_accepted:'验收后退回',publish:'分派',reassign:'改派',accept:'验收通过',progress:'更新进度',pause:'暂停',resume:'继续',authorize_relay:'授权自动接力',claim_codex_relay:'自动领取',reserve_codex_successor:'申请启动后继会话',revoke_relay:'撤销接力',save_handoff:'保存交接',confirm_handoff_stop:'确认停机',receive_handoff:'接力领取',release:'上线',record_test:'登记测试',cancel:'终止',running:'运行中',waiting:'等待中',unknown:'信号未知',stopping:'停止中',stopped:'已停止',succeeded:'成功',failed:'失败',starting:'启动中'}
function jump(i:number){point.value=steps.value[i]?.id??''}
</script>
<template>
 <section v-if="node" class="activity">
  <header>
   <strong v-if="!tab">{{ desk.name }} · {{ t('工作轨迹') }}</strong>
   <select :value="node.id" :aria-label="t('选择任务')" @change="index=($event.target as HTMLSelectElement).value;point=''">
    <option v-for="n in tasks" :key="n.id" :value="n.id">{{ n.number }} · {{ n.title }}</option>
   </select>
   <button @click="$emit('open',node.id)">{{ t('查看任务') }}</button>
  </header>
  <p v-if="node.transfer" class="freeze">{{t(node.transfer==='ready'?'已停机，等待接力':'交接冻结，等待停机')}}</p>
  <p><template v-if="node.position">{{node.position}} · {{node.mode==='human'?t('真人'):node.mode==='hybrid'?t('人机协作'):'AI'}} · </template>{{statusLabel(node.status)}} · {{ t('执行人') }} {{names.get(node.assignee_id??'')??'—'}} · {{ t('验收人') }} {{names.get(node.acceptor_id??'')??'—'}} · {{ fmt(node.updated_at) }}</p>
  <div v-if="before.length">{{t('前置任务')}} <button v-for="e in before" :key="e.from_id" @click="$emit('open',e.from_id)">{{numbers.get(e.from_id)}}</button></div>
  <div v-if="node.next_actions.length">{{t('下游任务')}} <button v-for="id in node.next_actions" :key="id" @click="$emit('open',id)">{{numbers.get(id)}}</button></div>
  <template v-if="!tab||tab==='会话与尝试'">
  <h4>{{ t('会话与尝试') }} · {{node.sessions.length}}</h4>
  <small v-if="!node.sessions.length">{{t('无会话上报，仅展示任务状态')}}</small>
  <article v-for="s in node.sessions" :key="s.attempt_id+s.step_id+s.session_alias">
   <div class="session"><b>{{s.client}} {{s.session_alias}}</b><span>{{s.current?t('本次'):t('历史')}} · {{t(labels[s.state]??s.state)}}</span></div>
   <small>{{t('步骤标识')}} {{s.step_id}} · {{t('尝试标识')}} {{s.attempt_id}}</small>
   <p>{{s.summary}}</p>
   <small v-if="s.device_last_seen_at">{{t('设备心跳')}} {{fmt(s.device_last_seen_at)}} · </small><small>{{t('上报时间')}} {{fmt(s.occurred_at)}} · {{t('接收时间')}} {{fmt(s.received_at)}}</small>
  </article>
  </template>
  <template v-if="!tab||tab==='交付版本'">
  <h4>{{t('交付版本')}} · {{node.deliveries.length}}</h4>
  <small v-if="!node.deliveries.length">{{t('暂无交付版本')}}</small>
  <button v-for="d in node.deliveries" :key="d.id" @click="$emit('open',node.id)">v{{d.version}} · {{names.get(d.from_id)??'—'}} · {{fmt(d.at)}}</button>
  </template>
  <template v-if="!tab||tab==='步骤回放'">
  <h4>{{ t('步骤回放') }} · {{steps.length}}</h4>
  <small v-if="!steps.length">{{t('暂无步骤记录')}}</small>
  <template v-if="steps.length">
   <div class="controls">
    <button :aria-label="t('上一步')" :disabled="position===0" @click="jump(position<0?steps.length-1:position-1)">←</button>
    <input type="range" min="0" :max="steps.length-1" :value="position<0?steps.length-1:position" :aria-label="t('步骤回放')" @input="jump(Number(($event.target as HTMLInputElement).value))"/>
    <button :aria-label="t('下一步')" :disabled="position<0" @click="jump(position+1)">→</button>
    <button @click="point=''">{{t('回到最新')}}</button>
   </div>
   <p v-if="selected">{{t('历史')}} · {{fmt(selected.at)}} · {{names.get(selected.actor_id)??'—'}} · {{selected.signal?selected.signal.session_alias+' · '+selected.signal.summary:t(labels[selected.action]??selected.action)}}</p>
   <ol v-else><li v-for="(s,i) in steps" :key="s.id"><button @click="jump(i)">{{fmt(s.at)}} · {{names.get(s.actor_id)??'—'}} · {{s.signal?s.signal.session_alias+' · '+s.signal.summary:t(labels[s.action]??s.action)}} {{s.source==='agent'?'· Agent':''}}</button></li></ol>
  </template>
  </template>
 </section>
 <p v-else-if="tab">{{t('无可见在办')}}</p>
</template>
<style scoped>
.activity{padding:12px 0;overflow-wrap:anywhere;min-width:0;font-size:14px;color:#1d302c;line-height:1.55}
header,.controls,.session{display:flex;align-items:center;flex-wrap:wrap;gap:8px;justify-content:space-between}
select,button{max-width:100%;min-width:0;border-radius:6px;color:#166553;background:white;border:1px solid #dfe7e4;cursor:pointer;padding:5px 9px;font:inherit;text-align:left;overflow-wrap:anywhere}
select,.controls input{flex:1;min-width:60px;accent-color:#166553}
select{color:#1d302c;text-overflow:ellipsis}
button:enabled:hover{background:#edf6f2}
button:disabled{opacity:.5;cursor:default}
ol{max-height:48vh;overflow:auto;margin:8px 0;padding:0;list-style:none}
li button{border:0;width:100%;font-size:13px;padding:8px 0}
li+li,article{border-top:1px solid #dfe7e4}
h4{margin:16px 0 8px;font-size:14px}
article{padding:10px 0}
p{margin:6px 0}
small,.session span,header+p{color:#667772;font-size:13px}
p.freeze{color:#874007;border-inline-start:3px solid #ad6b26;padding-inline-start:8px}
</style>
