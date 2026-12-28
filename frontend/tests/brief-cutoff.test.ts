import {afterEach,expect,it,vi} from 'vitest'
import {createSSRApp,defineComponent,h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {locale} from '../src/i18n'
import {api} from '../src/api/client'
import ActivityTimeline from '../src/components/ActivityTimeline.vue'
import WorkBrief from '../src/components/WorkBrief04.vue'

vi.mock('../src/api/client',()=>({api:vi.fn()}))
afterEach(()=>{locale.value='zh-CN';vi.resetAllMocks()})

it.each(['zh-CN','en-US'] as const)('补录在实际完成的周期显示，不冒充验收 %s',async lang=>{
 locale.value=lang
 const item={task_id:'1',title:'逐列核对清单',number:'DF-1',status:'accepted',progress:100,
   recorded_by_self:true,completed_at:'2026-12-20',recorded_at:'2026-12-21T06:00:00Z',
   accepted_at:'',risk:'',next_step:'done',evidence:[],missing:false}
 const app=createSSRApp(WorkBrief,{archived:false,brief:{start:'2026-12-20',end_exclusive:'2026-12-21',
   team:false,cadence:'day',standup:{recorded:['DF-1']},items:[item]}})
 app.component('RouterLink',defineComponent({setup(_, {slots}){return ()=>h('a',slots.default?.())}}))
 const html=await renderToString(app)
 expect(html).toContain(lang==='zh-CN'?'当天完成':'Completed that day')
 expect(html).toContain(lang==='zh-CN'?'本人补录':'Self-recorded')
 expect(html).toContain('2026-12-21')
 expect(html).not.toMatch(/已验收|验收通过|Accepted/)
})

it.each(['zh-CN','en-US'] as const)('手填记录只需凭证，提交仍需哈希 %s', async lang=>{
 locale.value=lang
 const mock=vi.mocked(api).mockResolvedValue({})
 const data={manage:false,writable:true,sources:[],tasks:[],items:[{source:'manual',kind:'document',event_id:'manual:internal-key',
   occurred_at:'2021-01-01T00:00:00Z',task_id:null,history:[],evidence_ref:'document-1',version:1,editable:false,automated:false,id:'123',number:null}]}
 let state:any
 const app=createSSRApp({...ActivityTimeline,setup(props:any,context:any){
  state=(ActivityTimeline as any).setup(props,context)
  return state
 }},{base:'/test',data})
 const html=await renderToString(app)
 expect(html).not.toContain('internal-key')
 expect(html).toContain('document-1')
 expect(html).not.toContain(lang==='zh-CN'?'事件编号':'Event ID')
 expect(html).toContain(lang==='zh-CN'?'证据链接或编号':'Evidence URL or ID')
 state.proof.value='doc-42'
 state.add()
 await vi.waitFor(()=>expect(state.busy.value).toBe(false))
 expect(mock.mock.calls[0][2]).toMatchObject({kind:'document',source:'manual',evidence_ref:'doc-42'})
 expect(mock.mock.calls[0][2]).not.toHaveProperty('event_id')
 state.kind.value='git'
 state.event.value='1'.repeat(40)
 state.proof.value='commit-1'
 state.add()
 expect(mock.mock.calls[1][2]).toMatchObject({kind:'git',event_id:'1'.repeat(40)})
})

it.each(['zh-CN','en-US'] as const)('旧进度缺失时不填百分比，状态缺失时单列核对 %s',async lang=>{
 locale.value=lang
 const items=['in_progress','unknown'].map((status,i)=>({task_id:String(i),number:'DF-'+i,title:'Task '+i,status,
   progress:null,accepted_at:'',risk:'',next_step:i?'verify':'continue',missing:false,evidence:[]}))
 const app=createSSRApp(WorkBrief,{brief:{team:false,cadence:'week',items,standup:{},start:'2021-01-25',end_exclusive:'2021-02-01'},archived:false})
 app.component('RouterLink',defineComponent({setup(_, {slots}){return ()=>h('a',slots.default?.())}}))
 const html=await renderToString(app)
 expect(html).toContain(lang==='zh-CN'?'待核对':'Needs verification')
 expect(html).toContain(lang==='zh-CN'?'进度比例未记录':'percentage not recorded')
 expect(html).not.toMatch(/unknown|\d+%/)
})
