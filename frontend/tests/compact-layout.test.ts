import {describe,it,expect} from 'vitest'
import {createSSRApp,h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {createPinia} from 'pinia'
import {createMemoryHistory,createRouter} from 'vue-router'
import ElementPlus,{ID_INJECTION_KEY,ZINDEX_INJECTION_KEY} from 'element-plus'
import App from '../src/App.vue'
import {useWorkspace} from '../src/stores/workspace'
async function render(path='/tasks',role='manager'){
 const pinia=createPinia(),store=useWorkspace(pinia);store.ready=true;store.user={id:'u',name:'成员',role};store.projects=[{id:'p',name:'项目'}];store.customers=[{id:'c',name:'客户'}];store.projectCustomers=[{project_id:'p',customer_id:'c'}];store.workspaces=[{project_id:'p',local_directory:'/workspace'}]
 const router=createRouter({history:createMemoryHistory(),routes:[{path:'/:pathMatch(.*)*',component:{render:()=>h('div')}}]});await router.push(path);await router.isReady()
 const app=createSSRApp(App);app.use(pinia);app.use(router);app.use(ElementPlus);app.provide(ID_INJECTION_KEY,{prefix:4010,current:0});app.provide(ZINDEX_INJECTION_KEY,{current:0});return renderToString(app)
}
describe('紧凑工作区保留必要操作',()=>{
 it('任务页删除重复大标题和宣传区域，同时保留筛选、新建和核心菜单',async()=>{const html=await render();for(const label of ['全部项目','全部客户','新建任务','工作总览','任务中心','我的任务','计划与甘特','报表与周报','团队与项目','实施管理','客户档案','Git 分支','系统设置','打开智能助手'])expect(html).toContain(label);for(const text of ['page-heading','workspace-badge','version-badge','sidebar-tip','main-footer','TEAM WORKSPACE','保持专注，持续交付','让协作有迹可循','<h1'])expect(html).not.toContain(text);expect(html).toContain('page-controls')})
 it('设置页不插入空筛选区域，成员仍有退出与智能助手入口',async()=>{const html=await render('/settings','member');expect(html).not.toContain('page-controls');expect(html).toContain('退出登录');expect(html).toContain('打开智能助手');expect(html).toContain('breadcrumb');expect(html).not.toContain('<h1')})
})
