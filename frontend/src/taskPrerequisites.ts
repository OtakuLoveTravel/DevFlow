import {api, query} from './api/client'
import type {Row} from './domain'

/** 仅在打开选择器时读取。实际保存时仍须按最新关系与权限重新校验。 */
export async function loadPrerequisiteChoices(projectId:string, taskId?:string):Promise<Row[]> {
 if(!projectId)return []
 const rows:Row[]=await api('/tasks'+query({project_id:projectId}))
 return rows.filter(row=>row.project_id===projectId&&row.id!==taskId&&row.status!=='cancelled'&&
  !row.recorded_by_self&&!row.stage_stale&&!row.fields?._discarded_draft&&!row.fields?._discarded_task)
}
