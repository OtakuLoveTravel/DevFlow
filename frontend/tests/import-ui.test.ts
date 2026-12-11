import {describe,expect,it} from 'vitest'
import {createSSRApp,h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {createPinia} from 'pinia'
import {createMemoryHistory,createRouter} from 'vue-router'
import ElementPlus,{ID_INJECTION_KEY,ZINDEX_INJECTION_KEY} from 'element-plus'
import App from '../src/App.vue'
import AccountPanel from '../src/components/AccountPanel.vue'
import ImportsPanel from '../src/components/ImportsPanel.vue'
import {useWorkspace} from '../src/stores/workspace'
async function render(component:any,user:Record<string,any>){
 const pinia=createPinia(),store=useWorkspace(pinia);store.user=user;store.ready=true
 const router=createRouter({history:createMemoryHistory(),routes:[{path:'/:pathMatch(.*)*',component:{render:()=>h('div')}}]});await router.push('/');await router.isReady()
 const app=createSSRApp(component);app.use(pinia);app.use(router);app.use(ElementPlus);app.provide(ID_INJECTION_KEY,{prefix:1024,current:0});app.provide(ZINDEX_INJECTION_KEY,{current:0})
 return renderToString(app)
}
describe('导入用户界面',()=>{
 it('首次改密阻挡导航和任务组件，仅提供密码修改和退出',async()=>{
  const html=await render(App,{id:'u',name:'测试成员',username:'测试成员',email:null,must_change_password:true})
  expect(html).toContain('首次登录，请修改临时密码');expect(html).toContain('当前临时密码');expect(html).not.toContain('app-shell');expect(html).not.toContain('任务中心</span>')
 })
 it('无邮箱账号展示未绑定和本人绑定操作，不造邮箱',async()=>{
  const html=await render(AccountPanel,{id:'u',name:'测试成员',username:'测试成员',email:null})
  expect(html).toContain('未绑定');expect(html).toContain('申请绑定验证码');expect(html).toContain('确认绑定');expect(html).not.toContain('example.local')
 })
 it('导入入口明确先预览，不提供清空数据按钮',async()=>{
  const html=await render(ImportsPanel,{id:'admin',role:'admin'})
  expect(html).toContain('上传 Excel 并预览');expect(html).toContain('尚无导入批次');expect(html).not.toContain('清空')
 })
})
