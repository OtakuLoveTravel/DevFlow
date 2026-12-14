import {ElMessage, ElMessageBox} from 'element-plus'
import {api} from '../api/client'
import type {Row} from '../domain'

export type RecycleAction = 'discard_task' | 'discard_draft' | 'restore_task'

export async function changeTaskRecycle(row: Row, action: RecycleAction, isCurrent = () => true) {
 const {id, title, version} = row
 if (!id || !Number.isInteger(version) || !row.allowed_actions?.includes(action)) return false
 if (action !== 'restore_task') {
  const draft = action === 'discard_draft'
  const note = draft ? '草稿和附件可以恢复。' : '工作记录和交付保留，恢复后需重新确认 AI 执行。'
  try {
   await ElMessageBox.confirm('将「'+title+'」移入任务回收站？'+note, draft?'删除草稿':'删除任务',
    {type:'warning', confirmButtonText:'移入回收站', cancelButtonText:'取消'})
  } catch {
   return false
  }
 }
 if (!isCurrent()) return false
 await api('/tasks/'+id+'/'+action, 'POST', {expected_version:version})
 ElMessage.success(action==='restore_task'?'已恢复到删除前的状态':'已移入任务回收站')
 return true
}
