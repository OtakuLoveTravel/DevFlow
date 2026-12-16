import {it,expect,vi} from 'vitest'
import {createSSRApp} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {locale} from '../src/i18n'
import MaterialDrafts from '../src/components/MaterialDrafts.vue'
import KnowledgePanel from '../src/components/KnowledgePanel.vue'
import FlowEditor from '../src/components/FlowEditor.vue'
import {useContent} from '../src/content06'
import {api} from '../src/api/client'

vi.mock('../src/api/client',()=>({api:vi.fn()}))

const ctx={project_id:'p1',actor_id:'a',manager:false,teams:[],customers:[],members:[],batches:[]}
it('中英材料、知识和流程入口按角色展示，渲染不提交',async()=>{
  const original=locale.value
  try{
    for(const lang of ['zh-CN','en-US'] as const){
      locale.value=lang
      const en=lang==='en-US'
      expect(await renderToString(createSSRApp(MaterialDrafts,{ctx}))).toContain(en?'Find tasks':'整理待办')
      expect(await renderToString(createSSRApp(KnowledgePanel,{ctx}))).toContain(en?'Export published results':'导出已发布结果')
      const admin=await renderToString(createSSRApp(FlowEditor,{ctx:{...ctx,manager:true}}))
      const member=await renderToString(createSSRApp(FlowEditor,{ctx}))
      expect(admin).toContain(en?'Save revision':'保存新版本')
      expect(member).not.toContain(en?'Save revision':'保存新版本')
    }
    expect(api).not.toHaveBeenCalled()
  }finally{locale.value=original}
})
it('重试复用请求号，成功后新操作换号，预演不生成请求号',async()=>{
  const {call}=useContent()
  const post=vi.mocked(api)
  post.mockRejectedValueOnce(new Error('offline')).mockResolvedValue({})
  await expect(call('save_flow',{name:'test'},true)).rejects.toThrow('offline')
  await call('save_flow',{name:'test'},true)
  await call('save_flow',{name:'test'},true)
  await call('simulate_flow',{})
  const bodies=post.mock.calls.map(req=>req[2] as Record<string,string>)
  expect(bodies[0].request_id).toBeTruthy()
  expect(bodies[0]).toEqual(bodies[1])
  expect(bodies[1].request_id).not.toBe(bodies[2].request_id)
  expect(bodies[3]).not.toHaveProperty('request_id')
})

it('普通建单仅在已选客户下展示检索，不自动发送标题',async()=>{
  const {default:Suggestions}=await import('../src/components/TaskSuggestions.vue')
  vi.mocked(api).mockClear()
  for(const customer of ['','a']){
    const html=await renderToString(createSSRApp(Suggestions,{project:'p1',customer,title:'导出乱码'}))
    expect(html.includes('导出乱码')).toBe(Boolean(customer))
  }
  expect(api).not.toHaveBeenCalled()
})

