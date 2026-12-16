import { expect, it, vi } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { locale } from '../src/i18n'
import OfficeTemplates from '../src/components/OfficeTemplates.vue'
import { officeTemplates, previewTemplate } from '../src/officeTemplates'

const software = officeTemplates.find(t => t.id === 'software')!

it('七类模板按版本只读，所有步骤均可排序', () => {
  expect(officeTemplates.map(t => t.name['zh-CN'])).toEqual([
    '个人效率','软件研发','AI 编程','项目实施','售后支持','产品团队','通用办公'
  ])
  for (const template of officeTemplates) {
    const result = previewTemplate(template)
    expect(result.version).toBe(1)
    expect(result.stages.flat()).toHaveLength(template.steps.length)
    expect(Object.isFrozen(template.steps[0].after)).toBe(true)
    expect(() => Object.assign(template.name, {'en-US':'changed'})).toThrow()
    expect(template.steps.every(s => s.name['en-US'] && s.name['zh-CN'])).toBe(true)
  }
})

it('前后端汇合后回归，只有模拟绑定的岗位消除缺口', () => {
  const roles = Object.freeze(['developer'] as const)
  const result = previewTemplate(software, roles)
  expect(result.stages.map(stage => stage.map(s => s.id))).toEqual([
    ['requirements'], ['frontend','backend'], ['regression'], ['release']
  ])
  expect(result.missing).toEqual(['product','tester','reviewer'])
  expect(previewTemplate(software).missing).toContain('developer')
  expect(previewTemplate(software, [...result.missing, ...roles]).missing).toEqual([])
})

it('循环、未知前置和重复节点均拒绝生成部分计划', () => {
  const [a,b,c] = software.steps
  expect(() => previewTemplate({...software,steps:[a,{...b,after:[c.id]},{...c,after:[b.id]}]})).toThrow('cycle')
  expect(() => previewTemplate({...software,steps:[b]})).toThrow('dependency')
  expect(() => previewTemplate({...software,steps:[a,a]})).toThrow('duplicate')
})

it('无参数双语预览，预演不请求、不持久化、不授权', async () => {
  const original = locale.value
  const request = vi.fn(), save = vi.fn()
  vi.stubGlobal('fetch', request)
  vi.stubGlobal('localStorage', {setItem:save})
  try {
    for (const language of ['zh-CN','en-US'] as const) {
      locale.value = language
      const html = await renderToString(createSSRApp(OfficeTemplates))
      for (const template of officeTemplates) expect(html).toContain(template.name[language])
      expect(html).toContain(language === 'zh-CN' ? '个人清单只保存为自己的速记' : 'Personal lists')
      expect(html).toContain('<table')
      expect(html).not.toContain('待指定责任人')
      expect(html).toContain(officeTemplates[0].steps[0].name[language])
      expect(html).toContain('v1')
    }
    expect(request).not.toHaveBeenCalled()
    expect(save).not.toHaveBeenCalled()
  } finally {
    locale.value = original
    vi.unstubAllGlobals()
  }
})
