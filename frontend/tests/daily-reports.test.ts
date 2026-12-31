import {afterEach, describe, expect, it, vi} from 'vitest'
import {createRenderer, h, nextTick, ssrContextKey} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import ReportsPanel from '../src/components/ReportsPanel.vue'
import ReportWeekDetails from '../src/components/ReportWeekDetails.vue'
import PersonalReports from '../src/components/PersonalReports.vue'

vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn(),warning:vi.fn()}}))
type Node = { children:Node[], parent?:Node }
const renderer=createRenderer<Node,Node>({
 createElement:()=>({children:[]}),createText:()=>({children:[]}),createComment:()=>({children:[]}),
 setText:()=>{},setElementText:()=>{},parentNode:n=>n.parent||null,nextSibling:()=>null,
 insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{},patchProp:()=>{}
})
const response=(value:any)=>new Response(JSON.stringify(value))
const flush=async()=>{await nextTick();for(let i=0;i<22;i++)await Promise.resolve();await nextTick()}
function mount(component:any,role='manager',props:Record<string,any>={}){
 vi.stubGlobal('fetch',vi.fn(async (url,init)=>{
  const path=String(url)
  if(path.endsWith('/options'))return response({personal_team_ids:['t','other'],team_ids:role==='member'?[]:['t']})
  if(path.includes('/history')||path.endsWith('/report-subscriptions'))return response([])
  if(path.endsWith('/autosave')){
   const body=JSON.parse(String(init?.body))
   return response({...body,snapshot:true,snapshot_id:'auto',revision:1,can_generate:true,
    can_export:body.cadence!==undefined,stage:{},subscription:null})
  }
  const query=new URL(path,'http://local').searchParams
  return response({report_type:query.get('report_type'),snapshot:false,can_generate:true,stage:{}})
 }))
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'u',name:'成员甲',role,email:'me@example.org',email_verified:true}
 store.teams=[{id:'t',name:'团队甲'},{id:'other',name:'团队乙'}].map(team=>({...team,manager_id:'u',members:[{user_id:'u',role:'manager'},{user_id:'v'}]}))
 store.users=[store.user,{id:'v',name:'成员乙'}]
 const app=renderer.createApp({...component,render:()=>h('div')},props)
 app.provide(ssrContextKey,{modules:new Set()})
 app.use(pinia);app.directive('loading',{});app.mount({children:[]})
 return {state:(app as any)._instance.setupState,app,store}
}
const posts=()=>vi.mocked(fetch).mock.calls.filter(([,opts])=>opts?.method==='POST')
afterEach(()=>vi.unstubAllGlobals())
describe('个人与团队阶段报告',()=>{
 it('同一成员权限变化后隔离团队筛选并丢弃旧请求和历史明细',async()=>{
  vi.stubGlobal('sessionStorage',{getItem:vi.fn(),setItem:vi.fn()})
  const {state,app,store}=mount(ReportsPanel)
  store.user!.team_scope_version='v1'
  await flush()
  state.saveFilters()
  expect(sessionStorage.setItem).toHaveBeenCalledWith('devflow.reports.team.u.v1',expect.any(String))
  state.report={title:'旧明细'}
  state.history=[{snapshot_id:'旧版本'}]
  state.historyDialog=true
  store.user!.team_scope_version='v2'
  expect(state.report).toBeNull()
  expect(state.history).toEqual([])
  expect(state.historyDialog).toBe(false)
  await flush()
  let resolveOld!:(value:Response)=>void
  vi.mocked(fetch).mockImplementationOnce(()=>new Promise<Response>(resolve=>{resolveOld=resolve}))
  const oldRead=state.loadReport()
  await nextTick()
  store.user!.team_scope_version='v3'
  await flush()
  resolveOld(response({snapshot_id:'旧资料'}))
  await oldRead
  expect(state.report?.snapshot_id).not.toBe('旧资料')
  state.saveFilters()
  expect(sessionStorage.setItem).toHaveBeenLastCalledWith('devflow.reports.team.u.v3',expect.any(String))
  expect(JSON.stringify(vi.mocked(sessionStorage.setItem).mock.calls)).not.toContain('旧资料')
  app.unmount()
 })
 it('按北京时间自然周定位，跨年周的周日和周一分别归属正确',async()=>{
  const {state,app}=mount(ReportsPanel)
  state.date='2027-01-03';await flush()
  expect(state.params().date).toBe('2026-12-28')
  expect(state.dateFormat).toContain('2027.01.03')
  state.narrow=true
  expect(state.dateFormat).toBe('YYYY.M.D[–2027.1.3]')
  state.shiftPeriod(1);await flush()
  expect(state.params().date).toBe('2027-01-04')
  state.date='2027-01-02';await flush()
  expect(state.params().date).toBe('2026-12-28')
  app.unmount()
 })
 it.each([['personal','u','docx'],['weekly','','xlsx']])('周报明细 %s 按正在阅读的版本下载',async(path,userId,format)=>{
  const {state,app}=mount(ReportWeekDetails,'manager',{teamId:'t',week:'2026-12-07',userId,snapshotId:'first'})
  await flush()
  expect(String(vi.mocked(fetch).mock.calls[0][0])).toContain('snapshot_id=first')
  state.details={snapshot:true,snapshot_id:'first'}
  vi.mocked(fetch).mockResolvedValueOnce(new Response('{}',{status:422}))
  await state.exportDetails(format)
  const url=new URL(String(vi.mocked(fetch).mock.calls.at(-1)![0]),'http://local')
  expect(url.pathname).toBe('/api/v1/reports/'+path+'/export')
  expect(url.searchParams.get('snapshot_id')).toBe('first')
  expect(url.searchParams.get('format')).toBe(format)
  state.details={snapshot:true,snapshot_id:'other'}
  await state.exportDetails(format)
  expect(fetch).toHaveBeenCalledTimes(2)
  app.unmount()
 })
 it('初始展示本人周报，按月跨年及闰日切换，切回周报保留原周期',async()=>{
  const {state,app}=mount(ReportsPanel)
  await flush()
  expect(state.tab).toBe('weekly')
  expect(posts().map(([url])=>url)).toEqual(['/api/v1/reports/stage/autosave'])
  expect(JSON.parse(String(posts()[0][1]?.body))).toEqual(state.params())
  expect(state.autoSaved).toBe(true)
  expect(state.canExport).toBe(true)
  expect(state.params()).toMatchObject({report_type:'personal',user_id:'u',cadence:'weekly'})
  const previous=state.date
  state.tab='monthly';state.date='2024-02-29';await flush()
  expect(state.params()).toMatchObject({date:'2024-02-01',cadence:'monthly'})
  state.shiftPeriod(-2);await flush()
  expect(state.date).toBe('2023-12-01')
  state.tab='weekly';await flush()
  expect(state.date).toBe(previous)
  app.unmount()
 })
 it.each(['daily','weekly','monthly'])('当期 %s 自动保存，手动刷新复核内容，导出不再生成一版',async cadence=>{
  const {state,app}=mount(ReportsPanel)
  state.tab=cadence;await flush()
  const path=cadence==='daily'?'/api/v1/reports/daily/autosave':'/api/v1/reports/stage/autosave'
  expect(posts().map(([url])=>url)).toEqual([path])
  expect(state.canSubscribeHere).toBe(true)
  expect(state.subscriptionLabel).toBe('订阅到邮箱')
  state.onSubscribed({owner_id:'u',self_service:true,team_id:'t',report_type:'personal',cadence,enabled:true,status:'active',time:'17:30'})
  expect(state.subscriptionLabel).toBe('已订阅')
  state.scope='team';await flush()
  expect(state.subscriptionLabel).toBe('订阅到邮箱')
  expect(JSON.parse(String(posts().at(-1)?.[1]?.body))).toEqual(state.params())
  expect(state.params()).not.toHaveProperty('user_id')
  await state.loadReport()
  expect(posts().map(([url])=>url)).toEqual([path,path,path])
  vi.mocked(fetch).mockResolvedValueOnce(new Response('{}',{status:422}))
  await state.exportReport('docx')
  const download=String(vi.mocked(fetch).mock.calls.at(-1)?.[0])
  expect(download).toContain('snapshot_id=auto')
  expect(download).toContain('cadence='+cadence)
  expect(posts()).toHaveLength(3)
  app.unmount()
 })
 it('代查、切换到其他期次或历史链接不自动写入，部分项目只能预览',async()=>{
  const {state,app}=mount(ReportsPanel)
  state.subject='v';await flush()
  expect(posts()).toHaveLength(0)
  expect(state.canSubscribeHere).toBe(false)
  state.date='2020-03-01';state.subject='u';await flush()
  expect(posts()).toHaveLength(0)
  expect(state.autoSaved).toBe(false)
  expect(state.mayGenerate).toBe(true)
  vi.mocked(fetch).mockResolvedValueOnce(response({snapshot:false,can_generate:false,can_export:false,stage:{}}))
  state.scope='team';state.date=state.current;await flush()
  expect(state.autoSaved||state.canSubscribeHere||state.mayGenerate).toBe(false)
  app.unmount()
 })
 it('跨账号订阅回调不能污染当前状态，暂停和发信异常独立标明',async()=>{
  const {state,app}=mount(ReportsPanel)
  await flush()
  const row={owner_id:'u',self_service:true,team_id:'t',report_type:'personal',cadence:'weekly',enabled:true}
  for(const diff of [{owner_id:'v'},{self_service:false},{team_id:'other'},{cadence:'monthly'},{report_type:'team'}]){
   state.onSubscribed({...row,...diff})
   expect(state.report.subscription).toBeNull()
  }
  state.onSubscribed({...row,enabled:false})
  expect(state.subscriptionLabel).toBe('订阅已暂停')
  state.onSubscribed({...row,status:'blocked'})
  expect(state.subscriptionLabel).toBe('投递受阻')
  app.unmount()
 })
 it('自动保存慢响应不会覆盖新范围，服务端跨日拒绝后只读打开原期次',async()=>{
  const {state,app}=mount(ReportsPanel)
  let finish!:(value:Response)=>void
  vi.mocked(fetch).mockImplementationOnce(async()=>new Promise(resolve=>finish=resolve))
  await flush()
  state.tab='monthly';await flush()
  finish(response({snapshot:true,snapshot_id:'stale',cadence:'weekly'}));await flush()
  expect(state.report.snapshot_id).toBe('auto')
  vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({code:'REPORT_PERIOD_CHANGED',message:'周期已变化'}),{status:409}))
  await state.loadReport()
  expect(vi.mocked(fetch).mock.calls.at(-1)?.[1]?.method).toBe('GET')
  expect(state.autoSaved).toBe(false)
  expect(state.saveWarning).toContain('周期')
  app.unmount()
 })
 it.each([{}, {tab:'personal'}])('邮件链接按授权打开指定历史版本，导出绑定相同版本 %j',async link=>{
  const query={...link,report_type:'personal',cadence:'monthly',team_id:'other',date:'2026-11-01',user_id:'u',snapshot_id:'older'}
  const {state,app}=mount(ReportsPanel,'member',{query})
  await flush()
  expect(state.params()).toMatchObject({report_type:'personal',team_id:'other',user_id:'u',date:'2026-11-01',cadence:'monthly'})
  const url=String(vi.mocked(fetch).mock.calls[0][0])
  expect(url).toContain('/reports/stage?')
  expect(url).toContain('snapshot_id=older')
  state.report={...state.report,snapshot:true,snapshot_id:'older',can_export:true}
  vi.mocked(fetch).mockResolvedValueOnce(new Response('{}',{status:422}))
  await state.exportReport('docx')
  const download=String(vi.mocked(fetch).mock.calls.at(-1)![0])
  expect(download).toContain('/reports/stage/export?')
  expect(download).toContain('snapshot_id=older')
  expect(download).toContain('format=docx')
  expect(posts()).toHaveLength(0)
  app.unmount()
 })
 it('成员收到无权查看的团队链接时不读取越权报告，也不悄悄显示其他人的报告',async()=>{
  const {state,app}=mount(ReportsPanel,'member',{query:{team_id:'t',report_type:'team',cadence:'monthly',date:'2026-11-01',snapshot_id:'foreign'}})
  await flush()
  expect(state.linkError).toBeTruthy()
  expect(fetch).not.toHaveBeenCalled()
  app.unmount()
 })
 it('选择日报时按个人范围预览，团队切换取消旧响应用于生成的资格',async()=>{
  const {state,app}=mount(ReportsPanel)
  await flush()
  state.tab='daily';state.date='2026-12-11'
  await flush()
  expect(vi.mocked(fetch).mock.calls.some(([url])=>String(url).includes('/reports/daily?')&&String(url).includes('user_id=u'))).toBe(true)
  let finish!:(response:Response)=>void
  vi.mocked(fetch).mockImplementation(async(url,options)=>{
   if(options?.method==='POST')return new Promise(resolve=>{finish=resolve})
   return response(String(url).includes('/history')?[]:{report_type:'team',snapshot:false})
  })
  const old=state.generate()
  state.scope='team';state.reportTeam='other';await flush()
  finish(response({report_type:'personal',snapshot:true}))
  await old
  expect(state.report.report_type).toBe('team')
  expect(state.params()).toEqual({team_id:'other',report_type:'team',date:'2026-12-11'})
  app.unmount()
 })
 it('预览失败不保留其他范围的正文，可按原日期重试',async()=>{
  const {state,app}=mount(ReportsPanel,'member')
  state.tab='daily';await flush()
  vi.mocked(fetch).mockRejectedValueOnce(new Error('offline'))
  await state.loadReport()
  expect(state.error).toContain('重试')
  expect(state.report).toBeNull()
  vi.mocked(fetch).mockResolvedValueOnce(response({snapshot:false,tasks:[]}))
  await state.loadReport()
  expect(state.report.tasks).toEqual([])
  expect(state.error).toBe('')
  app.unmount()
 })
 it.each([{}, {tab:'team'}])('从任务返回恢复日报选择，仅保留筛选条件并重新请求正文 %j',async query=>{
  const cached=new Map<string,string>()
  vi.stubGlobal('sessionStorage',{setItem:(key:string,value:string)=>cached.set(key,value),getItem:(key:string)=>cached.get(key)})
  const old=mount(ReportsPanel)
  old.state.tab='daily';old.state.reportTeam='other';old.state.date='2026-12-11';old.state.scope='team'
  await flush()
  old.state.report={tasks:[{title:'不要缓存的正文'}]}
  old.app.unmount()
  const current=mount(ReportsPanel,'manager',{query})
  await flush()
  expect(posts()).toHaveLength(0)
  expect(current.state.tab).toBe('daily')
  expect(current.state.params()).toEqual({date:'2026-12-11',team_id:'other',report_type:'team'})
  expect(JSON.stringify([...cached])).not.toContain('不要缓存的正文')
  expect(vi.mocked(fetch).mock.calls.some(([url])=>String(url).includes('/reports/daily?')&&String(url).includes('team_id=other'))).toBe(true)
  current.app.unmount()
 })
})
describe('自助邮件订阅',()=>{
 it('从顶部订阅只新增，不会因系统选中已有团队而覆盖原订阅',async()=>{
  const {state,app}=mount(PersonalReports)
  await flush()
  const saved={id:'original',team_id:'t',report_type:'personal',self_service:true,cadence:'weekly',time:'16:00',enabled:true}
  state.rows=[saved]
  state.edit(undefined,'weekly')
  expect(state.editing).toBe('')
  expect(state.duplicate).toBe(true)
  await state.save()
  expect(posts()).toHaveLength(0)
  state.form.team_id='other'
  expect(state.duplicate).toBe(false)
  await state.save()
  expect(posts()).toHaveLength(1)
  expect(JSON.parse(String(posts()[0][1]?.body))).toMatchObject({team_id:'other',time:'17:30'})
  expect(vi.mocked(fetch).mock.calls.some(([,o])=>o?.method==='PATCH')).toBe(false)
  state.rows=[saved];state.edit(saved)
  expect(state.duplicate).toBe(false)
  state.form.time='15:45'
  await state.save()
  const patch=vi.mocked(fetch).mock.calls.filter(([,o])=>o?.method==='PATCH')
  expect(patch).toHaveLength(1)
  expect(String(patch[0][0])).toMatch(/report-subscriptions\/original$/)
  app.unmount()
 })
 it('月报支持月末，按本人自助创建，不发送其他成员、收件地址或所有者',async()=>{
  const {state,app}=mount(PersonalReports)
  await flush();state.edit(undefined,'monthly')
  Object.assign(state.form,{addresses:'a@example.org',subject_user_ids:['v'],owner_id:'v',time:'16:20',month_day:0})
  await state.save()
  expect(posts()).toHaveLength(1)
  expect(JSON.parse(String(posts()[0][1]?.body))).toEqual({self_service:true,team_id:'t',report_type:'personal',cadence:'monthly',time:'16:20',weekday:4,month_day:0,enabled:true})
  app.unmount()
 })
 it('未验证、自助团队范围外不提交，仍可暂停已有订阅',async()=>{
  const {state,app,store}=mount(PersonalReports,'member')
  await flush();state.edit()
  state.form.report_type='team'
  await state.save()
  store.user!.email_verified=false
  state.form.report_type='personal'
  await state.save()
  expect(posts()).toHaveLength(0)
  await state.toggle({id:'s',enabled:true,self_service:true})
  const patch=vi.mocked(fetch).mock.calls.find(([,opts])=>opts?.method==='PATCH')
  expect(JSON.parse(String(patch![1]?.body))).toEqual({enabled:false})
  app.unmount()
 })
 it('原有主管订阅修改仍按已授权地址保存，新建自动回到本人订阅',async()=>{
  const {state,app}=mount(PersonalReports)
  await flush()
  state.edit({id:'legacy',self_service:false,team_id:'t',report_type:'team',recipients:['a@example.org'],cadence:'daily'})
  Object.assign(state.form,{addresses:'a@example.org，b@example.org',time:'16:20'})
  await state.save()
  const patch=vi.mocked(fetch).mock.calls.find(([,opts])=>opts?.method==='PATCH')
  expect(JSON.parse(String(patch![1]?.body))).toMatchObject({cadence:'daily',report_type:'team',time:'16:20',recipients:['a@example.org','b@example.org']})
  state.edit()
  expect(state.form).toMatchObject({cadence:'weekly',weekday:4,time:'17:30',addresses:'',report_type:'personal',self_service:true})
  app.unmount()
 })
 it('待核对独立展示，不能误报已经发送',async()=>{
  const {state,app}=mount(PersonalReports)
  await flush()
  state.rows=[{id:'x',enabled:true,cadence:'daily',team_id:'t',deliveries:[{status:'uncertain',error:'结果待核对'}]}]
  state.subscriptionQuick='blocked'
  expect(state.subscriptionRows.map((row:any)=>row.id)).toEqual(['x'])
  expect(state.blocked(state.rows[0])).toContain('待核对')
  app.unmount()
 })
})

