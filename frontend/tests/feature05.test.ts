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
