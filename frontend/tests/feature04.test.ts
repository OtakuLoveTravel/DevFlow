import {describe,it,expect} from 'vitest'
import {createSSRApp,h} from 'vue'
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
