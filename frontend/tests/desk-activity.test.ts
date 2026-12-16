import {afterEach,it,expect} from 'vitest'
import {createSSRApp,h,createRenderer,nextTick,ssrContextKey} from 'vue'
import {renderToString} from 'vue/server-renderer'
import DeskActivity from '../src/components/DeskActivity.vue'
import {locale} from '../src/i18n'

const at='2026-12-16T05:00:00Z',actor_id='u'
const desk={id:actor_id,name:'李青',complete:true,current:null,queue:[],waiting:[]}
const signal={client:'codex',session_alias:'session-opaque',step_id:'round-trip',attempt_id:'internal-id-opaque',
 current:true,occurred_at:at,received_at:at,device_last_seen_at:at,state:'succeeded',summary:'回归通过'}
const steps=[
 {id:'a',action:'publish',actor_id,source:'member',at},
 {id:'s',action:'session_signal',actor_id,source:'agent',at,signal},
 {id:'b',action:'accept',actor_id,source:'member',at,delivery_version:1}
]
const task={id:'one',number:'TC-1',title:'交接测试',assignee_id:'u',steps,updated_at:at,status:'accepted',next_actions:[],
 sessions:[{...signal,step_id:'claim-and-expiry'},signal],deliveries:[]}
const props:any={snapshot:{nodes:[task],desks:[desk],edges:[]},desk,initial:'one',linked:true}
afterEach(()=>locale.value='zh-CN')
const render=(tab:string)=>renderToString(createSSRApp({render:()=>h(DeskActivity,{...props,tab})}))
it('同一会话的两项工作使用同一个编号，技术标识仅放在展开明细中',async()=>{
 const html=await render('会话与尝试')
 expect(html).toContain('会话与尝试 · 1')
 expect(html).toContain('<details')
 const plain=html.replace(/<details[\s\S]*?<\/details>/g,'')
 expect(plain).not.toContain('opaque')
 expect(plain).toContain('Codex')
 expect(plain).toContain('回归通过')
 expect(plain).not.toContain('设备心跳')
 expect(plain).not.toContain('会话 2')
 expect(html).toContain('internal-id-opaque')
})
it('初始首先显示最近的验收，历史仍可核对，英文界面不显示生硬的会话代号',async()=>{
 const html=await render('步骤回放')
 expect(html.indexOf('验收通过')).toBeGreaterThan(0)
 expect(html.indexOf('验收通过')).toBeLessThan(html.indexOf('分派'))
 expect(html).not.toContain('session-opaque')
 locale.value='en-US'
 const en=await render('步骤回放')
 expect(en).toContain('Session 1')
 expect(en).not.toContain('会话 1')
})
it('上一步从最新退一格，最后一条不再允许前进，回到最新清除历史定位',async()=>{
 const renderer=createRenderer<any,any>({createElement:()=>({}),createText:()=>({}),createComment:()=>({}),
  insert(){},setText(){},setElementText(){},remove(){},patchProp(){},parentNode:()=>null,nextSibling:()=>null})
 const app=renderer.createApp({...DeskActivity,render:()=>h('div')},props)
 app.provide(ssrContextKey,{modules:new Set()})
 const vm:any=app.mount({})
 const state=vm.$.setupState
 expect(state.cursor).toBe(2)
 state.jump(state.cursor-1)
 await nextTick()
 expect(state.selected.id).toBe('s')
 state.jump(-1)
 expect(state.selected.id).toBe('s')
 state.jump(2)
 expect(state.cursor).toBe(2)
 state.point=''
 expect(state.cursor).toBe(2)
 expect(state.selected).toBeUndefined()
 app.unmount()
})
