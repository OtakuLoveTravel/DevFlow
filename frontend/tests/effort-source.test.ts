import {expect,it} from 'vitest'
import {createSSRApp} from 'vue'
import {createPinia} from 'pinia'
import {renderToString} from 'vue/server-renderer'
import ElementPlus,{ID_INJECTION_KEY,ZINDEX_INJECTION_KEY} from 'element-plus'
import WeeklyReportContent from '../src/components/WeeklyReportContent.vue'
import DailyReportContent from '../src/components/DailyReportContent.vue'

it.each([DailyReportContent,WeeklyReportContent])('查看历史报告不展示推算投入、小时数和效率',async component=>{
 const totals={total:1,completed:0,actual_minutes:127,manual_minutes:5,planned_minutes:40,completion_efficiency:8}
 const tasks=[{id:'t',title:'验收测试',number:'DF-1',status:'todo',actual_minutes:127,effort:[{minutes:127,note:'旧工时'}]}]
 const report={date:'2026-12-10',tasks,task_details:tasks,totals,weekly_totals:totals,sections:{added:['t'],completed:[],progressed:[],blocked:[],pending_review:[],carryover:[],next_day:[]},member_analysis:[]}
 const app=createSSRApp(component as any,{report}).use(createPinia()).use(ElementPlus)
 app.provide(ID_INJECTION_KEY,{prefix:1,current:0})
 app.provide(ZINDEX_INJECTION_KEY,{current:0})
 const html=await renderToString(app)
 expect(html).not.toMatch(/工时|日期推算|实际投入|预计投入|完成效率|效率提升|手工登记|投入来源|分钟|小时|\d+ h</)
})
