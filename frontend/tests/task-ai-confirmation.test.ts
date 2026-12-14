import {describe,expect,it} from 'vitest'
import {readFileSync} from 'node:fs'
import {resolve} from 'node:path'
describe('任务中心AI自主执行入口',()=>{
 it('行内编辑停止冒泡，详情获得明确初始编辑状态',()=>{const source=readFileSync(resolve(__dirname,'../src/components/TasksPanel.vue'),'utf8');expect(source).toContain('@click.stop="openEdit(row)"');expect(source).toContain(':initial-edit="selectedEdit"');expect(source).toContain('AI自主执行')})
 it('AI确认独立于任务编辑，并展示完整说明和确认状态',()=>{const source=readFileSync(resolve(__dirname,'../src/components/TaskDetail.vue'),'utf8');expect(source).toContain('/set_ai_execution');expect(source).toContain('确认AI自主完成');expect(source).toContain('撤销AI自主执行');expect(source).toContain('task.ai_instructions');expect(source).toContain('task.ai_confirmed_at');expect(source).toContain("task.execution_mode==='remote'")})
})
