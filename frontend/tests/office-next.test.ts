import {expect,it} from 'vitest'
import {downstreamLabels} from '../src/officeNext'
import type {OfficeNode} from '../src/office'

it('分支按可接手优先，合并等待、验收及未指派分别标注，终止和越权分支不展示',()=>{
 const names=new Map([['u','Alice'],['m','Maria']])
 const states=['waiting','unassigned','review','ready','paused','blocked','ready']
 const next_steps=states.map((state,i)=>({state,task_id:String(i),owner_id:i===1?null:i===2?'m':'u'}))
 const source={next_steps} as OfficeNode
 const nodes=next_steps.slice(0,6).map(({task_id},i)=>({id:task_id,status:i===5?'cancelled':'todo',number:'TC-'+i})) as OfficeNode[]
 expect(downstreamLabels(source,nodes,names,'zh-CN')).toEqual(['TC-3 · 可接手 · Alice','TC-0 · 等待前置任务 · Alice','TC-1 · 待认领','TC-2 · 待验收 · Maria','TC-4 · 已暂停 · Alice'])
 expect(downstreamLabels(source,nodes,names,'en-US').join(' ')).not.toMatch(/[一-龥]/)
 expect(downstreamLabels({next_actions:['0']} as OfficeNode,nodes,names,'zh-CN')[0]).toContain('状态待核对')
})
