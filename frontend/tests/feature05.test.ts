import { expect,it } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { locale } from '../src/i18n'
import Feature05 from '../src/components/Feature05.vue'
import HandoffPanel from '../src/components/HandoffPanel.vue'
import { actions,inputStatus } from '../src/execution05'

it('stale ready transfers require manual review or termination',()=>{
  const view={own:true,manager:false,pending_handoff:{state:'ready',version:4,id:'h'},
    status:{phase:'in_progress',version:5},frozen:true,handoff:{snapshot:{handoff_id:'h'}}}
  expect(actions(view)).toEqual(expect.arrayContaining(['abort_handoff','recover']))
  expect(actions(view)).not.toContain('dispatch')
  expect(actions({...view,own:false,manager:true,can_plan:true})).toEqual(expect.arrayContaining(['abort_handoff']))
  expect(actions({...view,own:false})).toEqual([])
  view.status.version=4
  expect(actions(view)).not.toContain('recover')
})

it('bilingual entry and escaped evidence',async()=>{
  for (const language of ['zh-CN','en-US'] as const) {
    locale.value=language
    const page=await renderToString(createSSRApp(Feature05))
    expect(page).toContain(language==='zh-CN'?'任务执行与设备交接':'Task execution and device handoffs')
    const handoff={snapshot:{handoff_id:'h',state:'ready',version:4,created_at:'',evidence:{goal:'<script>'}},blockers:['version_changed']}
    const html=await renderToString(createSSRApp(HandoffPanel,{handoff}))
    expect(html).toContain(language==='zh-CN'?'版本已变':'Version changed')
    expect(html).toContain('&lt;script&gt;')
  }
})

it('stop and retry controls follow the acknowledged failure policy',()=>{
  const v={own:false,manager:true,can_plan:true,child:true,status:{phase:'in_progress',policy:{route:'retry',stop_requested:true,acknowledged:false}}}
  expect(actions(v)).toContain('verify_stop')
  expect(actions(v)).not.toContain('flow_retry')
  v.status.policy={route:'retry',stop_requested:false,acknowledged:true}
  expect(actions(v)).toContain('flow_retry')
  v.status.policy.route='manual'
  expect(actions(v)).toContain('flow_reset')
  expect(actions(v)).not.toContain('flow_retry')
  v.status.policy.route='return'
  expect(actions(v)).toContain('flow_return')
})

it('explains missing inputs and empty any joins',()=>{
  locale.value='zh-CN'
  const states=[{node_id:'a',number:'TC-1',title:'接口'},{node_id:'b',number:'TC-2',title:'页面'}]
  const line=inputStatus({received:['a'],missing:['b'],join:'all'},states)
  expect(line).toContain('已收 1 · TC-1 接口')
  expect(line).toContain('待验收或复核 TC-2 页面')
  expect(inputStatus({received:[],missing:[],join:'any'},states)).toContain('需人工协调')
})

it.each([['received',false],['ready',true]] as const)('历史交接在接收或验收后不再显示版本阻塞 %s',async(state,accepted)=>{
 const handoff={snapshot:{handoff_id:'h',state,version:2,created_at:'',evidence:{goal:'Keep history'}},blockers:['version_changed','already_received']}
 const html=await renderToString(createSSRApp(HandoffPanel,{accepted,handoff}))
 expect(html).toContain('Keep history')
 expect(html).not.toMatch(/Version changed|版本已变|already_received|已被接收|Already received/)
})

import {taskPage,stepName} from '../src/execution05'
it('任务分页限制单页长度，过滤后不会留在越界的空页',()=>{
 const rows=Array.from({length:17},(_,i)=>i)
 expect(taskPage(rows,1).rows).toHaveLength(7)
 expect(taskPage(rows,4)).toEqual({index:3,pages:3,rows:[14,15,16]})
 expect(taskPage([],3)).toEqual({index:1,pages:1,rows:[]})
})
it('任务步骤名称采用当前语言，未识别的键不假设具体含义',()=>{
 locale.value='zh-CN'
 expect(stepName('claim-and-expiry')).toBe('核验并发领取与授权到期')
 expect(stepName('verify-baseline')).toBe('核验基线')
 expect(stepName('other')).toBe('执行步骤')
 locale.value='en-US'
 expect(stepName('round-trip')).toContain('regression')
 expect(stepName('verify-regression')).toBe('Regression checks')
 locale.value='zh-CN'
})

