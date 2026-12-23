import {beforeEach,afterEach,it,expect,vi} from 'vitest'
import {createRenderer,h,ssrContextKey,nextTick} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import SettingsPanel from '../src/components/SettingsPanel.vue'
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn(),info:vi.fn()},ElMessageBox:{confirm:vi.fn()}}))
type Node={children:Node[];parent?:Node}
const renderer=createRenderer<Node,Node>({createElement:()=>({children:[]}),createText:()=>({children:[]}),createComment:()=>({children:[]}),setText:()=>{},setElementText:()=>{},parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{},patchProp:()=>{}})
const flush=async()=>{for(let i=0;i<12;i++)await Promise.resolve();await nextTick()}
function mount(role='member',issueFor?:{projectId:string}){const pinia=createPinia(),store=useWorkspace(pinia);store.user={id:'u',role};store.users=[{id:'u',name:'本人'},{id:'v',name:'其他人'}];store.projects=[{id:'p',name:'授权项目'}];const app=renderer.createApp({...SettingsPanel,render:()=>h('div')},{issueFor});app.use(pinia);app.provide(ssrContextKey,{modules:new Set()});app.directive('loading',{});app.mount({children:[]});return {app,state:(app as any)._instance.setupState}}
beforeEach(()=>vi.stubGlobal('fetch',vi.fn(async()=>new Response('[]'))))
afterEach(()=>vi.unstubAllGlobals())
it('普通成员仅显示代表自己的凭证，包括管理员代建凭证',async()=>{const {app,state}=mount();await flush();state.credentials=[{id:'own',user_id:'u',created_by:'u'},{id:'delegated',user_id:'u',created_by:'admin'},{id:'other',user_id:'v',created_by:'u'}];expect(state.filteredCredentials.map((r:any)=>r.id)).toEqual(['own','delegated']);expect(state.credentialMembers.map((r:any)=>r.id)).toEqual(['u']);app.unmount()})
it('管理员显示全部凭证及代表成员选项',async()=>{const {app,state}=mount('admin');await flush();state.credentials=[{id:'own',user_id:'u'},{id:'other',user_id:'v'}];expect(state.filteredCredentials).toHaveLength(2);expect(state.credentialMembers).toHaveLength(2);app.unmount()})
it('普通成员创建时固定为本人，永久令牌保持原规则',async()=>{const {app,state}=mount();await flush();state.openCredential();Object.assign(state.credential,{name:'本人的Agent',user_id:'v',project_ids:['p'],permanent:true});vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({token:'synthetic-token'})));await state.saveCredential();const request=vi.mocked(fetch).mock.calls.find(([,o])=>o?.method==='POST')!;const body=JSON.parse(String(request[1]!.body));expect(body.user_id).toBe('u');expect(body.permanent).toBe(true);expect(body).not.toHaveProperty('expires_in_days');app.unmount()})

it('留空授权项目时由服务端按代表成员的权限确定范围',async()=>{
 const {app,state}=mount('admin')
 await flush()
 state.openCredential()
 Object.assign(state.credential,{name:'代理',user_id:'v'})
 vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({token:'synthetic-token'})))
 await state.saveCredential()
 const request=vi.mocked(fetch).mock.calls.find(([,o])=>o?.method==='POST')!
 expect(JSON.parse(String(request[1]!.body))).toMatchObject({user_id:'v',project_ids:[]})
 app.unmount()
})

it('从订阅任务创建个人凭证，可只选任务所在的项目，保留执行所需的默认权限和有效期',async()=>{
 const {app,state}=mount('admin',{projectId:'p'})
 await flush()
 expect(state.suggestedProject).toMatchObject({id:'p',name:'授权项目'})
 expect(state.credentialAccess).toContain('全部任务类型')
 expect(state.credentialAccess).toContain('领取执行')
 expect(state.credentialAccess).not.toContain('任务管理')
 expect(fetch).not.toHaveBeenCalled()
 state.credential.name='开发机'
 state.credential.project_ids=[state.suggestedProject.id]
 expect(state.suggestedProject).toBeUndefined()
 vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({token:'synthetic-token'})))
 await state.saveCredential()
 expect(JSON.parse(String(vi.mocked(fetch).mock.calls[0][1]?.body))).toMatchObject({
   user_id:'u',project_ids:['p'],permanent:false,expires_in_days:7,task_types:[],source_file_ids:[],
   scopes:['tasks:read','tasks:claim','tasks:write','files:read','files:write','results:submit']
 })
 app.unmount()
})

it('不建议未获授权的项目，收起设置后仍能核对调整过的操作和任务类型',async()=>{
 const {app,state}=mount('member',{projectId:'other'})
 await flush()
 expect(state.suggestedProject).toBeUndefined()
 state.credential.task_types=['ticket']
 state.credential.scopes=['tasks:read']
 expect(state.credentialAccess).toContain('读取任务')
 expect(state.credentialAccess).not.toMatch(/领取执行|全部任务类型/)
 state.credential.scopes=[]
 expect(state.credentialAccess).toContain('未选择权限')
 app.unmount()
})

it('从工作台指定项目进入时也默认留空',async()=>{
 const {app,state}=mount('member',{projectId:'p'})
 await flush()
 expect(state.credentialDialog).toBe(true)
 expect(state.credential.project_ids).toEqual([])
 expect(state.credentialProjects({all_projects:true,project_ids:['p']})).toBe('全部项目（含后续新增）')
 expect(state.credentialProjects({all_projects:false,project_ids:['p']})).toBe('授权项目')
 app.unmount()
})

it('筛选和分页前移除吊销和过期凭证，仅把独立执行凭证列入后台执行',async()=>{
 const {app,state}=mount('admin')
 await flush()
 const scopes=['tasks:read','tasks:claim','tasks:write','results:submit']
 state.credentials=[
   {id:'expired',active:true,expires_at:new Date(Date.now()-1).toISOString()},
   {id:'revoked',active:false,permanent:true},
   {id:'worker',active:true,scopes,user_id:'u',expires_at:new Date(Date.now()+3600000).toISOString()},
   {id:'pair_demo',active:true,scopes,user_id:'v',expires_at:null},
 ]
 expect(state.visibleCredentials.map((r:any)=>r.id)).toEqual(['worker','pair_demo'])
 for(const quick of ['worker','mine','soon']){
   state.credentialQuick=quick
   expect(state.filteredCredentials.map((r:any)=>r.id)).toEqual(['worker'])
 }
 app.unmount()
})
