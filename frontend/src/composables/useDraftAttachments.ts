import {t} from '../i18n'
import {api,query} from '../api/client'
import {sha256Hex} from '../browserCrypto'
import type {Row} from '../domain'

export function exceedsAttachmentLimit(file:File){
 return file.size>20*1024*1024&&!/\.(docx|xlsx|pptx|pdf)$/i.test(file.name)
}
export interface PendingAttachment {
 uid:string
 file:File
 status:'pending'|'uploading'|'uploaded'|'failed'
 error?:string
 fileId?:string
 sha256?:string
}
const hashes=new WeakMap<File,Promise<string>>()
function normalizedFilename(file:File){return Array.from(file.name.replaceAll('\\','/').split('/').at(-1)||'file').slice(0,200).join('')}
async function fileHash(file:File){
 let pending=hashes.get(file)
 if(!pending){pending=file.arrayBuffer().then(sha256Hex);hashes.set(file,pending)}
 try{return await pending}catch(error){hashes.delete(file);throw error}
}
/** 选择和上传共用同一份摘要。读取失败的文件留在队列，保存时允许重试。 */
export async function findDuplicateAttachment(file:File,candidates:PendingAttachment[],signal:AbortSignal){
 if(signal.aborted||!candidates.length)return
 const hash=await fileHash(file).catch(()=>undefined)
 if(!hash)return
 for(const row of candidates){
  if(signal.aborted)return
  const previous=await fileHash(row.file).catch(()=>undefined)
  if(previous===hash)return row
 }
}
function match(record:Row,item:PendingAttachment){return record.kind==='source'&&record.shared===true&&record.sensitive!==true&&record.ready!==false&&record.filename===normalizedFilename(item.file)&&Number(record.size)===item.file.size&&record.sha256?.toLowerCase()===item.sha256}
async function currentFiles(taskId:string){const rows=await api('/files'+query({task_id:taskId}));if(!Array.isArray(rows))throw new Error(t('附件清单格式异常，暂不重复上传，请稍后重试'));return rows as Row[]}
function completed(item:PendingAttachment,record:Row){item.status='uploaded';item.fileId=record.id;delete item.error}

/** 草稿先保存，附件顺序上传；服务端同名、大小和内容哈希核验是重试依据。 */
export async function uploadDraftAttachments(taskId:string,attachments:PendingAttachment[]){
 if(!attachments.length)return {uploaded:0,failed:0}
 let existing:Row[]
 try{existing=await currentFiles(taskId)}catch(error){for(const item of attachments){item.status='failed';item.error=t('无法核验已有附件，已暂停上传，避免重复。')+(error as Error).message}return {uploaded:0,failed:attachments.length}}
 for(const item of attachments){
  item.status='uploading';delete item.error
  try{
   item.sha256=await fileHash(item.file)
   const found=existing.find(record=>match(record,item))
   if(found){completed(item,found);continue}
   const body=new FormData();body.append('file',item.file);body.append('task_id',taskId);body.append('kind','source');body.append('shared','true');body.append('sensitive','false')
   try{
    const result=await api('/files','POST',body)
    if(!result?.id){existing=await currentFiles(taskId);const confirmed=existing.find(record=>match(record,item));if(!confirmed)throw new Error(t('上传结果未确认，请重试核验'));completed(item,confirmed)}
    else{const record={...result,filename:result.filename||normalizedFilename(item.file),size:result.size??item.file.size,sha256:result.sha256||item.sha256,kind:'source',shared:true,sensitive:false};existing.push(record);completed(item,record)}
   }catch(error){
    // POST可能已经成功而响应丢失；先读回核验，不用第二次POST猜测结果。
    try{existing=await currentFiles(taskId);const confirmed=existing.find(record=>match(record,item));if(confirmed){completed(item,confirmed);continue}}catch{/* 下次保存先重新核验；此次不盲目重发。 */}
    throw error
   }
  }catch(error){item.status='failed';item.error=(error as Error).message||t('上传失败，请重试；已保存草稿和成功附件会保留')}
 }
 return {uploaded:attachments.filter(item=>item.status==='uploaded').length,failed:attachments.filter(item=>item.status!=='uploaded').length}
}
