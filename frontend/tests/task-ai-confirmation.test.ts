import {describe,expect,it} from 'vitest'
import {readFileSync} from 'node:fs'
import {resolve} from 'node:path'
describe('任务执行授权',()=>{
 it('行内编辑停止冒泡，详情获得明确初始编辑状态',()=>{const source=readFileSync(resolve(__dirname,'../src/components/TasksPanel.vue'),'utf8');expect(source).toContain('@click.stop="openEdit(row)"');expect(source).toContain(':initial-edit="selectedEdit"');expect(source).toContain('AI自主执行')})
 it('授权独立于任务编辑，详情只展示已有说明和实际授权',()=>{const source=readFileSync(resolve(__dirname,'../src/components/TaskDetail.vue'),'utf8');expect(source).toContain('/set_ai_execution');expect(source).toContain('允许智能体执行');expect(source).toContain('撤销执行授权');expect(source).toContain('执行设置');expect(source).not.toContain('仅列出当前有权查看的任务');expect(source).not.toContain('执行环境与 AI 授权');expect(source).not.toContain('本人尚未确认，任务不会下发');expect(source).toContain('task.ai_instructions');expect(source).toContain('task.ai_confirmed_at');expect(source).toContain("task.execution_mode==='remote'")})
})