async function exerciseWorkspace(scenario:'materials'|'knowledge'){
 const {createRenderer,ssrContextKey,nextTick}=await import('vue')
 const {default:Feature06}=await import('../src/components/Feature06.vue')
 const mock=vi.mocked(api).mockReset()
 mock.mockImplementation(async (path,_,body)=>{
   if(path==='/feature-06')return [{id:'p1',name:'Demo'},{id:'p2',name:'Second'}]
   if(path.endsWith('/options'))return {...ctx,project_id:(body as any).project_id,teams:[{id:'team1',name:'Demo'}]}
   if(path==='/files')return {id:'f',filename:'demo.txt'}
   if(path.endsWith('/extract_material'))return {source_digest:'a'.repeat(64),items:[
     {line:1,title:'周五前修复导出乱码',original:'周五前修复导出乱码',location:'minutes · 1',after:[],type:'bug',warnings:[]},
     {line:2,title:'核对移动端验收入口',original:'核对移动端验收入口',location:'minutes · 2',after:[1],type:'development',warnings:[]}
   ]}
   return {items:[]}
 })
 // Render Vue event handlers in memory. No browser, network or task storage.
 type Host={options:Host[];tag:string;text:string;props:Record<string,any>;children:Host[];parent?:Host;addEventListener:()=>void;getRootNode:()=>object}
 const host=(tag:string,text=''):Host=>({tag,text,props:{},children:[],get options(){return this.children},addEventListener:()=>{},getRootNode:()=>({})})
 const renderer=createRenderer<Host,Host>({
  createElement:tag=>host(tag),createText:text=>host('#',text),createComment:()=>host('!'),
  setText:(n,text)=>{n.text=text},setElementText:(n,text)=>{n.text=text},
  insert:(n,p,anchor)=>{n.parent=p;p.children.splice(anchor?p.children.indexOf(anchor):p.children.length,0,n)},
  remove:n=>{if(n.parent)n.parent.children=n.parent.children.filter(c=>c!==n)},
  patchProp:(n,key,_,v)=>{n.props[key]=v;(n as any)[key]=v},
  parentNode:n=>n.parent??null,nextSibling:n=>n.parent?.children[n.parent.children.indexOf(n)+1]??null
 })
 const root=host('root')
 const nodes=(n:Host):Host[]=>[n,...n.children.flatMap(nodes)]
 const get=(tag:string,text?:string)=>nodes(root).find(n=>n.tag===tag&&(!text||n.text===text))
 const click=async(text:string)=>{get('button',text)!.props.onClick();await nextTick()}
 // Vitest loads SSR-only SFCs. Compile the same local templates for this in-memory renderer.
 const {parse,compileScript,compileTemplate}=await import('vue/compiler-sfc')
 const vue=await import('vue')
 const {readFileSync}=await import('node:fs')
 const components=['Feature06','FeatureWorkspace','MaterialDrafts','KnowledgePanel','FlowEditor','OfficeTemplates']
 const restore:(()=>void)[]=[]
 for(const name of components){
  const component=(await import(`../src/components/${name}.vue`)).default
  const filename=name+'.vue'
  const {descriptor}=parse(readFileSync(new URL('../src/components/'+filename,import.meta.url),'utf8'),{filename})
  const script=compileScript(descriptor,{id:name})
  const {code}=compileTemplate({id:name,filename,source:descriptor.template!.content,compilerOptions:{mode:'function',bindingMetadata:script.bindings}})
  const original=component.render
  restore.push(()=>{component.render=original})
  component.render=new Function('Vue',code)(vue)
 }
 const app=renderer.createApp(Feature06)
 const {routerKey}=await import('vue-router')
 const removeGuard=vi.fn()
 let leave!:(to:{path:string},from:{path:string})=>boolean
 app.provide(routerKey,{beforeEach:(guard:typeof leave)=>{leave=guard;return removeGuard}} as any)
 const confirm=vi.fn(()=>false)
 const events=new EventTarget()
 const unload=()=>!events.dispatchEvent(new Event('beforeunload',{cancelable:true}))
 const leavePage=()=>leave({path:'/mine'},{path:'/feature-06'})
 vi.stubGlobal('Document',Object)
 vi.stubGlobal('window',Object.assign(events,{confirm}))
 const prev=locale.value
 locale.value='zh-CN'
 app.provide(ssrContextKey,{modules:new Set()})
 try{
  app.mount(root)
  await vi.waitFor(()=>expect(get('button','整理待办')).toBeTruthy())
  if(scenario==='knowledge'){
    const state=(app as any)._instance.setupState
    state.ctx.manager=true
    const rows=['one','two'].map(id=>({id,author:'b',source_id:id,title:id,state:'draft',version:1,source_version:1,feedback:[]}))
    const flow={id:'flow',name:'已保存',enabled:true,version:1,nodes:[] as any[]}
    mock.mockImplementation(async path=>{
      if(path.endsWith('knowledge_inbox')||path.endsWith('search_knowledge'))return {items:rows}
      if(path.endsWith('list_flows'))return {items:[flow]}
      if(path.endsWith('save_flow'))return {id:'flow'}
      if(path.endsWith('review_knowledge')||path.endsWith('save_knowledge_draft'))return {version:2}
      return {items:[]}
    })
    await click('查解决办法')
    await vi.waitFor(()=>expect(state.knowledge.busy).toBe(false))
    const knowledge=state.knowledge.$.setupState
    await knowledge.search(true)
    expect(leavePage()).toBe(true)
    expect(unload()).toBe(false)
    knowledge.edits.one.note='第一条独立意见'
    knowledge.edits.one.days=30
    knowledge.edits.two.note='第二条'
    await knowledge.review('two','publish')
    expect(mock).toHaveBeenCalledWith('/feature-06/review_knowledge','POST',expect.objectContaining({entry_id:'two',days:90,note:'第二条'}))
    expect(knowledge.edits.one).toEqual({note:'第一条独立意见',days:30})
    expect(knowledge.edits.two.note).toBe('')
    expect(unload()).toBe(true)
    await knowledge.review('one','publish')
    expect(mock).toHaveBeenCalledWith('/feature-06/review_knowledge','POST',expect.objectContaining({entry_id:'one',days:30,note:'第一条独立意见'}))
    expect(unload()).toBe(false)
    knowledge.edit(rows[0])
    expect(leavePage()).toBe(true)
    knowledge.draft.cause='保留输入'
    await knowledge.search(false)
    expect(confirm).toHaveBeenLastCalledWith(expect.stringContaining('未保存'))
    expect(knowledge.inbox).toBe(true)
    await get('select')!.props.onChange({target:{value:'p2'}})
    expect(state.project).toBe('p1')
    await click('安排流程')
    await vi.waitFor(()=>expect(state.workflow.busy).toBe(false))
    const editor=state.workflow.$.setupState
    expect(editor.dirty).toBe(false)
    editor.name='未保存流程'
    await click('查解决办法')
    expect(knowledge.draft.cause).toBe('保留输入')
    mock.mockRejectedValueOnce(new Error('offline'))
    await knowledge.write('save_knowledge_draft',knowledge.draft)
    expect(state.knowledge.dirty).toBe(true)
    await knowledge.write('save_knowledge_draft',knowledge.draft)
    expect(state.knowledge.dirty).toBe(false)
    expect(leavePage()).toBe(false)
    locale.value='en-US'
    await nextTick()
    await click('Plan workflows')
    expect(state.workflow.$.setupState.name).toBe('未保存流程')
    expect(editor.canReplace()).toBe(false)
    expect(confirm).toHaveBeenLastCalledWith(expect.stringContaining('Replace this workflow'))
    editor.name=flow.name
    expect(unload()).toBe(false)
    editor.node()
    mock.mockRejectedValueOnce(new Error('offline'))
    await editor.save()
    expect(unload()).toBe(true)
    expect(leavePage()).toBe(false)
    expect(confirm).toHaveBeenLastCalledWith(expect.stringContaining('Leave and discard'))
    await editor.save()
    expect(leavePage()).toBe(true)
    expect(unload()).toBe(false)
    return
  }
  expect(leavePage()).toBe(true)
  expect(unload()).toBe(false)
  const file=nodes(root).find(n=>n.tag==='input'&&n.props.type==='file')!
  const target={files:[new File(['text'],'demo.txt',{type:'text/plain'})],value:'demo.txt'}
  file.props.onChange({target})
  await vi.waitFor(()=>expect(get('button','移除引用')).toBeTruthy())
  expect(target.value).toBe('')
  await click('整理待办')
  await vi.waitFor(()=>expect(get('button','保存草稿')).toBeTruthy())
  expect(get('button','保存草稿')!.props.disabled).toBe(true)
  expect(get('summary','核对原文 · 会议纪要 · 第1行')).toBeUndefined()
  expect(get('button','移除')).toBeUndefined()
  await click('更多')
  expect(get('summary','核对原文 · 会议纪要 · 第1行')).toBeTruthy()
  expect(get('button','移除')).toBeTruthy()
  await click('更多')
  expect(get('summary','需先完成 · 周五前修复导出乱码')).toBeTruthy()
  expect(nodes(root).filter(n=>n.tag==='input'&&n.props['aria-label']==='草稿标题')).toHaveLength(2)
  expect(mock).toHaveBeenCalledWith('/feature-06/extract_material','POST',expect.objectContaining({project_id:'p1',file_id:'f'}))
  const rowTitle=()=>nodes(root).find(n=>n.props.class==='draft-title')!
  rowTitle().props['onUpdate:modelValue']('人工核实过的标题')
  await nextTick()
  await click('重新加载')
  await vi.waitFor(()=>expect(get('button','重新加载')!.props.disabled).toBe(false))
  expect(rowTitle().props['onUpdate:modelValue']).toBeDefined()
  expect(get('button','移除引用')).toBeTruthy()
  expect(unload()).toBe(true)
  for(const title of ['查解决办法','安排流程','分工示例','从材料建任务']){
    await click(title)
    expect(get('button',title)!.props['aria-pressed']).toBe(true)
  }
  expect(confirm).not.toHaveBeenCalled()
  const change=()=>get('select')!.props.onChange({target:{value:'p2'}})
  const state=(app as any)._instance.setupState
  await change()
  expect(confirm).toHaveBeenCalledWith(expect.stringContaining('未保存'))
  expect(state.project).toBe('p1')
  expect(leavePage()).toBe(false)
  expect(leave({path:'/feature-06'},{path:'/feature-06'})).toBe(true)
  locale.value='en-US'
  await nextTick()
  expect(leavePage()).toBe(false)
  expect(confirm).toHaveBeenLastCalledWith(expect.stringContaining('Leave and discard'))
  expect(get('button','Find tasks')).toBeTruthy()
  expect(get('span','Choose and upload file')).toBeTruthy()
  expect(mock.mock.calls.some(([path])=>path.endsWith('create_material_drafts'))).toBe(false)
  const editor=(state.material as any).$.setupState
  expect(editor.rows[0].title).toBe('人工核实过的标题')
  editor.rows[0].selected=true
  confirm.mockReturnValue(true)
  mock.mockRejectedValueOnce(new Error('offline'))
  await change()
  expect(confirm).toHaveBeenLastCalledWith(expect.stringContaining('Switch projects'))
  expect(state.project).toBe('p1')
  expect(editor.rows[0].selected).toBe(true)
  let finish!:(value:unknown)=>void
  mock.mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve}))
  const pending=change()
  await nextTick()
  expect(state.project).toBe('p1')
  editor.save()
  expect(mock.mock.calls.some(([path])=>path.endsWith('create_material_drafts'))).toBe(false)
  finish({...ctx,project_id:'p2'})
  await pending
  await nextTick()
  expect(state.project).toBe('p2')
  expect(get('button','Save drafts')).toBeUndefined()
  expect(state.material.dirty).toBe(false)
  expect(unload()).toBe(false)
  expect(leavePage()).toBe(true)
  expect(confirm).toHaveBeenCalledTimes(5)
  const nextEditor=(state.material as any).$.setupState
  nextEditor.text='新项目的纪要'
  await state.load()
  await nextTick()
  expect(nextEditor.text).toBe('新项目的纪要')
  expect(unload()).toBe(true)
  mock.mockResolvedValueOnce([{id:'p2',name:'Second'}])
      .mockResolvedValueOnce({...ctx,project_id:'p2',actor_id:'other'})
  await state.load()
  await nextTick()
  expect((state.material as any).$.setupState.text).toBe('')
  expect(state.material.dirty).toBe(false)
  expect(unload()).toBe(false)
  expect(confirm).toHaveBeenCalledTimes(5)
 }finally{
  app.unmount()
  restore.forEach(fn=>fn())
  locale.value=prev
  vi.unstubAllGlobals()
  expect(removeGuard).toHaveBeenCalledOnce()
 }
}
it('材料页四个标签可点击，选择文件和整理待办均使用当前项目，不自动建单',()=>exerciseWorkspace('materials'))
it('知识逐条审核，方案与流程离开保护按真实编辑、重试与保存结果变化',()=>exerciseWorkspace('knowledge'))


