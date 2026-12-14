import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest'
import {createRenderer,h,nextTick,ssrContextKey} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import OrganizationPanel from '../src/components/OrganizationPanel.vue'
import OrganizationMemberDialog from '../src/components/OrganizationMemberDialog.vue'
import OrganizationMailSender from '../src/components/OrganizationMailSender.vue'

vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn(),warning:vi.fn(),info:vi.fn()},ElMessageBox:{}}))
const renderer=createRenderer<any,any>({
 createElement:()=>({}),createText:()=>({}),createComment:()=>({}),setText:()=>{},setElementText:()=>{},
 parentNode:()=>null,nextSibling:()=>null,insert:()=>{},remove:()=>{},patchProp:()=>{}
})
const leader={user_id:'u',role:'manager'},member={user_id:'v',role:'member'}
const users=[
 {id:'u',name:'主管',role:'admin'},
 {id:'v',name:'成员甲',role:'member'},
 {id:'disabled',name:'成员乙',role:'member',username:'old',active:false,available:true},
 {id:'reader',name:'查阅人',role:'viewer'}
]
const project={id:'p',name:'测试项目',manager_ids:['u'],members:[leader,member],team_ids:['a'],status:'active',description:'示例',git_url:'',mail_account_id:'old'}
const team={id:'a',name:'测试团队',manager_id:'u',members:[leader,member],default_mail_account_id:'old'}
const flush=async()=>{for(let i=0;i<24;i++)await Promise.resolve();await nextTick()}
const writes=()=>vi.mocked(fetch).mock.calls.filter(([,options])=>options?.method!=='GET')
const body=()=>JSON.parse(String(writes()[0]![1]?.body))
const response=(value:unknown,status=200)=>new Response(JSON.stringify(value),{status})
async function mount(component:any,props:any={},role='admin'){
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'u',role}
 store.users=structuredClone(users)
 store.projects=[structuredClone(project)]
 store.teams=[structuredClone(team)]
 vi.spyOn(store,'refresh').mockResolvedValue(undefined)
 const app=renderer.createApp({...component,render:()=>h('div')},props)
 app.use(pinia).provide(ssrContextKey,{modules:new Set()})
 app.mount({})
 await flush()
 return {state:(app as any)._instance.setupState,store,app}
}
beforeEach(()=>vi.stubGlobal('fetch',vi.fn(async()=>response([]))))
afterEach(()=>{vi.restoreAllMocks();vi.unstubAllGlobals()})

describe('组织成员草稿',()=>{
 it('搜索结果批量加入、改角色和移出只更新弹窗，取消关闭无请求',async()=>{
  const {state,app}=await mount(OrganizationMemberDialog,{row:project,project:true,editable:true})
  state.search.available='old'
  state.toggleAll('available',true)
  expect(state.checkedIds('available')).toEqual(['disabled'])
  state.move('available',state.checkedIds('available'))
  state.setRole('disabled','manager')
  state.move('selected',['v'])
  expect(state.changes).toMatchObject({added:1,removed:1})
  expect(project.members).toEqual([leader,member])
  expect(state.members.get('disabled').role).toBe('manager')
  app.unmount()
  expect(fetch).not.toHaveBeenCalled()
 })
 it('拖动批量成员一次提交完整授权和原始快照，提交中不能重复操作',async()=>{
  const close=vi.fn()
  const row={...team,members:[{id:'m',...leader},{id:'n',...member}]}
  const {state,app}=await mount(OrganizationMemberDialog,{row,project:false,editable:true,onClose:close})
  state.toggleAll('available',true)
  state.startDrag({},'available','disabled')
  state.drop('selected')
  state.setRole('reader','manager')
  state.setRole('disabled','manager')
  state.setRole('u','member')
  state.move('selected',['u','v'])
  let finish!:(r:Response)=>void
  vi.mocked(fetch).mockImplementationOnce(()=>new Promise(resolve=>finish=resolve))
  const saving=state.save()
  state.move('available',['v'])
  await state.save()
  expect(writes()).toHaveLength(1)
  expect(writes()[0]?.[0]).toBe('/api/v1/teams/a/members')
  expect(writes()[0]?.[1]?.method).toBe('PUT')
  expect(body()).toEqual({expected_members:[leader,member],members:[leader,{user_id:'disabled',role:'manager'},{user_id:'reader',role:'member'}]})
  finish(response({}))
  await saving
  expect(close).toHaveBeenCalledOnce()
  app.unmount()
 })
 it('历史团队主管角色异常只修正待保存名单',async()=>{
  const original={user_id:'u',role:'member'}
  const {state,app}=await mount(OrganizationMemberDialog,{row:{...team,members:[original]},project:false,editable:true})
  await state.save()
  expect(body()).toEqual({expected_members:[original],members:[leader]})
  app.unmount()
 })
 it('项目保护当前身份和最后一位负责人，冲突不重复覆盖',async()=>{
  const close=vi.fn()
  const {state,app}=await mount(OrganizationMemberDialog,{row:project,project:true,editable:true,onClose:close})
  state.setRole('u','member')
  expect(state.members.get('u').role).toBe('manager')
  state.setRole('v','manager')
  state.move('selected',['u'])
  expect(state.members.has('u')).toBe(true)
  state.setRole('u','member')
  state.move('selected',['v'])
  expect(state.members.has('v')).toBe(true)
  vi.mocked(fetch).mockResolvedValueOnce(response({message:'名单已更改'},409))
  await state.save()
  expect(writes()[0]?.[0]).toBe('/api/v1/projects/p/members')
  expect(state.conflict).toBe(true)
  await state.save()
  expect(writes()).toHaveLength(1)
  expect(close).not.toHaveBeenCalled()
  await state.reload()
  expect(state.conflict).toBe(false)
  expect(state.changes.any).toBe(false)
  app.unmount()
 })
 it('只读成员即使保留旧负责人关系也不能更改授权',async()=>{
  const {state,app}=await mount(OrganizationMemberDialog,{row:project,project:true,editable:true},'viewer')
  expect(state.sides).toEqual(['selected'])
  expect(state.visible.selected).toHaveLength(2)
  state.move('available',['disabled'])
  state.setRole('v','manager')
  await state.save()
  expect(state.changes.any).toBe(false)
  expect(fetch).not.toHaveBeenCalled()
  app.unmount()
 })
})

