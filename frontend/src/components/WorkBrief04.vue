<script setup lang="ts">
import {computed} from 'vue'
import {fmtDate} from '../domain'
import {tr,label,evidenceUrl,type Brief} from '../feature04'

const props=defineProps<{brief:Brief; archived:boolean}>()
type Item=Brief['items'][number]
const groups=computed(()=>{
 const {items,cadence}=props.brief
 const complete=cadence==='week'?tr('本周完成','Completed this week'):cadence==='month'?tr('本月完成','Completed this month'):tr('当天完成','Completed that day')
 const sections=[complete,tr('当前进度','In progress'),tr('接下来要做','Up next'),tr('需要帮助','Needs help'),tr('待核对','Needs verification')]
   .map(title=>({title,rows:[] as Item[]}))
 for(const task of items){
   const group=task.status==='unknown'?4:task.status==='accepted'&&(task.accepted_at||task.recorded_by_self)?0:task.risk?3:task.status==='todo'?2:1
   sections[group].rows.push(task)
 }
 return sections.filter(section=>section.rows.length)
})
const reportHeading=computed(()=>{
 const period=label(props.brief.cadence)
 return (props.brief.team?tr('团队','Team '):tr('个人','Personal '))+period.toLowerCase()
})
const range=computed(()=>{
 const {start,end_exclusive}=props.brief
 const last=new Date(Date.parse(end_exclusive+'T00:00:00Z')-86400000).toISOString().slice(0,10)
 return start===last?start:start+' – '+last
})
function result(i:Item){
 const notes:string[]=[]
 if(i.recorded_by_self)notes.push(tr('本人补录 · 未经评审','Self-recorded · Not reviewed')+' '+fmtDate(i.completed_at))
 else if(i.status==='accepted')notes.push(i.accepted_at?tr('验收通过','Accepted')+' '+fmtDate(i.accepted_at).slice(0,10):tr('已验收','Accepted'))
 else if(i.status==='pending_review')notes.push(tr('已送验，等待验收','Submitted for review'))
 else if(i.status==='in_progress'&&i.progress!=null)notes.push(tr('已完成 ','Progress ')+i.progress+'%')
 else if(i.status==='in_progress')notes.push(tr('进行中，进度比例未记录','In progress, percentage not recorded'))
 else if(i.status==='unknown')notes.push(tr('缺少记录，请核对期末状态','Not enough records to verify the closing status'))
 else notes.push(label(i.status))
 if(i.risk&&i.risk!==i.status)notes.push(i.blocked_reason||label(i.risk))
 if(i.due_date&&i.status!=='accepted')notes.push(tr('截止 ','Due ')+i.due_date)
 // 送验次数可在原始记录核对。只展示报告期内结论，避免已验收和待验收并排出现。
 const commits=i.evidence.filter(e=>e.kind==='git').length
 if(commits&&i.status!=='accepted')notes.push(commits+tr(' 次代码提交',commits===1?' commit':' commits'))
 const lastCI=i.evidence.filter(e=>e.kind==='ci'&&e.outcome).sort((a,b)=>Date.parse(b.at)-Date.parse(a.at))[0]
 if(lastCI&&i.status!=='accepted')notes.push(tr('最近一次自动检查','Latest check ')+label(lastCI.outcome!))
 if(i.status!=='accepted'&&i.status!=='unknown'){
  if(i.next_step==='unblock')notes.push(tr('协调解决阻塞','Resolve the blocker'))
  else if(i.next_step==='resume')notes.push(tr('确认何时恢复','Agree on a restart date'))
  else if(i.risk==='overdue'&&i.status!=='pending_review')notes.push(tr('跟进交付时间','Check the delivery date'))
  else if(i.status==='todo')notes.push(tr('安排开始时间','Set a start date'))
  else if(i.missing&&!i.risk)notes.push(tr('本期暂无工作记录','No recorded activity this period'))
 }
 return notes.join(' · ')
}
</script>
<template>
 <section class="work-brief">
  <header>
   <strong>{{reportHeading}}</strong>
   <span>{{range}}</span>
   <small v-if="archived">{{tr('历史版本','Saved version')}}</small>
  </header>
  <p v-if="!brief.items.length">{{tr('这段时间没有可以汇报的任务。可切换项目或日期。','No tasks to report. Try another project or date.')}}</p>
  <template v-else>
   <section v-for="group in groups" :key="group.title" class="brief-section">
    <h3>{{group.title}} <small>{{group.rows.length}}</small></h3>
    <div v-for="i in group.rows" :key="i.task_id" class="brief-item">
     <router-link :to="'/tasks/'+encodeURIComponent(i.task_id)">{{i.title}}</router-link>
     <span>{{result(i)}}</span>
    </div>
   </section>
   <details class="sources">
    <summary>{{tr('查看任务编号和原始记录','View task numbers and sources')}}</summary>
    <article v-for="i in brief.items" :key="i.task_id">
     <strong>{{i.number}} · {{i.title}}</strong>
     <p v-for="e in i.evidence" :key="e.id">{{fmtDate(e.at)}} · {{label(e.kind)}} {{e.version!=null?'v'+e.version:''}} {{e.outcome?label(e.outcome):''}} {{e.source?label(e.source):''}}
      <a v-if="e.ref&&evidenceUrl(e.ref)" :href="evidenceUrl(e.ref)" target="_blank" rel="noopener noreferrer">{{e.ref}}</a>
      <code v-else>{{e.ref||e.id}}</code>
     </p>
     <p v-if="i.accepted_at">{{tr('验收通过','Accepted')}} · {{fmtDate(i.accepted_at)}}</p>
     <p v-if="i.recorded_by_self">{{tr('登记时间','Recorded on')}} · {{fmtDate(i.recorded_at)}}</p>
    </article>
   </details>
  </template>
 </section>
</template>
<style scoped>
.work-brief{color:var(--ink);max-width:960px;margin-top:15px}
.work-brief header{display:flex;align-items:baseline;flex-wrap:wrap;gap:6px 14px}
.work-brief header strong{font-size:20px}
.work-brief header span,.brief-item span{color:#50645e;font-size:14px}
.brief-section{padding:12px 0;border-top:1px solid var(--line);margin-top:8px}
.brief-section .brief-item a{font-weight:500;color:var(--ink);text-decoration:none}
.brief-section .brief-item a:hover,.brief-section .brief-item a:focus-visible{color:var(--accent);text-decoration:underline}
.brief-section .brief-item span{font-size:13px}
.brief-section h3 small{font-weight:400;margin-left:5px}
.brief-item{display:grid;grid-template-columns:minmax(0,4fr) minmax(0,5fr);align-items:baseline;gap:3px 16px;padding:6px 0}
.brief-item a,.brief-item span{min-width:0;overflow-wrap:anywhere}
.sources{margin:12px 0}
.sources summary{color:var(--accent);cursor:pointer}
@container(max-width:600px){.brief-item{display:grid;grid-template-columns:minmax(0,1fr)}}
</style>
