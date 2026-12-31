import {describe,expect,it} from 'vitest'
import {createMemoryHistory,createRouter} from 'vue-router'
import {createSSRApp} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {createPinia} from 'pinia'
import ElementPlus,{ID_INJECTION_KEY,ZINDEX_INJECTION_KEY} from 'element-plus'
import App from '../src/App.vue'
import {useWorkspace,type OpcHome} from '../src/stores/workspace'

const initial:OpcHome={owner_id:'u',enabled:true,device_busy:true,space:null,customers:[]}

async function render(role:string,pilot:boolean,home?:OpcHome){
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'u',name:'经营者',role,opc_available:pilot,opc_admin:role==='admin'&&pilot}
 store.ready=true
 if(home){store.mode='opc';store.opcHome=home}
 const app=createSSRApp(App)
 app.use(pinia).use(ElementPlus)
 app.provide(ID_INJECTION_KEY,{prefix:42,current:0})
 app.provide(ZINDEX_INJECTION_KEY,{current:0})
 const router=createRouter({history:createMemoryHistory(),routes:[{path:'/:pathMatch(.*)*',component:App}]})
 await router.push(home?'/opc':'/settings')
 app.use(router)
 return renderToString(app)
}
describe('试点导航和独立工作空间',()=>{
 it('未开放和只读账号保持原导航',async()=>{
  for(const [role,access] of [['member',false],['viewer',true]] as const){
   const body=await render(role,access)
   expect(body).toContain('工作总览')
   expect(body).not.toContain('href="/opc"')
  }
  expect(await render('member',true)).toContain('href="/opc"')
 })
 it('个人页只展示本人空间、状态和返回团队的入口',async()=>{
  const html=await render('member',true,initial)
  expect(html).toContain('创建我的工作空间')
  expect(html).not.toContain('任务中心')
  const space={id:'one',owner_id:'u',name:'一家小店',timezone:'Asia/Shanghai',version:1,status:'active' as const}
  const home={...initial,space,customers:[{id:'a',name:'我的客户甲'}]}
  const active=await render('member',true,home)
  for(const word of ['一家小店','我的客户甲','设备占用中','返回团队'])expect(active).toContain(word)
  const archived=await render('member',true,{...home,space:{...space,status:'archived'}})
  expect(archived).toContain('已归档')
  expect(archived).not.toContain('添加客户')
  expect(archived).not.toContain('创建我的工作空间')
 })
})
