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

it('从工作台指定项目进入时也默认留空',async()=>{
 const {app,state}=mount('member',{projectId:'p'})
 await flush()
 expect(state.credentialDialog).toBe(true)
 expect(state.credential.project_ids).toEqual([])
 expect(state.credentialProjects({all_projects:true,project_ids:['p']})).toBe('全部项目（含后续新增）')
 expect(state.credentialProjects({all_projects:false,project_ids:['p']})).toBe('授权项目')
 app.unmount()
})
