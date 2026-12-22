import {describe, expect, it} from 'vitest'
import {createSSRApp} from 'vue'
import {createPinia} from 'pinia'
import {createMemoryHistory,createRouter} from 'vue-router'
import {useWorkspace} from '../src/stores/workspace'
import {renderToString} from 'vue/server-renderer'
import OfficeInbox from '../src/components/OfficeInbox.vue'
import type {OfficeDesk, OfficeTask} from '../src/office'
import {locale} from '../src/i18n'

function task(id:string):OfficeTask {
  return {id, number:'DF-'+id, title:'Title '+id, status:'todo', priority:'P1',
    role:'execute', blocked:false, updated_at:''}
}
function desk():OfficeDesk {
  return {id:'me', name:'Me', complete:false, current:task('1'), queue:[task('2'), task('1'), task('3')],
    waiting:[{...task('4'), role:'review', status:'pending_review'}]}
}

async function render(value:OfficeDesk|null,role='member'){
 const pinia=createPinia()
 useWorkspace(pinia).user={id:'me',role}
 const router=createRouter({history:createMemoryHistory(),routes:[{path:'/:pathMatch(.*)*',component:OfficeInbox}]})
 return renderToString(createSSRApp(OfficeInbox,{desk:value}).use(pinia).use(router))
}

describe('工位与今日计划',()=>{
 it('保留本人工位的执行、验收和并行任务，统一从今日计划管理重点',async()=>{
  const html=await render({...desk(),parallel:[task('5')]})
  expect(html.match(/DF-1/g)).toHaveLength(1)
  for(const id of [2,3,4,5])expect(html).toContain('DF-'+id)
  expect(html).toContain('href="/feature-02?tab=focus"')
  expect(html).not.toContain('加入重点')
 })
 it('他人工位、无可见工位均不暴露本人的事项',async()=>{
  for(const item of [null,{...desk(),id:'other'}]){
   const html=await render(item)
   expect(html).not.toContain('Title')
   expect(html).not.toContain('/feature-02')
  }
 })
 it('以最新状态去重，已完成和已转出的任务不留在待办',async()=>{
  const html=await render({...desk(),parallel:[
   {...task('1'),updated_at:'2026-10-02',status:'accepted'},
   {...task('3'),updated_at:'2026-10-02',role:'review'}
  ],current:{...task('1'),updated_at:'2026-10-01'}})
  expect(html).not.toContain('DF-1')
  expect(html).not.toContain('DF-3')
  expect(html).toContain('DF-2')
 })
 it('英文空工位也可进入今日计划',async()=>{
  const original=locale.value
  try{
   locale.value='en-US'
   const html=await render({...desk(),current:null,queue:[],waiting:[]})
   expect(html).toContain('No pending tasks in this view')
   expect(html).toContain('Today')
  }finally{locale.value=original}
 })
})