it('交接历史可查，公开证据保留原文且转义',async()=>{
 locale.value='zh-CN'
 const snapshot={handoff_id:'h',state:'received',version:4,created_at:'2026-12-01T01:00:00Z',evidence:{goal:'<prior>'}}
 const html=await renderToString(createSSRApp(HandoffPanel,{handoff:{snapshot,blockers:[],history:[{...snapshot,handoff_id:'b',version:3}]}}))
 expect(html).toContain('以往交接')
 expect(html).toContain('v3')
 expect(html).toContain('&lt;prior&gt;')
})

import ExecutionProgress05 from '../src/components/ExecutionProgress05.vue'
import { progressRows } from '../src/execution05'
const progress={assignee:'u1',reviewer:'u2',names:{u1:'成员甲',u2:'验收乙',u3:'提交丙'},
  transfers:[{by:'u1',action:'receive_handoff',at:'2026-12-11T10:00:00Z'}],
  delivery:{author:'u3',summary:'交付 <script> 内容',at:'2026-12-11T11:00:00Z',
    review:{by:'u2',at:'2026-12-11T12:00:00Z',result:'accept'}}}
it('已验收显示实际提交人、验收人与接手人，不把负责人当提交人',async()=>{
  locale.value='zh-CN'
  const view={progress,status:{phase:'accepted',sessions:[],version:6,delivery:{version:1}}}
  const html=await renderToString(createSSRApp(ExecutionProgress05,{view,task:{}}))
  expect(html).toMatch(/执行人.*成员甲.*交付成果.*提交丙.*交付 &lt;script&gt; 内容.*验收通过.*验收乙.*最近交接.*成员甲.*已接手/s)
  expect(html).not.toMatch(/下一步|版本|v6|v1|租约|u[123]/)
  expect(actions({...view,manager:true,approver:'u1'})).not.toContain('return_accepted')
  expect(actions({...view,manager:true,approver:'u2'})).toContain('return_accepted')
})
it('待验收显示下一位验收人，无会话时不声称正在执行',async()=>{
  locale.value='en-US'
  const view={progress:{...progress,delivery:null},status:{phase:'pending_review',sessions:[]}}
  const html=await renderToString(createSSRApp(ExecutionProgress05,{view,task:{}}))
  expect(html).toContain('Awaiting review · 验收乙')
  view.status.phase='in_progress'
  const working=await renderToString(createSSRApp(ExecutionProgress05,{view,task:{}}))
  expect(working).toContain('No current step activity reported')
  locale.value='zh-CN'
})
it('执行经过按上报顺序穿插接收记录，不修改原始数据',()=>{
  const sessions=[{cursor:2,received_at:'2026-12-11T11:01:00Z'},{cursor:1,received_at:'2026-12-11T09:00:00Z'}]
  expect(progressRows({progress,status:{sessions}}).map(r=>r.key)).toEqual(['s1','t0','s2'])
  expect(sessions[0]?.cursor).toBe(2)
})
it('前置任务等待验收时提示实际验收人，不误报主任务可以开始',async()=>{
  locale.value='zh-CN'
  const view={progress:{...progress,delivery:null},members:[{id:'r',name:'前置验收人'}],
    flow:{nodes:[{id:'root',ready:false},{id:'child',status:'pending_review',ready:true,reviewer_id:'r'}]},
    status:{phase:'todo',sessions:[]}}
  const html=await renderToString(createSSRApp(ExecutionProgress05,{view,task:{id:'root'}}))
  expect(html).toContain('等待前置任务 · 前置验收人')
  expect(html).not.toContain('开始处理')
})
