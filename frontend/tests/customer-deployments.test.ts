import {describe,it,expect} from 'vitest'
import {customerDeploymentProjects} from '../src/domain'
describe('客户实施入口',()=>{
 it('固定客户只能选择有客户关联且本人显式负责的项目，admin角色不绕过',()=>{const projects=[{id:'p',manager_ids:['u']},{id:'q',manager_ids:['other']},{id:'r',manager_ids:['u']}];expect(customerDeploymentProjects(projects,[{project_id:'p',customer_id:'c'},{project_id:'q',customer_id:'c'}],'u','c').map(p=>p.id)).toEqual(['p']);expect(customerDeploymentProjects(projects,[],'admin','c')).toEqual([])})
})
