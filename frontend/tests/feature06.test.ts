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
      expect(await renderToString(createSSRApp(MaterialDrafts,{ctx}))).toContain(en?'Extract candidates':'提取候选')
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

it('材料页四个标签可点击，选择文件和提取候选均使用当前项目，不自动建单',async()=>{
 const {createRenderer,ssrContextKey,nextTick}=await import('vue')
 const {default:Feature06}=await import('../src/components/Feature06.vue')
 const mock=vi.mocked(api).mockReset()
 mock.mockImplementation(async path=>{
   if(path==='/feature-06')return [{id:'p1',name:'Demo'}]
   if(path.endsWith('/options'))return ctx
   if(path==='/files')return {id:'f',filename:'demo.txt'}
   return {items:[]}
 })
 // Render Vue event handlers in memory. No browser, network or task storage.
 type Host={options:Host[];tag:string;text:string;props:Record<string,any>;children:Host[];parent?:Host;addEventListener:()=>void}
 const host=(tag:string,text=''):Host=>({tag,text,props:{},children:[],get options(){return this.children},addEventListener:()=>{}})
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
 const prev=locale.value
 locale.value='zh-CN'
 app.provide(ssrContextKey,{modules:new Set()})
 try{
  app.mount(root)
  await vi.waitFor(()=>expect(get('button','提取候选')).toBeTruthy())
  const file=nodes(root).find(n=>n.tag==='input'&&n.props.type==='file')!
  const target={files:[new File(['text'],'demo.txt',{type:'text/plain'})],value:'demo.txt'}
  file.props.onChange({target})
  await vi.waitFor(()=>expect(get('button','移除引用')).toBeTruthy())
  expect(target.value).toBe('')
  await click('提取候选')
  expect(mock).toHaveBeenCalledWith('/feature-06/extract_material','POST',expect.objectContaining({project_id:'p1',file_id:'f'}))
  for(const title of ['案例与审核','流程设计','场景模板','提取行动项']){
    await click(title)
    expect(get('button',title)!.props['aria-pressed']).toBe(true)
  }
  locale.value='en-US'
  await nextTick()
  expect(get('button','Extract candidates')).toBeTruthy()
  expect(get('span','Choose and upload file')).toBeTruthy()
  expect(mock.mock.calls.some(([path])=>path.endsWith('create_material_drafts'))).toBe(false)
 }finally{app.unmount();restore.forEach(fn=>fn());locale.value=prev}
})
