import {beforeEach,afterEach,describe,it,expect,vi} from 'vitest'
import {createRenderer,h,ssrContextKey,nextTick} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import DeploymentsPanel from '../src/components/DeploymentsPanel.vue'
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn(),warning:vi.fn()}}))
type Node={children:Node[];parent?:Node;text?:string}
const renderer=createRenderer<Node,Node>({createElement:()=>({children:[]}),createText:text=>({children:[],text}),createComment:()=>({children:[]}),setText:(n,t)=>{n.text=t},setElementText:(n,t)=>{n.text=t},parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{},patchProp:()=>{}})
function mount(){const pinia=createPinia(),store=useWorkspace(pinia);store.user={id:'u',role:'member'};store.projects=[{id:'p',manager_ids:['u']}];store.projectCustomers=[{project_id:'p',customer_id:'c'}];const app=renderer.createApp({...DeploymentsPanel,render:()=>h('div')});app.provide(ssrContextKey,{modules:new Set()});app.use(pinia);app.mount({children:[]});return {state:(app as any)._instance.setupState,app}}
const flush=async()=>{for(let i=0;i<10;i++)await Promise.resolve();await nextTick()}
beforeEach(()=>vi.stubGlobal('fetch',vi.fn(async(path)=>new Response(JSON.stringify(String(path).includes('/deployments/')?{id:'d',project_id:'p',customer_id:'c',name:'实施',server_password:'synthetic-server',database_password:'synthetic-db',deploy_directory:'/opt/service',can_edit:true}:[])))))
afterEach(()=>vi.unstubAllGlobals())
describe('实施资料可读与紧凑分组',()=>{
 it('打开授权详情直接保留服务端密码与路径，不另发reveal请求',async()=>{const {state,app}=mount();await flush();await state.open({id:'d',can_edit:true});expect(state.form.server_password).toBe('synthetic-server');expect(state.form.database_password).toBe('synthetic-db');expect(state.form.deploy_directory).toBe('/opt/service');expect(state.detailTab).toBe('connection');expect(vi.mocked(fetch).mock.calls.some(([p])=>String(p).includes('/reveal'))).toBe(false);state.dialog=false;await nextTick();expect(state.form.server_password).toBe('');app.unmount()})
 it('启动说明独立维护并随其他运维说明保存',async()=>{const {state,app}=mount();await flush();await state.open({id:'d',can_edit:true});state.form.startup_instructions='systemctl start synthetic';await state.save();const call=vi.mocked(fetch).mock.calls.find(([,o])=>o?.method==='PATCH');expect(JSON.parse(String(call![1]!.body)).startup_instructions).toBe('systemctl start synthetic');expect(state.textFields.some((f:any)=>f.key==='startup_instructions')).toBe(true);app.unmount()})
 it('较晚返回的旧请求不能覆盖新实施资料',async()=>{const {state,app}=mount();await flush();let resolveOld!:(value:Response)=>void;vi.mocked(fetch).mockImplementationOnce(()=>new Promise(resolve=>resolveOld=resolve));const old=state.open({id:'old',can_edit:true});await state.open({id:'new',can_edit:true});resolveOld(new Response(JSON.stringify({id:'old',server_password:'old-secret'})));await old;expect(state.editing).toBe('new');expect(state.form.server_password).toBe('synthetic-server');app.unmount()})
})
