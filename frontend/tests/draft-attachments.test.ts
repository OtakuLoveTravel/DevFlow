import {beforeEach,afterEach,describe,it,expect,vi} from 'vitest'
import {createHash} from 'node:crypto'
import {createRenderer,h,ssrContextKey,nextTick} from 'vue'
import {createPinia} from 'pinia'
import {ElMessage} from 'element-plus'
import {useWorkspace} from '../src/stores/workspace'
import TasksPanel from '../src/components/TasksPanel.vue'
import {uploadDraftAttachments,type PendingAttachment} from '../src/composables/useDraftAttachments'
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn(),warning:vi.fn(),info:vi.fn()}}))
vi.mock('vue-router',()=>({useRoute:()=>({params:{}}),useRouter:()=>({push:vi.fn()})}))
type Node={children:Node[];parent?:Node;text?:string}
const renderer=createRenderer<Node,Node>({createElement:()=>({children:[]}),createText:text=>({children:[],text}),createComment:()=>({children:[]}),setText:(n,t)=>{n.text=t},setElementText:(n,t)=>{n.text=t},parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{},patchProp:()=>{}})
const flush=async()=>{for(let i=0;i<12;i++)await Promise.resolve();await nextTick()}
const item=(name:string,content='synthetic'):PendingAttachment=>({uid:name,file:new File([content],name),status:'pending'})
const payload={title:'带附件任务',project_id:'p',owner_team_id:'team',execution_mode:'standard',description:'说明',fields:{}}
let stored:any[],draft:any,failName:string,loseResponse:boolean
function response(value:any,status=200){return new Response(JSON.stringify(value),{status})}
async function server(path:any,options?:RequestInit):Promise<Response>{
 const url=String(path),method=options?.method||'GET'
 if(url==='/api/v1/tasks'&&method==='POST'){draft={id:'draft-one',status:'draft',version:1,...JSON.parse(String(options?.body))};return response(draft)}
 if(url==='/api/v1/tasks/draft-one'&&method==='GET')return response(draft)
 if((url==='/api/v1/tasks/draft-one'&&method==='PATCH')||(url==='/api/v1/tasks/draft-one/set_execution_mode'&&method==='POST')){
  const {expected_version,...changes}=JSON.parse(String(options?.body))
  if(expected_version!==draft.version)return response({code:'VERSION_CONFLICT',message:'版本已变更'},409)
  draft={...draft,...changes,version:draft.version+1}
  return response(draft)
 }
 if(url.startsWith('/api/v1/tasks'))return response(draft?[draft]:[])
 if(url.startsWith('/api/v1/files?'))return response(stored)
 if(url==='/api/v1/files'&&method==='POST'){
  const body=options?.body as FormData,file=body.get('file') as File
  if(file.name===failName)return response({code:'UPLOAD_FAILED',message:'合成上传失败'},503)
  const value={id:'file-'+(stored.length+1),task_id:'draft-one',filename:file.name,size:file.size,sha256:createHash('sha256').update(Buffer.from(await file.arrayBuffer())).digest('hex'),kind:body.get('kind'),shared:body.get('shared')==='true',sensitive:body.get('sensitive')==='true'};stored.push(value)
  if(loseResponse){loseResponse=false;throw new TypeError('synthetic response lost')}
  return response(value)
 }
 return response([])
}
function mount(){const pinia=createPinia(),store=useWorkspace(pinia);store.user={id:'u',role:'admin'};store.projects=[{id:'p',name:'项目'}];store.teams=[{id:'team',name:'团队'}];const app=renderer.createApp({...TasksPanel,render:()=>h('div')},{createKey:0});app.provide(ssrContextKey,{modules:new Set()});app.use(pinia);app.directive('loading',{});app.mount({children:[]});return {state:(app as any)._instance.setupState,app}}
const writes=(path:string)=>vi.mocked(fetch).mock.calls.filter(([p,o])=>String(p)===path&&o?.method==='POST')
beforeEach(()=>{stored=[];draft=null;failName='';loseResponse=false;vi.stubGlobal('document',{hidden:false});vi.stubGlobal('fetch',vi.fn(server))})
afterEach(()=>vi.unstubAllGlobals())
describe('新任务附件上传与重试',()=>{
 it('同字段并发编辑停止重试，保留弹窗和附件，不能静默使用新版本覆盖',async()=>{
  const {state,app}=mount();await flush();state.dialog=true
  const queue=[item('ok.txt'),item('retry.txt')]
  failName='retry.txt'
  await state.save(payload,queue)
  draft={...draft,title:'同事的标题',version:2}
  // 先补传一次仍失败，后台读取不能把未展示的标题变成本地基线。
  await state.save(payload,queue)
  failName=''
  await state.save({...payload,title:'我的标题'},queue)
  expect(draft).toMatchObject({title:'同事的标题',version:2})
  expect(state.dialog).toBe(true)
  expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('同一项'))
  expect(queue.map(row=>row.status)).toEqual(['uploaded','failed'])
  expect(vi.mocked(fetch).mock.calls.filter(([,o])=>o?.method==='PATCH')).toHaveLength(0)
  await state.save({...payload,title:'同事的标题'},queue)
  expect(draft.version).toBe(2)
  expect(stored).toHaveLength(2)
  expect(writes('/api/v1/tasks')).toHaveLength(1)
  app.unmount()
 })
 it('只补传或修改不同字段时保留同事修改，不重复建单',async()=>{
  for(const fileOnly of [true,false]){
   const {state,app}=mount();await flush();state.dialog=true
   failName='retry-'+fileOnly+'.txt'
   const queue=[item(failName)]
   await state.save(payload,queue)
   draft={...draft,title:'同事的标题',version:2}
   failName=''
   await state.save(fileOnly?payload:{...payload,description:'补充说明'},queue)
   expect(draft).toMatchObject({title:'同事的标题',description:fileOnly?'说明':'补充说明',version:fileOnly?2:3})
   expect(state.dialog).toBe(false)
   app.unmount()
  }
  expect(writes('/api/v1/tasks')).toHaveLength(2)
 })
 it('读回后又有人保存时版本冲突，下一次也不能覆盖对方或续写已发布单',async()=>{
  const {state,app}=mount();await flush();state.dialog=true
  const queue=[item('b.txt')];failName='b.txt'
  await state.save(payload,queue);failName=''
  vi.mocked(fetch).mockImplementationOnce(async()=>{
   const previous=response(draft)
   draft={...draft,title:'刚刚更新',version:2}
   return previous
  })
  const edited={...payload,title:'本地标题'}
  await state.save(edited,queue)
  await state.save(edited,queue)
  draft={...draft,status:'todo',version:3}
  await state.save(edited,queue)
  expect(draft.title).toBe('刚刚更新')
  expect(vi.mocked(fetch).mock.calls.filter(([,o])=>o?.method==='PATCH')).toHaveLength(1)
  expect(state.dialog).toBe(true)
  expect(stored).toHaveLength(0)
  app.unmount()
 })
 it('执行方式已改而正文失败，下一次只重试正文',async()=>{
  const {state,app}=mount();await flush();state.dialog=true
  const queue=[item('b.txt')];failName='b.txt'
  await state.save(payload,queue);failName=''
  const edited={...payload,execution_mode:'remote',title:'修订标题'}
  vi.mocked(fetch).mockImplementationOnce(server).mockImplementationOnce(server)
   .mockResolvedValueOnce(response({message:'保存失败'},503))
  await state.save(edited,queue)
  expect(draft).toMatchObject({execution_mode:'remote',title:payload.title,version:2})
  await state.save(edited,queue)
  expect(writes('/api/v1/tasks/draft-one/set_execution_mode')).toHaveLength(1)
  expect(draft).toMatchObject({title:'修订标题',version:3})
  expect(state.dialog).toBe(false)
  app.unmount()
 })
 it('同批同名等长且修改时间相同的文件按实际内容去重，响应丢失与再次保存都不重传',async()=>{
  const queue:PendingAttachment[]=['x,1','x,2','x,1'].map((content,index)=>({
   uid:String(index),file:new File([content],'data.csv',{lastModified:1700000000000}),status:'pending'
  }))
  loseResponse=true
  await uploadDraftAttachments('draft-one',queue)
  expect(queue.map(item=>item.fileId)).toEqual(['file-1','file-2','file-1'])
  expect(stored.map(row=>row.sha256)).toEqual(['x,1','x,2'].map(value=>createHash('sha256').update(value).digest('hex')))
  await uploadDraftAttachments('draft-one',queue)
  expect(writes('/api/v1/files')).toHaveLength(2)
  expect(queue.map(item=>item.status)).toEqual(['uploaded','uploaded','uploaded'])
 })
 it('内网 HTTP 无 subtle 时仍按完整 SHA-256 核验内容和丢失的上传响应',async()=>{
  vi.stubGlobal('crypto',{getRandomValues:crypto.getRandomValues.bind(crypto)})
  loseResponse=true
  const queue=[item('报告.txt','本周甲')]
  expect(await uploadDraftAttachments('draft-one',queue)).toEqual({uploaded:1,failed:0})
  expect(queue[0].sha256).toBe(createHash('sha256').update('本周甲').digest('hex'))
  await uploadDraftAttachments('draft-one',[item('报告.txt','本周甲'),item('报告.txt','本周乙')])
  expect(writes('/api/v1/files')).toHaveLength(2)
 })
 it('先保存一次草稿，再顺序上传文档和剪贴板图片，正确设置source权限',async()=>{const {state,app}=mount();await flush();state.dialog=true;const queue=[item('需求.txt'),item('clipboard.png','synthetic-image')];await state.save(payload,queue);expect(writes('/api/v1/tasks')).toHaveLength(1);expect(writes('/api/v1/files')).toHaveLength(2);expect(queue.map(row=>row.status)).toEqual(['uploaded','uploaded']);for(const [,o] of writes('/api/v1/files')){const body=o?.body as FormData;expect(body.get('task_id')).toBe('draft-one');expect(body.get('kind')).toBe('source');expect(body.get('shared')).toBe('true');expect(body.get('sensitive')).toBe('false')}expect(state.dialog).toBe(false);expect(state.selected).toBe('draft-one');app.unmount()})
 it('部分失败保留弹窗与原草稿，重试更新表单但只补失败文件',async()=>{const {state,app}=mount();await flush();state.dialog=true;const queue=[item('a.txt'),item('b.txt')];failName='b.txt';await state.save(payload,queue);expect(state.dialog).toBe(true);expect(state.savedDraft.id).toBe('draft-one');expect(queue.map(row=>row.status)).toEqual(['uploaded','failed']);failName='';await state.save({...payload,title:'修订标题'},queue);expect(writes('/api/v1/tasks')).toHaveLength(1);expect(writes('/api/v1/files')).toHaveLength(3);const patch=vi.mocked(fetch).mock.calls.find(([,o])=>o?.method==='PATCH')!;expect(JSON.parse(String(patch[1]?.body))).toEqual({title:'修订标题',expected_version:1});expect(queue.map(row=>row.status)).toEqual(['uploaded','uploaded']);expect(state.dialog).toBe(false);app.unmount()})
 it('上传成功但响应丢失时核验服务器sha256，不重复上传同内容文件',async()=>{loseResponse=true;const queue=[item('copy.txt')];const result=await uploadDraftAttachments('draft-one',queue);expect(result.failed).toBe(0);expect(queue[0]?.status).toBe('uploaded');expect(writes('/api/v1/files')).toHaveLength(1);await uploadDraftAttachments('draft-one',queue);expect(writes('/api/v1/files')).toHaveLength(1)})
 it('同名称同大小但不同内容不误判成功，多个队列相同文件稳定跳过',async()=>{await uploadDraftAttachments('draft-one',[item('same.txt','AAAA')]);await uploadDraftAttachments('draft-one',[item('same.txt','BBBB')]);expect(writes('/api/v1/files')).toHaveLength(2);await uploadDraftAttachments('draft-one',[item('same.txt','AAAA')]);expect(writes('/api/v1/files')).toHaveLength(2)})
 it('取消失败上传后保留已保存草稿及成功附件，新建时清理重试状态',async()=>{const {state,app}=mount();await flush();state.dialog=true;failName='b.txt';await state.save(payload,[item('a.txt'),item('b.txt')]);await state.cancelDraft();expect(state.dialog).toBe(false);expect(state.savedDraft).toBeNull();expect(state.rows.some((row:any)=>row.id==='draft-one')).toBe(true);expect(stored).toHaveLength(1);expect(vi.mocked(fetch).mock.calls.some(([,o])=>o?.method==='DELETE')).toBe(false);state.openNewDraft();expect(state.savedDraft).toBeNull();expect(state.dialog).toBe(true);app.unmount()})
 it('保存忙碌时重复点击与取消均不再创建草稿',async()=>{const {state,app}=mount();await flush();state.dialog=true;let resolve!:(value:Response)=>void;vi.mocked(fetch).mockImplementationOnce(()=>new Promise(r=>resolve=r));const first=state.save(payload,[]);await state.save(payload,[]);await state.cancelDraft();expect(state.dialog).toBe(true);expect(writes('/api/v1/tasks')).toHaveLength(1);resolve(response({id:'draft-one',status:'draft',version:1,...payload}));await first;expect(state.dialog).toBe(false);app.unmount()})
 it('初始附件清单读取失败时不盲目重传，保留可重试状态',async()=>{vi.mocked(fetch).mockImplementationOnce(async()=>response({message:'清单不可用'},503));const queue=[item('a.txt')];const result=await uploadDraftAttachments('draft-one',queue);expect(result.failed).toBe(1);expect(queue[0]?.status).toBe('failed');expect(writes('/api/v1/files')).toHaveLength(0)})
})
