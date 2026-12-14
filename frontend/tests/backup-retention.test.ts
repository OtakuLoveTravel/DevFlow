import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest'
import {createRenderer,h,nextTick,ssrContextKey} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import BackupRecords from '../src/components/BackupRecords.vue'
import RetentionSettings from '../src/components/RetentionSettings.vue'
import BackupSettings from '../src/components/BackupSettings.vue'

vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn(),warning:vi.fn(),info:vi.fn()},ElMessageBox:{}}))
const renderer=createRenderer<any,any>({
 createElement:()=>({}),createText:()=>({}),createComment:()=>({}),parentNode:()=>null,nextSibling:()=>null,
 setText:()=>{},setElementText:()=>{},insert:()=>{},remove:()=>{},patchProp:()=>{}
})
const reply=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status})
const backup={id:'snapshot',created_at:'2026-12-14T01:02:03Z',file_count:1,import_source_count:0}
const permanent={audit_retention_days:null,file_retention_days:null}
const stats={...permanent,backup_bytes:1024,backup_total_bytes:3456,cleanup_history:[]}
const flush=async()=>{for(let n=0;n<25;n++)await Promise.resolve();await nextTick()}
async function mount(component:any,props:any={},role='admin'){
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'admin',role}
 const app=renderer.createApp({...component,render:()=>h('div')},props)
 app.use(pinia).provide(ssrContextKey,{modules:new Set()})
 app.mount({})
 await flush()
 return {state:(app as any)._instance.setupState,app,store}
}
beforeEach(()=>vi.stubGlobal('fetch',vi.fn(async path=>reply(String(path).endsWith('/status')?stats:[backup]))))
afterEach(()=>{vi.restoreAllMocks();vi.unstubAllGlobals()})

describe('应用备份空间与附件',()=>{
 it('区分最新和全部应用备份占用，点击数量后才读取所选备份的附件',async()=>{
  const {state,app}=await mount(BackupSettings)
  expect(state.metrics).toContainEqual(['最新备份占用','1.0 KiB'])
  expect(state.metrics).toContainEqual(['全部备份占用','3.4 KiB'])
  const item={id:'f',filename:'任务检查.xlsx',tasks:['任务甲','任务乙'],size:5,created_at:'2026-12-12'}
  vi.mocked(fetch).mockClear().mockResolvedValueOnce(reply([item]))
  await state.openFiles()
  expect(vi.mocked(fetch).mock.calls[0]?.[0]).toBe('/api/v1/operations/backups/snapshot/files')
  expect(state.files).toEqual([item])
  app.unmount()
 })
})

it('附件请求迟到不重开已关闭的明细，也不覆盖新的结果',async()=>{
 const {state,app}=await mount(BackupSettings)
 let finish!:(response:Response)=>void
 vi.mocked(fetch).mockImplementationOnce(()=>new Promise(resolve=>finish=resolve))
 const first=state.openFiles()
 state.closeFiles()
 vi.mocked(fetch).mockResolvedValueOnce(reply([{id:'new'}]))
 await state.openFiles()
 finish(reply([{id:'old'}]))
 await first
 expect(state.files).toEqual([{id:'new'}])
 app.unmount()
})

it.each([false,true])('按实际时刻排序后分页，清理历史最多 100 条，history=%s',async history=>{
 const rows=Array.from({length:108},(_,i)=>({id:i,created_at:new Date(1733000000000-i*60000).toISOString()}))
 const {state,app}=await mount(BackupRecords,{rows,history})
 expect(state.pagedRows[0].id).toBe(0)
 state.page=3
 state.toggleTime()
 expect(state.page).toBe(1)
 expect(state.pagedRows[0].id).toBe(history?99:107)
 state.toggleTime()
 expect(state.pagedRows[0].id).toBe(0)
 app.unmount()
})

