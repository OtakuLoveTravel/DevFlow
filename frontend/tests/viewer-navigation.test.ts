import {describe,expect,it,vi} from 'vitest'
import {createSSRApp} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {createPinia} from 'pinia'
import ElementPlus,{ID_INJECTION_KEY,ZINDEX_INJECTION_KEY} from 'element-plus'
import App from '../src/App.vue'
import {useWorkspace} from '../src/stores/workspace'
import {scopeFor,viewTasks} from '../src/workbench'
import {isManager} from '../src/domain'

vi.mock('vue-router',()=>({useRoute:()=>({path:'/settings',params:{},query:{}}),useRouter:()=>({replace:vi.fn()})}))

describe('只读成员导航与工作总览',()=>{
 const user={id:'reader',name:'读者',role:'viewer'}
 const projects=[{id:'p',status:'active'},{id:'q',status:'paused'}],teams=[{id:'t'}]
 it('可查看组织全貌，沿用暂停口径，也不会获得管理者身份',()=>{
  const scope=scopeFor(user,projects,teams)
  expect(isManager(user)).toBe(false)
  expect(scope.views.map(v=>v.id)).toEqual(expect.arrayContaining(['organization','project','team']))
  const tasks=[{id:'a',status:'todo',project_id:'p',owner_team_id:'t'},{id:'b',status:'todo',project_id:'q',owner_team_id:'t'}]
  expect(viewTasks(tasks,'organization',scope).map(t=>t.id)).toEqual(['a'])
  expect(viewTasks(tasks,'team',scope).map(t=>t.id)).toEqual(['a'])
  expect(viewTasks(tasks,'project',scope).map(t=>t.id)).toEqual(['a'])
 })
 it('菜单开放业务查阅，个人设置不出现账号以外的配置写入口',async()=>{
  const pinia=createPinia(),store=useWorkspace(pinia)
  store.ready=true;store.user=user;store.projects=projects
  const app=createSSRApp(App)
  app.use(pinia).use(ElementPlus)
  app.provide(ID_INJECTION_KEY,{prefix:314,current:0})
  app.provide(ZINDEX_INJECTION_KEY,{current:0})
  app.component('RouterLink',{template:'<a><slot/></a>'})
  const html=await renderToString(app)
  for(const label of ['只读成员','团队与项目','客户档案','Git 分支','我的账号'])expect(html).toContain(label)
  for(const label of ['任务助手','在线 MCP','个人工作区','插件与订阅','运行与备份'])expect(html).not.toContain(label)
 })
})