it('仅把音频转成服务器支持的单声道 16 kHz PCM 字节，不调用网络',async()=>{
 const {monoWav}=await import('../src/audio06')
 const audio=monoWav(new Float32Array([-1,0,1]))
 const view=new DataView(await audio.arrayBuffer())
 expect(view.byteLength).toBe(50)
 expect(view.getUint16(22,true)).toBe(1)
 expect(view.getUint32(24,true)).toBe(16000)
 expect(view.getUint16(34,true)).toBe(16)
 expect(view.getInt16(44,true)).toBe(-32768)
 expect(view.getInt16(48,true)).toBe(32767)
})

async function mountMaterials(){
 const {createRenderer,h,ssrContextKey}=await import('vue')
 type Host={parent?:Host}
 const renderer=createRenderer<Host,Host>({
   createElement:()=>({}),createText:()=>({}),createComment:()=>({}),setText:()=>{},setElementText:()=>{},
   insert:(n,p)=>{n.parent=p},remove:()=>{},patchProp:()=>{},parentNode:n=>n.parent??null,nextSibling:()=>null
 })
 const app=renderer.createApp({...MaterialDrafts,render:()=>h('div')},{ctx:{...ctx,teams:[{id:'team1',name:'一队'}]}})
 app.provide(ssrContextKey,{modules:new Set()})
 app.mount({})
 const mock=vi.mocked(api).mockReset()
 const preview={source_digest:'a'.repeat(64),items:[
   {line:1,title:'修复导出乱码',original:'周五前修复导出乱码',type:'bug',after:[],warnings:[],location:'minutes · 1'},
   {line:2,title:'回归测试',original:'回归测试',type:'development',after:[1],warnings:[],location:'minutes · 2'}
 ]}
 mock.mockImplementation(async path=>path.endsWith('extract_material')?preview:path.endsWith('create_material_drafts')?{batch_id:'b'}:{items:[]})
 return {app,state:(app as any)._instance.setupState,mock,preview}
}
it('材料核对显示任务名，依赖缺失及循环时不提交；人员调整仅在确认时生效',async()=>{
 const {app,state,mock}=await mountMaterials()
 try{
  state.text='周五前修复导出乱码\n回归测试'
  state.extract()
  await vi.waitFor(()=>expect(state.rows.length).toBe(2))
  expect(state.canSave).toBe(false)
  const [first,second]=state.rows
  second.selected=true
  expect(state.taskName(state.missing[0])).toBe('修复导出乱码')
  state.save()
  first.selected=true
  first.after=[2]
  expect(state.circular).toBe(true)
  state.save()
  expect(mock).toHaveBeenCalledTimes(1)
  first.after=[]
  first.assignee_id='alice'
  first.acceptor_id='admin'
  expect(state.canSave).toBe(true)
  state.save()
  state.save()
  await vi.waitFor(()=>expect(state.rows.length).toBe(0))
  const writes=mock.mock.calls.filter(([path])=>path.endsWith('/create_material_drafts'))
  expect(writes).toHaveLength(1)
  expect((writes[0]![2] as any).items[0]).toMatchObject({title:'修复导出乱码',assignee_id:'alice',acceptor_id:'admin',type:'bug'})
  expect(state.dirty).toBe(false)
  state.extract()
  await vi.waitFor(()=>expect(state.rows.length).toBe(2))
  expect(state.alreadySaved(state.rows[0])).toBe(true)
  expect(state.dirty).toBe(false)
  state.rows[0].title='新修改'
  expect(state.dirty).toBe(true)
  state.rows[0].title='修复导出乱码'
  expect(state.dirty).toBe(false)
  state.text='追加一件事'
  expect(state.dirty).toBe(true)
 }finally{app.unmount()}
})
it('过期提取结果丢弃，个人清单不提交团队草稿',async()=>{
 const {app,state,mock,preview}=await mountMaterials()
 try{
  let resolve!: (value:unknown)=>void
  mock.mockImplementationOnce(()=>new Promise(r=>{resolve=r}))
  state.text='旧输入'
  state.extract()
  state.text='更新后的材料'
  resolve(preview)
  await vi.waitFor(()=>expect(state.busy).toBe(false))
  expect(state.rows).toEqual([])
  state.scene='personal'
  state.extract()
  await vi.waitFor(()=>expect(state.rows.length).toBe(2))
  state.rows[1].selected=true
  state.save()
  expect(mock).toHaveBeenCalledTimes(2)
  state.savePrivate()
  state.savePrivate()
  await vi.waitFor(()=>expect(state.privateSaved).toBe(true))
  expect(state.dirty).toBe(false)
  expect(mock.mock.calls.filter(([path])=>path==='/today/capture')).toHaveLength(1)
  expect(mock.mock.calls.some(([path])=>path.endsWith('create_material_drafts'))).toBe(false)
 }finally{app.unmount()}
})
