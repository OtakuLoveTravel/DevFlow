import {createSSRApp} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {createPinia} from 'pinia'
import {afterEach,expect,it,vi} from 'vitest'
import ElementPlus,{ID_INJECTION_KEY,ZINDEX_INJECTION_KEY} from 'element-plus'
import {locale} from '../src/i18n'
import {useWorkspace} from '../src/stores/workspace'
import PersonalPlan from '../src/components/PersonalPlan.vue'

vi.mock('vue-router',()=>({useRoute:()=>({query:{}}),useRouter:()=>({})}))
afterEach(()=>{locale.value='zh-CN';vi.unstubAllGlobals()})
async function render(tab:string,role='member',empty=false,guide=false){
  vi.stubGlobal('navigator',{onLine:true})
  const pinia=createPinia(),store=useWorkspace(pinia)
  store.user={id:'u',name:'Lin',role}
  store.projects=empty?[]:[{id:'p',name:'Test',status:'active'}]
  const row={number:'T-01',title:'Test',project:'P',status:'todo',due_date:'2026-12-10'}
  const component={...PersonalPlan,setup(props:any,context:any){
    const state=(PersonalPlan as any).setup(props,context)
    state.plan.value={day:'2026-12-12',today:'2026-12-12',focus:[],notes:[{id:'n',text:'私事'}],done:[],later:[],
      running:[{...row,id:'a',can_progress:true},{...row,id:'b'}],review:[],
      waiting:[{...row,id:'c',status:'paused'},{...row,id:'d',status:'pending_review'}]}
    if(empty)for(const key of ['notes','running','waiting'])state.plan.value[key]=[]
    if(guide)state.extra.value='entry'
    state.day.value=state.plan.value.day
    state.tab.value=tab
    return state
  }}
  const app=createSSRApp(component).use(pinia).use(ElementPlus)
  app.provide(ID_INJECTION_KEY,{prefix:1,current:0})
  app.provide(ZINDEX_INJECTION_KEY,{current:0})
  return renderToString(app)
}

it('有工作时直接展示清单，速记、快速建单、完成速记和有权限的进展操作不需要先找菜单',async()=>{
  const html=await render('open')
  expect(html).not.toContain('首次使用，选择常做的工作')
  expect(html).toContain('快速建单')
  expect(html).toMatch(/<button[^>]*>完成<\/button>/)
  expect(html.match(/更新进展/g)).toHaveLength(1)
  expect(await render('open','viewer')).not.toMatch(/更新进展|记一件事|快速建单/)
})
it('等待清单区分暂停与已送验，不把暂停当成逾期',async()=>{
  for(const l of ['zh-CN','en-US'] as const){
    locale.value=l
    const html=await render('waiting')
    expect(html).toContain(l==='zh-CN'?'已暂停':'Paused')
    expect(html).toContain(l==='zh-CN'?'等待验收':'Awaiting review')
    expect(html.match(/逾期|Overdue/g)).toHaveLength(1)
  }
})

it('空账号能记事，不显示无法保存的建单按钮、引导和全零标签',async()=>{
  const html=await render('open','member',true)
  expect(html).toContain('记一件事')
  expect(html).toContain('联系项目负责人')
  expect(html).not.toMatch(/快速建单|首次使用，选择|事项分类/)
})

it('使用引导按需打开，能直接关闭并留在今日计划',async()=>{
  const html=await render('open','member',false,true)
  expect(html).toContain('记住并打开')
  expect(html).toContain('关闭')
  expect(html).not.toMatch(/首次使用|跳过并回首页/)
  for(const role of ['member','viewer']){
    expect(await render('open',role,true,true)).not.toContain('记住并打开')
  }
})
