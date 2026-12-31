import { deadlineWeek } from '../src/workbench'
import { expect, it } from 'vitest'
import { locale, t } from '../src/i18n'
import { priorities, statusLabel, types, nameOf, taskFieldDefinitions } from '../src/domain'
import { h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import PriorityBadge from '../src/components/PriorityBadge.vue'

it('切换任务语言保留原始枚举和自定义名称',async()=>{
 const original=locale.value
 try {
  locale.value='en-US'
  expect(statusLabel('in_progress')).toBe('In progress')
  expect(t('补录已完成')).toBe('Log completed work')
  expect(t('已补录到 {day}',{day:'2026-12-28'})).toBe('Recorded for 2026-12-28')
  expect(t('本人办理')).toBe('Handle myself')
  expect(t('草稿中的同一项已被修改，未覆盖他人的内容。请保留输入并在任务详情核对。')).toContain('same field')
  expect(t('转运维')).toBe('Hand off to operations')
  expect(t('交付版本未核实')).toBe('Delivery version unverified')
  expect(t('重试读取交付记录')).toBe('Retry delivery history')
  expect(types.bug).toBe('Bug')
  expect(priorities.urgent).toBe('Urgent')
  expect(nameOf([{id:'a',name:'紧急'}],'a')).toBe('紧急')
  expect(await renderToString(h(PriorityBadge,{priority:'urgent'}))).toContain('Priority Urgent')
  locale.value='zh-CN'
  expect(priorities.urgent).toBe('紧急')
 } finally { locale.value=original }
})

it('英文周视图和旧版中文字段键互不影响',()=>{
 const original=locale.value
 try{
  locale.value='en-US'
  expect(deadlineWeek([],'2026-12-14')[0].weekday).toBe('Mon')
  expect(taskFieldDefinitions('bug',{'复现步骤':'打开任务'})).toContainEqual({key:'复现步骤',label:'Steps to reproduce'})
  expect(taskFieldDefinitions('bug',{'新字段':'值'})).toContainEqual({key:'新字段',label:'新字段'})
 }finally{locale.value=original}
})
