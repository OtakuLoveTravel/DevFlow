import {expect,it} from 'vitest'
import {canCreateTasks} from '../src/domain'

it('普通成员无论是否已加入项目均有新建任务入口',()=>{
 for(const role of ['member','manager','admin']){
  expect(canCreateTasks({id:'u',role,active:true},[])).toBe(true)
  expect(canCreateTasks({id:'u',role,active:true},[{id:'p'}])).toBe(true)
 }
})

it('未登录、已停用及Agent身份不开放网页创建入口',()=>{
 expect(canCreateTasks(null,[])).toBe(false)
 expect(canCreateTasks({id:'u',active:false},[{id:'p'}])).toBe(false)
 expect(canCreateTasks({id:'u',agent_id:'agent'},[{id:'p'}])).toBe(false)
})
