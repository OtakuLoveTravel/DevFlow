import {createRenderer,createSSRApp,h,nextTick,reactive,ssrContextKey} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {createPinia} from 'pinia'
import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest'
import ElementPlus,{ElMessage,ElMessageBox,ID_INJECTION_KEY,ZINDEX_INJECTION_KEY} from 'element-plus'
import BackupSettings from '../src/components/BackupSettings.vue'
import BackupRestoreDialog from '../src/components/BackupRestoreDialog.vue'
import SettingsPanel from '../src/components/SettingsPanel.vue'
import {useWorkspace} from '../src/stores/workspace'

async function settings(role:string){
 const pinia=createPinia()
 useWorkspace(pinia).user={id:'actor',role}
 const app=createSSRApp(SettingsPanel,{initialTab:'operations'})
 app.use(pinia).use(ElementPlus)
 app.provide(ID_INJECTION_KEY,{prefix:712,current:0})
 app.provide(ZINDEX_INJECTION_KEY,{current:0})
 return renderToString(app)
}
it('管理员只管理最新备份，不再出现全量历史筛选和分页',async()=>{
 const html=await settings('admin')
 expect(html.includes('最近7天')).toBe(false)
 expect(html.includes('el-pagination')).toBe(false)
 expect(html.includes('最新备份')).toBe(true)
 expect(html.includes('创建在线备份')).toBe(true)
})
it.each(['member','viewer','manager'])('%s 不能借初始页签进入运维设置',async role=>{
 const html=await settings(role)
 expect(html.includes('运行与备份')).toBe(false)
 expect(html.includes('创建在线备份')).toBe(false)
})

const renderer=createRenderer<any,any>({
 createElement:()=>({}),createText:()=>({}),createComment:()=>({}),parentNode:()=>null,nextSibling:()=>null,
 setText:()=>{},setElementText:()=>{},insert:()=>{},remove:()=>{},patchProp:()=>{}
})
const response=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status})
const row={id:'backup-1',created_at:'2026-12-14T07:00:00Z',file_count:0,import_source_count:2}
const trial={verified:true,backup_id:'backup-1',projects:1,tasks:40,users:8,files:0,import_sources:2,report_snapshots:4}
const manifest={database_sha256:'校验摘要无需显示',files:[{storage_key:'隐藏的附件路径'}],import_sources:[]}
const flush=async()=>{for(let n=0;n<25;n++)await Promise.resolve();await nextTick()}
const writes=()=>vi.mocked(fetch).mock.calls.filter(([,init])=>init?.method==='POST')
async function mount(component:any,role='admin'){
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'actor',role}
 const props=reactive(component===BackupRestoreDialog?{backupId:row.id,createdAt:row.created_at}:{})
 const probe={...component,render:()=>h('div')}
 const app=renderer.createApp({render:()=>h(probe,{...props})})
 app.use(pinia).provide(ssrContextKey,{modules:new Set()})
 app.mount({})
 await flush()
 return {state:(app as any)._instance.subTree.component.setupState,app,props}
}