describe('发件人和项目管理',()=>{
 it('选人只显示覆盖所有关联团队的授权邮箱，加载不清空旧账号',async()=>{
  const onChange=vi.fn()
  const options=[{id:'both',owner_name:'甲',email:'a@example.test',team_ids:['a','b']},{id:'one',owner_name:'乙',email:'b@example.test',team_ids:['a']}]
  vi.mocked(fetch).mockResolvedValueOnce(response(options))
  const {state,app}=await mount(OrganizationMailSender,{modelValue:'old',teamIds:['a','b'],project:true,'onUpdate:modelValue':onChange})
  expect(vi.mocked(fetch).mock.calls[0]?.[0]).toBe('/api/v1/organization/mail-senders')
  expect(state.available).toEqual([options[0]])
  expect(state.unavailable).toBe(true)
  expect(onChange).not.toHaveBeenCalled()
  app.unmount()
 })
 it.each([['teams',team,'default_mail_account_id'],['projects',project,'mail_account_id']] as const)('%s 旧账号不回写，主动选择或清空只提交发件账号',async(kind,row,key)=>{
  const {state,app}=await mount(OrganizationPanel)
  for(const value of ['old','authorized',null]){
   vi.mocked(fetch).mockClear()
   state.open(kind,row)
   if(value==='old')state.form.name='更新名称'
   state.form[key]=value
   await state.save()
   expect(body()).toEqual(value==='old'?{name:'更新名称'}:{[key]:value})
  }
  app.unmount()
 })
 it('暂停和恢复只发 status，失败不伪改状态，重复点击只有一个请求',async()=>{
  const {state,store,app}=await mount(OrganizationPanel)
  const row=store.projects[0]!
  vi.mocked(fetch).mockResolvedValueOnce(response({message:'请求失败'},403))
  await state.toggleProjectStatus(row)
  expect(row.status).toBe('active')
  expect(state.statusBusy).toBe('')
  vi.mocked(fetch).mockClear()
  await Promise.all([state.toggleProjectStatus(row),state.toggleProjectStatus(row)])
  expect(writes()).toHaveLength(1)
  expect(body()).toEqual({status:'paused'})
  expect(row.status).toBe('paused')
  vi.mocked(fetch).mockClear()
  await state.toggleProjectStatus(row)
  expect(body()).toEqual({status:'active'})
  expect(row.status).toBe('active')
  app.unmount()
 })
 it('停用登录仍可分工，只读角色仅可作为普通成员',async()=>{
  const {state,app}=await mount(OrganizationPanel)
  expect(state.projectManagers.map((u:any)=>u.id)).toEqual(['u','v','disabled'])
  state.quick='available'
  expect(state.filteredRows.some((u:any)=>u.id==='disabled')).toBe(true)
  app.unmount()
 })
 it('唯一项目负责人停用仅提交登录状态，自己不能停用当前账号',async()=>{
  const {state,store,app}=await mount(OrganizationPanel)
  store.projects[0]!.manager_ids=['v']
  expect(state.loginHelp('v')).toContain('项目唯一负责人')
  await state.updateUserFlag(store.users[0],'active',false)
  expect(writes()).toHaveLength(0)
  await state.updateUserFlag(store.users[1],'active',false)
  expect(body()).toEqual({active:false})
  expect(store.projects[0]!.manager_ids).toEqual(['v'])
  app.unmount()
 })
 it('普通主管只管理获授权项目，项目改名不夹带负责人、状态或发件账号',async()=>{
  const {state,store,app}=await mount(OrganizationPanel,{},'manager')
  const other={...project,id:'q',manager_ids:['v'],members:[{user_id:'u',role:'member'}]}
  store.projects.push(other)
  state.open('projects',other)
  await state.toggleProjectStatus(other)
  expect(state.dialog).toBe('')
  expect(writes()).toHaveLength(0)
  state.open('projects',project)
  state.form.name='新项目名'
  await state.save()
  expect(body()).toEqual({name:'新项目名'})
  app.unmount()
 })
 it('只读账号在已有管理关系的项目和团队也不显示或执行写操作',async()=>{
  const {state,app}=await mount(OrganizationPanel,{},'viewer')
  for(const tab of ['teams','projects','templates','users','milestones','availability']){
   expect(state.canCreate(tab)).toBe(false)
   state.open(tab)
   expect(state.dialog).toBe('')
  }
  expect(state.mayManage(project,true)).toBe(false)
  expect(state.mayManage(team,false)).toBe(false)
  state.open('projects',project)
  await state.toggleProjectStatus(project)
  await state.resetPassword(users[0])
  await state.inviteTeam()
  expect(writes()).toHaveLength(0)
  app.unmount()
 })
})