it('本人仅重试明确失败的投递，不重发已发送、待核对或已暂停的邮件',async()=>{
 const {state,app}=mount(PersonalReports)
 await flush()
 const row={id:'s',enabled:true,self_service:true,team_id:'t'}
 for(const status of ['uncertain','sent','pending','sending'])await state.retry(row,{id:'d',status})
 await state.retry({...row,enabled:false},{id:'d',status:'failed'})
 await state.retry(row,{id:'old-address',status:'failed',can_retry:false})
 expect(posts()).toHaveLength(0)
 await state.retry(row,{id:'d',status:'failed'})
 expect(posts().map(([url])=>url)).toEqual(['/api/v1/notifications/d/retry'])
 app.unmount()
})

it('从账号设置或邮件进入订阅链接时不先读取周报正文',async()=>{
 const {state,app}=mount(ReportsPanel,'member',{query:{tab:'subscriptions'}})
 await flush()
 expect(state.tab).toBe('subscriptions')
 expect(fetch).not.toHaveBeenCalled()
 app.unmount()
})

it('同一周期连续打开两个历史版本时，慢请求不会覆盖后选版本',async()=>{
 const {state,app}=mount(ReportsPanel)
 await flush()
 let finish!:(r:Response)=>void
 vi.mocked(fetch).mockImplementationOnce(async()=>new Promise(resolve=>finish=resolve))
 vi.mocked(fetch).mockResolvedValueOnce(response({snapshot:true,snapshot_id:'b',can_export:true}))
 state.selectSnapshot({snapshot_id:'a',start:state.date});await flush()
 state.selectSnapshot({snapshot_id:'b',start:state.date});await flush()
 finish(response({snapshot:true,snapshot_id:'a',can_export:true}));await flush()
 expect(state.report.snapshot_id).toBe('b')
 expect(state.canExport).toBe(true)
 app.unmount()
})

