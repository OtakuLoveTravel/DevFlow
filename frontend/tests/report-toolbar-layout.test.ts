import {describe,it,expect} from 'vitest'
import {readFileSync} from 'node:fs'
import {parse} from '@vue/compiler-sfc'
import {baseParse,type ElementNode} from '@vue/compiler-dom'

function component(file:string){const source=readFileSync(new URL('../src/components/'+file,import.meta.url),'utf8');const sfc=parse(source).descriptor;return{ast:baseParse(sfc.template!.content),css:sfc.styles.map(s=>s.content).join('\n')}}
function find(node:any,className:string):ElementNode|undefined{
 if(node.type===1&&node.props.some((p:any)=>p.name==='class'&&p.value?.content.split(/\s+/).includes(className)))return node
 for(const child of node.children||[]){const found=find(child,className);if(found)return found}
}
function children(node:ElementNode){return node.children.filter((n:any)=>n.type===1) as ElementNode[]}
describe('周报紧凑工具栏布局约定',()=>{
 it('个人周报选择项与操作共享可换行横排，不再嵌套整行表单控件',()=>{
  const {ast,css}=component('PersonalReports.vue'),toolbar=find(ast,'personal-report-toolbar')
  expect(toolbar).toBeDefined();const controls=children(toolbar!)
  expect(controls.filter(n=>n.tag==='el-select')).toHaveLength(3)
  expect(controls.filter(n=>n.tag==='el-date-picker')).toHaveLength(1)
  expect(find(toolbar,'report-toolbar-actions')).toBeDefined()
  expect(css).toMatch(/personal-report-toolbar[^}]*display:flex/)
  expect(css).toMatch(/personal-report-toolbar[^}]*flex-wrap:wrap/)
  expect(css).toContain('.report-control-week')
  expect(css).toMatch(/report-control-week[^}]*max-width:/)
  expect(find(ast,'personal-history-toolbar')).toBeDefined()
  expect(find(ast,'personal-version-toolbar')).toBeDefined()
 })
 it('分析和团队周报筛选组宽度自适应，操作组不占满一行',()=>{
  const {ast,css}=component('ReportsPanel.vue')
  expect(find(ast,'analysis-report-toolbar')).toBeDefined()
  expect(find(ast,'team-report-toolbar')).toBeDefined()
  expect(css).toMatch(/report-toolbar-filters[^}]*width:auto/)
  expect(css).toMatch(/report-toolbar-actions[^}]*flex:0 0 auto/)
  expect(css).toMatch(/report-toolbar[^}]*flex-wrap:wrap/)
  expect(find(ast,'report-subscription-toolbar')).toBeDefined()
 })
})
