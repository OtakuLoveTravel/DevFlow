import {describe,expect,it} from 'vitest'
import {h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import SpecialChecks from '../src/opc/SpecialChecks.vue'
import {locale} from '../src/i18n'
import CheckPassages from '../src/opc/CheckPassages.vue'

const sha='1'.repeat(64)
const items=['批量归档','附件预览'].map((subject,i)=>({
 id:'Z0'+(i+1),subject,action:'比对样件，留存结果。',sources:['M1'],line:'Z0'+(i+1)+' ｜ '+subject+'　比对样件，留存结果。依据 M1。'
}))
const materials=[{name:'登记表.txt',version:1,location:'第2页',id:'m',customer_id:'a',sha256:'2'.repeat(64)}]
const reviews=items.map((c,i)=>({id:c.id,passed:!i,location:i?'检查表缺少 Z02':'段落 12',sha256:sha}))
const draw=(props:Record<string,unknown>)=>renderToString(h(SpecialChecks,{items,...props}))

describe('个人工作台专项核查',()=>{
 it('旧计划不显示虚构的专项或空统计',async()=>{
  expect(await draw({items:undefined})).not.toContain('客户专项核查')
  expect(await draw({items:[]})).not.toContain('0 / 0')
 })
 it('计划显示两个动作与来源，文档员可一次取用原文',async()=>{
  const html=await draw({materials})
  expect(html).toContain('客户专项核查')
  expect(html).toContain('M1')
  expect(html).toContain('登记表.txt')
  expect(html).toContain('第2页')
  expect(html).not.toContain('已通过')
  const edit=await draw({write:true})
  expect(edit).toContain('readonly')
  expect(edit).toContain(items.map(c=>'□    '+c.line).join('\n'))
 })
 it('按编号关联结果，拒绝重复、旧版或缺项证据',async()=>{
  const html=await draw({reviews:[...reviews].reverse(),sha})
  expect(html).toContain('1 / 2')
  expect(html).toContain('段落 12')
  expect(html).toContain('检查表缺少 Z02')
  expect(html).toContain('未通过')
  for(const stale of [[reviews[0],reviews[0]],[{...reviews[0],sha256:'0'.repeat(64)}],[]]){
   const body=await draw({reviews:stale,sha})
   expect(body).toContain('0 / 2')
   expect(body).not.toContain('段落 12')
   expect(body).toContain('待核对')
  }
 })
 it('英语界面保留原始资料名与复核位置',async()=>{
  try{
   locale.value='en-US'
   const html=await draw({materials,reviews,sha})
   expect(html).toContain('Customer checks')
   expect(html).toContain('登记表.txt')
   expect(html).toContain('段落 12')
  }finally{locale.value='zh-CN'}
 })
})

describe('总经理语义证据',()=>{
 const analysis={rule_count:1,withheld:2,review:['M2.3'],excluded:['M1.4'],background:['M1.3'],evidence:[
  {id:'Z01',ref:'M1.1',kind:'归档',topic:'批量归档'},
  {id:'Z02',ref:'M1.2',kind:'预览',topic:'附件'},
  {id:'Z02',ref:'M2.1',kind:'预览',topic:'附件'},
 ]}
 it('区分规则底稿与模型补充，同一项归集多份来源',async()=>{
  const html=await draw({analysis,materials})
  for(const s of ['本地规则','语义补充','M1.1','M1.2','M2.1','待本人判断','M2.3','已排除','M1.4','未传入模型 2 段'])expect(html).toContain(s)
  expect(html).not.toContain('已通过')
  expect(await draw({materials})).not.toContain('语义补充')
 })
 it('把核查项、背景、排除和待判断标在各自的原话旁',async()=>{
  const fragments={'M1.1':'归档','M1.2':'预览时缺页','M1.3':'会后收集','M1.4':'不查','M2.1':'附件缺页','M2.3':'还有一个待定'}
  const props={fragments,lines:{'M1.2':23,'M2.3':30}}
  const before=await renderToString(h(CheckPassages,props))
  expect(before).toContain('第23行')
  expect(before).not.toContain('Z02')
  const after=await renderToString(h(CheckPassages,{...props,analysis}))
  for(const s of ['Z02 · 预览','待本人判断','已排除','背景说明','第30行','只看待判断'])expect(after).toContain(s)
  expect(after.split('Z02 · 预览')).toHaveLength(3)
 })
 it('分开显示表名和问题的原文行号，同一标题只标注一次',async()=>{
  const joined={...analysis,lines:{'M1.1':2,'M1.2':3,'M1.3':4},background:['M1.1'],evidence:[
   {id:'Z02',ref:'M1.2',topic_ref:'M1.1',topic:'发货明细表',kind:'导出'},
   {id:'Z02',ref:'M1.3',topic_ref:'M1.1',topic:'发货明细表',kind:'导出'},
  ]}
  const html=await draw({analysis:joined,materials})
  for(const s of ['名称 M1.1 第2行','问题 M1.2 第3行','问题 M1.3 第4行'])expect(html).toContain(s)
  const fragments={'M1.1':'发货明细表','M1.2':'另存后缺了两列','M1.3':'请查一下导出'}
  const marked=await renderToString(h(CheckPassages,{fragments,analysis:joined,lines:joined.lines}))
  expect(marked.split('Z02 · 业务名称')).toHaveLength(2)
  expect(marked.split('Z02 · 导出')).toHaveLength(3)
  expect(marked).not.toContain('背景说明')
 })
 it('未识别新项目时单列待核实片段，不暗示已完成核查',async()=>{
  const html=await draw({items:[],analysis:{...analysis,rule_count:0,evidence:[]}})
  expect(html).toContain('M2.3')
  expect(html).not.toContain('已通过')
  expect(html).not.toContain('0 / 0')
 })
})
