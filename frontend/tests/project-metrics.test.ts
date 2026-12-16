import {afterEach,expect,it} from 'vitest'
import {createSSRApp,defineComponent,h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import ProjectMetrics04 from '../src/components/ProjectMetrics04.vue'
import {locale} from '../src/i18n'
import type {Risks} from '../src/feature04'

const metrics:Risks['metrics']={
 on_time:{total:0,value:null,n:0,sources:[]},
 first_pass:{total:2,value:0,n:0,sources:['a','b'],matched:[]},
 waiting_hours:{total:1,value:0,n:undefined,sources:['a'],hours:{a:0}},
 reviewed_hours:{total:1,value:1.5,sources:['b'],hours:{b:1.5}},
 ai_completed:{total:4,value:50,n:2,sources:['a','b'],matched:['a','b'],batches:{a:{n:1,total:3},b:{n:1,total:1}}},
 intervention:{total:0,value:null,n:0,sources:[],batches:{}},
 case_reuse:{total:2,value:50,n:1,sources:['a','b'],matched:['b']}
}
function render(historical=false){
 const data={metrics,complete:true,paused:false,tasks:{a:'DF-1',b:'DF-2'},historical,
   start:'2026-12-01',as_of:'2026-12-15',metric_cutoff:'2026-12-15T05:45:00Z'}
 const app=createSSRApp(ProjectMetrics04,{data})
 app.component('RouterLink',defineComponent({props:['to'],setup(props,{slots}){return ()=>h('a',{href:props.to},slots.default?.())}}))
 return renderToString(app)
}
afterEach(()=>{locale.value='zh-CN'})
it('统计区间、暂停口径、来源批次和真实零值均可核对，零分母只显示暂无样本',async()=>{
 locale.value='zh-CN'
 const html=await render()
 expect(html).toContain('2026-12-15 13:45')
 expect(html).toContain('排除暂停及状态未知')
 expect(html.match(/暂无样本/g)).toHaveLength(2)
 expect(html).not.toContain('0 / 0')
 expect(html).toContain('>0%</strong>')
 expect(html).toContain('>0 小时</strong>')
 expect(html).toContain('2 / 4 批次')
 const text=html.replace(/<[^>]+>/g,'').replace(/\s+/g,' ')
 expect(text).toContain('DF-1 · 1 / 3 批次')
 expect(text).toContain('DF-2 · 1 / 1 批次')
 expect(html).toContain('href="/tasks/a"')
 expect(html).toContain('href="/tasks/b"')
 expect(html).toContain('人工介入率')
 expect(html).toContain('重复案例引用率')
})
it('回看显示所选日末，英文口径与样本量完整',async()=>{
 locale.value='en-US'
 const html=await render(true)
 expect(html).toContain('2026-12-15 end of day')
 expect(html).toContain('No sample')
 expect(html).toContain('2 / 4 attempts')
 expect(html).toContain('Completed review wait')
 expect(html).not.toMatch(/[一-龥]/)
})