it('只读成员可以跨团队选人并查看停用账号报告，预览不发起自动保存、发送或订阅',async()=>{
 const {state,app,store}=mount(ReportsPanel,'viewer')
 store.teams=[{id:'t',name:'其他团队',manager_id:'v',members:[{user_id:'v'}]}]
 store.users=[{id:'v',name:'成员乙',active:false}]
 await flush()
 expect(state.reportMembers.map((u:any)=>u.id)).toEqual(['v'])
 expect(state.teamOptions.map((t:any)=>t.id)).toEqual(['t'])
 state.showReports('team');await flush()
 expect(state.mayGenerate).toBe(false)
 expect(state.maySend).toBe(false)
 state.tab='daily';await flush()
 expect(state.canSubscribeHere).toBe(false)
 expect(state.mayGenerate).toBe(false)
 expect(posts()).toHaveLength(0)
 state.tab='subscriptions';expect(state.tab).toBe('daily')
 app.unmount()
})

it('切换语言只重读原快照，旧语言的延迟请求不能覆盖最新结果',async()=>{
 const {locale}=await import('../src/i18n')
 const {state,app}=mount(ReportsPanel)
 try{
  await flush()
  let release!:(value:Response)=>void
  vi.mocked(fetch).mockImplementationOnce(()=>new Promise(resolve=>{release=resolve}))
  locale.value='en-US';await flush()
  expect(String(vi.mocked(fetch).mock.calls.at(-1)![0])).toContain('snapshot_id=auto')
  locale.value='zh-CN';await flush()
  vi.mocked(fetch).mockResolvedValueOnce(response({stage:{summary:'Current'}}))
  locale.value='en-US';await flush()
  release(response({stage:{summary:'Stale'}}));await flush()
  expect(state.report.stage.summary).toBe('Current')
  expect(posts()).toHaveLength(1)
  expect(state.autoSaved).toBe(true)
 }finally{app.unmount();locale.value='zh-CN'}
})
