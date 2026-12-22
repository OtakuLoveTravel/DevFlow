import {inject} from 'vue'
import type {Row} from '../domain'

// 批量建单和流程编辑可独立挂载。工作区只传展示函数，不传管理备注。
export const useAssignmentLabel=()=>inject<(person:Row,task?:Row)=>string>('devflow.assignmentLabel',person=>person.name)
