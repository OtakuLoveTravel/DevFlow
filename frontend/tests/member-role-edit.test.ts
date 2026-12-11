import {afterEach,beforeEach,expect,it,vi} from 'vitest'
import {createRenderer,h,ssrContextKey,nextTick} from 'vue'
import {createPinia} from 'pinia'
import OrganizationPanel from '../src/components/OrganizationPanel.vue'
import {useWorkspace} from '../src/stores/workspace'
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn(),warning:vi.fn(),info:vi.fn()},ElMessageBox:{}}))
type Node={children:Node[];parent?:Node}
const renderer=createRenderer<Node,Node>({createElement:()=>({children:[]}),createText:()=>({children:[]}),createComment:()=>({children:[]}),setText:()=>{},setElementText:()=>{},parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{},patchProp:()=>{}})
const flush=async()=>{for(let n=0;n<12;n++)await Promise.resolve();await nextTick()}
function mount(role='admin'){
 const pinia=createPinia(),store=useWorkspace(pinia);store.user={id:'admin',role};store.projects=[];store.users=[];store.teams=[]
 vi.spyOn(store,'refresh').mockResolvedValue(undefined)
 const app=renderer.createApp({...OrganizationPanel,render:()=>h('div')});app.use(pinia);app.provide(ssrContextKey,{modules:new Set()});app.mount({children:[]})
 return {state:(app as any)._instance.setupState,app}
}
beforeEach(()=>vi.stubGlobal('fetch',vi.fn(async()=>new Response('[]'))))
afterEach(()=>{vi.restoreAllMocks();vi.unstubAllGlobals()})
const edits=()=>vi.mocked(fetch).mock.calls.filter(([,options])=>options?.method==='PATCH')
it('管理员只修改角色时不提交已绑定邮箱、空密码或系统字段',async()=>{
 const {state,app}=mount();await flush();state.open('users',{id:'u',name:'韩诗雨',username:'韩诗雨',email:'member@example.com',email_verified:true,role:'member',active:true,skills:[],weekly_capacity:2400,available:true,responsibilities:'',created_at:'2026-12-01',version:9});state.form.role='manager';await state.save()
 expect(edits()).toHaveLength(1);expect(JSON.parse(String(edits()[0]![1]!.body))).toEqual({role:'manager'});expect(state.dialog).toBe('');app.unmount()
})
it('普通成员编辑档案只提交允许变更的职责字段',async()=>{
 const {state,app}=mount('member');await flush();state.open('users',{id:'u',name:'韩诗雨',username:'韩诗雨',email:'member@example.com',role:'member',skills:[],weekly_capacity:2400,available:true,responsibilities:''});state.form.responsibilities='开发';state.form.role='admin';state.form.email='fake@example.com';await state.save()
 expect(edits()).toHaveLength(1);expect(JSON.parse(String(edits()[0]![1]!.body))).toEqual({responsibilities:'开发'});app.unmount()
})