const proposal={audits:3,files:1,backups:2,bytes:2048,token:'preview-token'}
describe('保留和手动清理',()=>{
 it('两项策略均支持预设和自定义，保存后回显对应选项与天数',async()=>{
  const {state,app}=await mount(RetentionSettings,{stats})
  expect(state.presets).toEqual(['30','90','180','365'])
  for(const key of ['audit_retention_days','file_retention_days']){
   for(const preset of state.presets){
    state.setPeriod(key,preset)
    expect(state.form[key]).toBe(preset)
    expect(state.custom[key]).toBe(false)
   }
   state.setPeriod(key,'permanent')
   expect(state.form[key]).toBeNull()
   state.setPeriod(key,'custom')
   expect(state.form[key]).toBe('')
   expect(state.custom[key]).toBe(true)
  }
  state.form.audit_retention_days='301'
  state.setPeriod('file_retention_days','90')
  const saved={audit_retention_days:301,file_retention_days:90}
  vi.mocked(fetch).mockResolvedValueOnce(reply(saved))
  await state.save()
  expect(JSON.parse(String(vi.mocked(fetch).mock.calls[0]?.[1]?.body))).toEqual(saved)
  app.unmount()
  const loaded=await mount(RetentionSettings,{stats:{...stats,...saved}})
  expect({...loaded.state.form}).toEqual({audit_retention_days:'301',file_retention_days:'90'})
  expect({...loaded.state.custom}).toEqual({audit_retention_days:true,file_retention_days:false})
  expect(loaded.state.dirty).toBe(false)
  loaded.app.unmount()
 })
 it('永久保留提交 null，天数需为 1 到 36500 的整数，未保存的策略不能触发清理',async()=>{
  const onRefresh=vi.fn()
  const {state,app}=await mount(RetentionSettings,{stats,onRefresh})
  expect({...state.form}).toEqual(permanent)
  for(const value of ['','0','-1','1.2','36501','1e2']){
   state.form.file_retention_days=value
   expect(state.valid).toBe(false)
   await state.save()
  }
  state.form.file_retention_days='36500'
  await state.previewCleanup()
  expect(fetch).not.toHaveBeenCalled()
  vi.mocked(fetch).mockResolvedValueOnce(reply({...permanent,file_retention_days:36500}))
  await Promise.all([state.save(),state.save()])
  expect(fetch).toHaveBeenCalledOnce()
  const [path,request]=vi.mocked(fetch).mock.calls[0]!
  expect(path).toBe('/api/v1/operations/retention')
  expect(request?.method).toBe('PUT')
  expect(JSON.parse(String(request?.body))).toEqual({...permanent,file_retention_days:36500})
  expect(onRefresh).toHaveBeenCalledOnce()
  app.unmount()
 })
 it('保留策略失败保留输入，改回永久会清空天数',async()=>{
  const {state,app}=await mount(RetentionSettings,{stats:{...stats,audit_retention_days:7}})
  expect(state.form.audit_retention_days).toBe('7')
  state.form.audit_retention_days='1'
  vi.mocked(fetch).mockResolvedValueOnce(reply({message:'保存失败'},409))
  await state.save()
  expect(state.error).toBe('保存失败')
  expect(state.form.audit_retention_days).toBe('1')
  state.form.audit_retention_days=null
  vi.mocked(fetch).mockResolvedValueOnce(reply(permanent))
  await state.save()
  expect(JSON.parse(String(vi.mocked(fetch).mock.calls[1]?.[1]?.body))).toEqual(permanent)
  app.unmount()
 })
 it('点击手动清理只预览，取消使令牌失效，确认只提交最近一次令牌并刷新',async()=>{
  const onRefresh=vi.fn()
  const {state,app}=await mount(RetentionSettings,{stats,onRefresh})
  await state.confirmCleanup()
  expect(fetch).not.toHaveBeenCalled()
  vi.mocked(fetch).mockResolvedValueOnce(reply(proposal))
  await Promise.all([state.previewCleanup(),state.previewCleanup()])
  expect(fetch).toHaveBeenCalledOnce()
  const [path,request]=vi.mocked(fetch).mock.calls[0]!
  expect(path).toBe('/api/v1/operations/cleanup/preview')
  expect(request?.method).toBe('POST')
  expect(request?.body).toBeUndefined()
  state.closeCleanup()
  await state.confirmCleanup()
  expect(fetch).toHaveBeenCalledOnce()
  vi.mocked(fetch).mockResolvedValueOnce(reply({...proposal,token:'new'})).mockResolvedValueOnce(reply(proposal))
  await state.previewCleanup()
  await Promise.all([state.confirmCleanup(),state.confirmCleanup()])
  expect(fetch).toHaveBeenCalledTimes(3)
  const [execute,body]=vi.mocked(fetch).mock.calls[2]!
  expect(execute).toBe('/api/v1/operations/cleanup')
  expect(body?.method).toBe('POST')
  expect(JSON.parse(String(body?.body))).toEqual({token:'new'})
  expect(onRefresh).toHaveBeenCalledOnce()
  expect(state.preview).toBeNull()
  app.unmount()
 })
 it('无法复用冲突令牌，不清理空名单、无效统计或无令牌的预览',async()=>{
  const {state,app}=await mount(RetentionSettings,{stats})
  vi.mocked(fetch).mockResolvedValueOnce(reply(proposal)).mockResolvedValueOnce(reply({message:'范围已变化'},409))
  await state.previewCleanup();await state.confirmCleanup();await state.confirmCleanup()
  expect(state.preview).toBeNull()
  expect(state.cleanupError).toContain('范围已变化')
  expect(fetch).toHaveBeenCalledTimes(2)
  for(const data of [{...proposal,audits:0,files:0,backups:0,bytes:0},{...proposal,files:-1},{...proposal,token:''}]){
   vi.mocked(fetch).mockClear().mockResolvedValueOnce(reply(data))
   await state.previewCleanup();await state.confirmCleanup()
   expect(fetch).toHaveBeenCalledOnce()
   expect(state.hasCandidates).toBe(false)
  }
  app.unmount()
 })
 it('记录已清理但磁盘清理失败时，刷新占用和历史，不能再次提交同一预览',async()=>{
  const onRefresh=vi.fn()
  const {state,app}=await mount(RetentionSettings,{stats,onRefresh})
  vi.mocked(fetch).mockResolvedValueOnce(reply(proposal)).mockResolvedValueOnce(
   reply({code:'CLEANUP_FAILED',message:'记录已清理，磁盘文件未完全删除，请核对存储'},500))
  await state.previewCleanup()
  await state.confirmCleanup()
  await state.confirmCleanup()
  expect(onRefresh).toHaveBeenCalledOnce()
  expect(state.cleanupOpen).toBe(false)
  expect(state.preview).toBeNull()
  expect(fetch).toHaveBeenCalledTimes(2)
  app.unmount()
 })
 it('非管理员不能读取附件、修改策略或预览清理',async()=>{
  const panel=await mount(BackupSettings,{},'viewer')
  const policy=await mount(RetentionSettings,{stats},'manager')
  panel.state.latest=backup
  await panel.state.openFiles()
  policy.state.form.audit_retention_days='30'
  await policy.state.save()
  policy.state.reset()
  await policy.state.previewCleanup()
  await policy.state.confirmCleanup()
  expect(fetch).not.toHaveBeenCalled()
  panel.app.unmount();policy.app.unmount()
 })
})
