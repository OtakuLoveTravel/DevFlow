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
async function render(tab:string,role='member',empty=false,guide=false,scenario=''){
  vi.stubGlobal('navigator',{onLine:true})
  const pinia=createPinia(),store=useWorkspace(pinia)
  store.user={id:'u',name:'Lin',role}
  store.projects=empty?[]:[{id:'p',name:'Test',status:scenario==='paused'?'paused':'active',team_ids:scenario==='noTeam'?[]:['t']}]
  store.teams=[{id:'t',name:'Team'}]
  const row={number:'T-01',title:'Test',project:'P',status:'todo',due_date:'2026-12-10'}
  const component={...PersonalPlan,setup(props:any,context:any){
    const state=(PersonalPlan as any).setup(props,context)
    state.plan.value={day:'2026-12-12',today:'2026-12-12',focus:[],notes:[{id:'n',text:'私事'}],done:[],later:[],
      running:[{...row,id:'a',can_progress:true},{...row,id:'b'}],review:[],
      waiting:[{...row,id:'c',status:'paused'},{...row,id:'d',status:'pending_review'}]}
    if(empty)for(const key of ['notes','running','waiting'])state.plan.value[key]=[]
    if(scenario){
      Object.assign(state.plan.value,{notes:[],running:[],waiting:[]})
      if(scenario==='review')state.plan.value.review=[{...row,id:'rev',status:'pending_review'}]
      if(scenario==='waiting')state.plan.value.waiting=[{...row,id:'blocked',blocked_reason:'等客户提供样表'}]
      if(scenario==='ready')state.plan.value.running=[{...row,id:'free',can_submit_own:true,can_start:true,can_progress:true}]
    }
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

it('第一次进入可直接输入待办，并能分清补录、私人速记和未发布的草稿',async()=>{
  const html=await render('open','member',false,false,'first')
  for(const phrase of ['今天打算做什么','加入我的待办','你执行和验收','仅自己可见','补录已完成','快速建单','草稿'])expect(html).toContain(phrase)
  expect(html).not.toMatch(/当前没有待办|AI 授权|事项分类/)
  locale.value='en-US'
  expect(await render('open','member',false,false,'first')).toContain('Add to my tasks')
})
it('项目条件不满足时展示处理办法，隐藏无效的添加按钮',async()=>{
  for(const [scenario,reason] of [['paused','项目已暂停'],['noTeam','关联团队']] as const){
    const html=await render('open','member',false,false,scenario)
    expect(html).toContain(reason)
    expect(html).toContain('记一件事')
    expect(html).not.toMatch(/>(加入我的待办|添加待办|补录已完成)</)
  }
})
it('没有可执行任务时给出可用的下一步，已有任务时能从计划开始',async()=>{
  expect(await render('open','member',false,false,'review')).toContain('去验收')
  expect(await render('open','member',false,false,'waiting')).toContain('查看等待中的事项')
  const ready=await render('open','member',false,false,'ready')
  expect(ready).toContain('开始做')
  expect(ready).toContain('我已做完')
  expect(ready).not.toContain('今天打算做什么')
})
it('有工作时直接展示清单，速记、快速建单、完成速记和有权限的进展操作不需要先找菜单',async()=>{
  const html=await render('open')
  expect(html).not.toContain('首次使用，选择常做的工作')
  expect(html).toContain('新建草稿')
  expect(html).toMatch(/<button[^>]*>完成<\/button>/)
  expect(html.match(/更新进展/g)).toHaveLength(1)
  expect(await render('open','viewer')).not.toMatch(/更新进展|记一件事|快速建单|新建草稿/)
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
