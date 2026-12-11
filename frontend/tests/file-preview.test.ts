import {afterEach,beforeEach,expect,it,vi} from 'vitest'
import {createRenderer,createSSRApp,h,nextTick,ssrContextKey,reactive} from 'vue'
import {renderToString} from '@vue/server-renderer'
import FilePreview from '../src/components/FilePreview.vue'
type Node={children:Node[],parent?:Node,text?:string}
const renderer=createRenderer<Node,Node>({createElement:()=>({children:[]}),createText:text=>({children:[],text}),createComment:()=>({children:[]}),setText:(n,t)=>{n.text=t},setElementText:(n,t)=>{n.text=t},parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{},patchProp:()=>{}})
const flush=async()=>{for(let i=0;i<10;i++)await Promise.resolve();await nextTick()}
beforeEach(()=>vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify({kind:'spreadsheet',pages:3,sheets:['明细','汇总']})))))
afterEach(()=>vi.unstubAllGlobals())
it('在线预览提供重新加载与原件下载控件，不使用第三方文档服务',async()=>{const app=createSSRApp(FilePreview,{file:{id:'test',filename:'内容.docx'}});for(const name of ['ElDialog','ElButton','ElSelect','ElOption','ElAlert','ElEmpty'])app.component(name,{setup:(_,ctx)=>()=>h('div',ctx.slots.default?.())});app.directive('loading',{});const html=await renderToString(app);expect(html).toContain('重新加载');expect(html).toContain('下载原件');expect(html).not.toMatch(/officeapps|docs.google|<script/)});
it('工作表与页码切换生成同源受控地址，切换工作表回到第一页',async()=>{const props=reactive({file:{id:'one',filename:'表格.xlsx'}}),app=renderer.createApp({...FilePreview,render:()=>h('div')},props);app.provide(ssrContextKey,{modules:new Set()});app.mount({children:[]});const state=(app as any)._instance.setupState;await flush();expect(state.info.pages).toBe(3);state.page=2;expect(state.contentUrl).toContain('/api/v1/files/one/preview/content');expect(state.contentUrl).toContain('page=2');state.sheet=1;await flush();expect(state.page).toBe(1);expect(String(vi.mocked(fetch).mock.calls.at(-1)![0])).toContain('sheet=1');app.unmount()})