describe('备份与隔离试恢复',()=>{
 beforeEach(()=>{
  vi.stubGlobal('fetch',vi.fn(async path=>response(String(path).endsWith('/status')?
    {database:'SQLite WAL',latest_backup:{...row,manifest}}:[row,{id:'old'}])))
  vi.spyOn(ElMessage,'success').mockImplementation(vi.fn())
  vi.spyOn(ElMessage,'info').mockImplementation(vi.fn())
  vi.spyOn(ElMessage,'error').mockImplementation(vi.fn())
  vi.spyOn(ElMessage,'warning').mockImplementation(vi.fn())
 })
 afterEach(()=>{vi.restoreAllMocks();vi.unstubAllGlobals()})
 it('恢复完整卷后团队页面只显示可见计数，原普通团队保留摘要',async()=>{
  const {state,app}=await mount(BackupSettings)
  const business={files:{count:1},tasks:{count:2}}
  vi.mocked(fetch).mockResolvedValueOnce(response({backup_id:'point',business_scope:'team',business,quarantined:{opc_pilots:1}}))
  await state.checkRecovery('preview','point')
  expect(state.teamCountsOnly).toBe(true)
  expect(state.isolatedItems.opc_pilots).toEqual(['一人公司试点资格','Solo workspace access'])
  vi.mocked(fetch).mockResolvedValueOnce(response({backup_id:'ordinary',business:{files:{count:1,sha256:'digest'}}}))
  await state.checkRecovery('preview','ordinary')
  expect(state.teamCountsOnly).toBe(false)
  app.unmount()
 })
 it('只展示最新摘要和文件总数，旧清单及个人路径不进入指标',async()=>{
  const {state,app}=await mount(BackupSettings)
  expect(state.latest).toEqual({id:row.id,created_at:row.created_at,files:0,imports:2})
  expect(state.stats).toEqual({database:'SQLite WAL'})
  expect(state.summarize({id:'old',manifest})).toMatchObject({files:1,imports:0})
  expect(state.selectedId).toBe('')
  expect(writes()).toHaveLength(0)
  app.unmount()
 })
 it('拒绝目录与标识不一致或不能直接用于命令的记录',async()=>{
  const {state,app}=await mount(BackupSettings)
  expect(()=>state.summarize({...row,storage_key:'different'})).toThrow()
  expect(()=>state.summarize({...row,id:'../other'})).toThrow()
  expect(()=>state.summarize({...row,id:'backup | command'})).toThrow()
  app.unmount()
 })
 it('备份替代先确认，取消无写入，并发点击只创建一次且刷新所选记录',async()=>{
  const {state,app}=await mount(BackupSettings)
  const confirm=vi.spyOn(ElMessageBox,'confirm').mockRejectedValueOnce('cancel').mockResolvedValue('confirm')
  await state.createBackup()
  expect(writes()).toHaveLength(0)
  state.selectedId=row.id
  vi.mocked(fetch).mockResolvedValueOnce(response({id:'backup-2'}))
   .mockResolvedValueOnce(response({})).mockResolvedValueOnce(response([{...row,id:'backup-2'}]))
  await Promise.all([state.createBackup(),state.createBackup()])
  expect(confirm).toHaveBeenCalledTimes(2)
  expect(writes().map(([path])=>path)).toEqual(['/api/v1/operations/backup'])
  expect(state.selectedId).toBe('')
  expect(state.latest.id).toBe('backup-2')
  app.unmount()
 })
 it('旧副本清理失败时明确提示新备份仍然可用',async()=>{
  const {state,app}=await mount(BackupSettings)
  vi.spyOn(ElMessageBox,'confirm').mockResolvedValue('confirm')
  vi.mocked(fetch).mockResolvedValueOnce(response({id:'backup-2',cleanup_pending:true}))
   .mockResolvedValueOnce(response({})).mockResolvedValueOnce(response([{...row,id:'backup-2'}]))
  await state.createBackup()
  expect(ElMessage.warning).toHaveBeenCalledWith(expect.stringContaining('新备份已创建'))
  expect(ElMessage.error).not.toHaveBeenCalled()
  expect(state.latest.id).toBe('backup-2')
  app.unmount()
 })
 it('只在点击后向所选备份发起一次无请求体的试恢复，核对命令和统计',async()=>{
  const {state,app}=await mount(BackupRestoreDialog)
  expect(state.result).toBeNull()
  expect(fetch).not.toHaveBeenCalled()
  expect(state.command).toBe('.venv/bin/python scripts/restore.py ./data/backups/backup-1 ../devflow-restored-backup-1')
  vi.mocked(fetch).mockResolvedValueOnce(response(trial))
  await Promise.all([state.preview(),state.preview()])
  expect(writes()).toHaveLength(1)
  expect(writes()[0]![0]).toBe('/api/v1/operations/backups/backup-1/restore-preview')
  expect(writes()[0]![1]?.body).toBeUndefined()
  expect(state.result).toEqual(trial)
  app.unmount()
 })
 it('换到另一份备份会丢弃迟到的校验结果，重试失败也不显示上次的成功信息',async()=>{
  const {state,app,props}=await mount(BackupRestoreDialog)
  let finish!:(r:Response)=>void
  vi.mocked(fetch).mockImplementationOnce(()=>new Promise(resolve=>finish=resolve))
  const pending=state.preview()
  props.backupId='backup-2'
  await nextTick()
  const newer={...trial,backup_id:'backup-2',files:5}
  vi.mocked(fetch).mockResolvedValueOnce(response(newer))
  await state.preview()
  finish(response(trial));await pending
  expect(state.result).toEqual(newer)
  expect(state.command).not.toContain('backup-1')
  for(const data of [trial,{...newer,verified:false},{...newer,users:null}]){
   vi.mocked(fetch).mockResolvedValueOnce(response(data))
   await state.preview()
   expect(state.result).toBeNull()
   expect(state.error).toBeTruthy()
  }
  vi.mocked(fetch).mockResolvedValueOnce(response({message:'备份已替换'},409))
  await state.preview()
  expect(state.error).toContain('备份已替换')
  expect(state.verifying).toBe(false)
  app.unmount()
 })
 it('HTTP 无剪贴板接口时用可选中文本复制，浏览器拒绝时保留手工复制',async()=>{
  const {state,app}=await mount(BackupRestoreDialog)
  vi.stubGlobal('navigator',{})
  const execCommand=vi.fn().mockReturnValueOnce(true).mockReturnValueOnce(false)
  vi.stubGlobal('document',{execCommand})
  const select=vi.fn()
  state.commandField={focus:vi.fn(),select}
  await state.copyCommand()
  expect(execCommand).toHaveBeenCalledWith('copy')
  expect(ElMessage.success).toHaveBeenCalledOnce()
  await state.copyCommand()
  expect(select).toHaveBeenCalledTimes(2)
  expect(ElMessage.info).toHaveBeenCalledOnce()
  app.unmount()
 })
 it('非管理员不请求状态、创建备份或执行恢复校验',async()=>{
  const settings=await mount(BackupSettings,'viewer')
  const dialog=await mount(BackupRestoreDialog,'member')
  await settings.state.createBackup()
  await dialog.state.preview()
  expect(fetch).not.toHaveBeenCalled()
  settings.app.unmount();dialog.app.unmount()
 })
})
