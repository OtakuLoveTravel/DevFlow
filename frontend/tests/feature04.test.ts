import {describe,it,expect} from 'vitest'
import {createSSRApp,h,defineComponent} from 'vue'
import {renderToString} from 'vue/server-renderer'
import Feature04 from '../src/components/Feature04.vue'
import ActivityTimeline from '../src/components/ActivityTimeline.vue'
import {locale} from '../src/i18n'
import {display,evidenceUrl,kinds,label,type Timeline} from '../src/feature04'

describe('开发活动和报告',()=>{
 it('周日 UTC 跨至北京时间周一',()=>{
  expect(display('2026-12-13T16:00:00Z')).toBe('2026-12-14 00:00')
  expect(display('2026-12-13')).toBe('2026-12-13')
 })
 it('受控链接',()=>{
  for(const link of ['javascript:alert(1)','file:///data','https://a:b@demo.local','https://demo.local/?token=secret'])
   expect(evidenceUrl(link)).toBe('')
  expect(evidenceUrl('https://demo.local/repo')).toBe('https://demo.local/repo')
 })
 it('无参数挂载和切换双语',async()=>{
  for(const lang of ['zh-CN','en-US'] as const){
   locale.value=lang
   const html=await renderToString(createSSRApp(Feature04))
   expect(html).toContain(lang==='zh-CN'?'风险简报':'Risks')
   for(const kind of kinds) expect(label(kind)).not.toBe(kind)
  }
  locale.value='zh-CN'
 })
 it('只读隐藏写入，待确认记录转义展示',async()=>{
  const data:Timeline={tasks:[],manage:false,writable:false,sources:[],items:[{id:'a',kind:'git',source:'manual',
   editable:false,automated:false,task_id:null,number:null,occurred_at:'2026-12-13T16:00:00Z',
   event_id:'1',version:1,evidence_ref:'<script>',history:[]}]}
  const app=createSSRApp({render:()=>h(ActivityTimeline,{base:'/test',data})})
  app.component('RouterLink',{template:'<span/>'})
  const html=await renderToString(app)
  expect(html).toContain('待确认')
  expect(html).toContain('&lt;script&gt;')
  expect(html).not.toContain('<form')
 })
})

it.each(['zh-CN','en-US'] as const)('报告按结果分段，详情默认收起 %s',async lang=>{
 const {default:WorkBrief04}=await import('../src/components/WorkBrief04.vue')
 locale.value=lang
 try{
  const items=['accepted','in_progress','todo','pending_review'].map((status,index)=>({
    task_id:String(index),number:'DF-'+index,title:'Title '+index,status,progress:45,
    accepted_at:index===0?'2026-12-15T07:00:00Z':'',risk:index===2?'blocked':'',
    next_step:index===2?'unblock':'',missing:false,evidence:index===0?[{kind:'submit',id:'example',version:1,at:'2026-12-15T01:00:00Z'}]:[],blocked_reason:index===2?'Waiting for files':''
  }))
  const brief={team:false,cadence:'week',items,standup:{},start:'2026-12-14',end_exclusive:'2026-12-21'}
  const app=createSSRApp(WorkBrief04,{brief,archived:false})
  app.component('RouterLink',defineComponent({setup(_, {slots}){return ()=>h('a',slots.default?.())}}))
  const html=await renderToString(app)
  const main=html.split('<details')[0]
  expect(main).toContain('2026-12-20')
  expect(main).toContain(lang==='zh-CN'?'本周完成':'Completed this week')
  expect(main).toContain(lang==='zh-CN'?'需要帮助':'Needs help')
  expect(main).toContain('Waiting for files')
  expect(main).toContain('45%')
  expect(main).toContain(lang==='zh-CN'?'已送验，等待验收':'Submitted for review')
  expect(main.match(/Title \d/g)).toHaveLength(4)
  expect(main).not.toContain('DF-')
  expect(main).not.toContain('v1')
  expect(html.split('<details').slice(1).join()).toContain('v1')
  expect(main).not.toContain(lang==='zh-CN'?'接下来要做':'Up next')
  expect(main).toContain(lang==='zh-CN'?'协调解决阻塞':'Resolve the blocker')
  expect(html).not.toMatch(/<details[^>]* open/)
  if(lang==='en-US')expect(html).not.toMatch(/[一-龥]/)
 }finally{locale.value='zh-CN'}
})
