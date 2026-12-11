import {describe,it,expect} from 'vitest'
import {createSSRApp} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {createPinia} from 'pinia'
import ElementPlus,{ID_INJECTION_KEY,ZINDEX_INJECTION_KEY} from 'element-plus'
import CustomersPanel from '../src/components/CustomersPanel.vue'
import OrganizationPanel from '../src/components/OrganizationPanel.vue'
import DeploymentsPanel from '../src/components/DeploymentsPanel.vue'
import {useWorkspace} from '../src/stores/workspace'
async function render(component:any,props={}){const pinia=createPinia(),store=useWorkspace(pinia);store.user={id:'u',role:'admin'};store.projects=[{id:'p',name:'项目',manager_ids:['u']}];store.users=[{id:'u',name:'成员',skills:[]}];store.customers=[{id:'c',name:'客户'}];store.projectCustomers=[{project_id:'p',customer_id:'c',git_branch:'test'}];const app=createSSRApp(component,props);app.use(pinia);app.use(ElementPlus);app.provide(ID_INJECTION_KEY,{prefix:9010,current:0});app.provide(ZINDEX_INJECTION_KEY,{current:0});return renderToString(app)}
describe('列表有可见搜索且保留完整高度容器',()=>{
 it('分支与客户各有关键词框，单表模式保留新增和编辑入口',async()=>{const branches=await render(CustomersPanel,{mode:'branches'});expect(branches).toContain('搜索项目、客户或 Git 分支');expect(branches).toContain('list-workspace');expect(branches).toContain('新增项目客户分支');expect(branches).not.toContain('搜索客户名称或说明');const customers=await render(CustomersPanel,{mode:'customers'});expect(customers).toContain('搜索客户名称或说明');expect(customers).toContain('新增客户')})
 it('组织与实施列表可见关键词框，原可搜索选择框属性保留',async()=>{const organization=await render(OrganizationPanel);expect(organization).toContain('搜索组织列表');expect(organization).toContain('list-workspace');expect(organization).toContain('新增成员档案');const deployments=await render(DeploymentsPanel);expect(deployments).toContain('搜索实施信息');expect(deployments).toContain('list-workspace');expect(deployments).toContain('新增实施配置')})
})
