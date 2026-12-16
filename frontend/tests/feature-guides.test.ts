import {afterEach, expect, it} from 'vitest'
import {createSSRApp, h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {locale} from '../src/i18n'
import FeatureWorkspace from '../src/components/FeatureWorkspace.vue'

afterEach(()=>{locale.value='zh-CN'})
it.each(['zh-CN','en-US'] as const)('六个效率工具分别提供管理入口和插件查询示例 %s',async lang=>{
  locale.value=lang
  const prompts = new Set<string>()
  for(const page of [1,2,3,4,5,6] as const) {
    const app = createSSRApp({render:()=>h(FeatureWorkspace,{page},()=>h('div','Original content'))})
    const html = await renderToString(app)
    expect(html).toContain('Original content')
    expect(html).toContain('Codex')
    const summary=html.match(/<summary[^>]*>(.*?)<\/summary>/)?.[1]
    expect(summary).toContain(lang==='zh-CN'?'使用帮助':'Help')
    expect(html.indexOf('Original content')).toBeLessThan(html.indexOf('<details'))
    expect(html.indexOf('<details')).toBeLessThan(html.indexOf('class="purpose"'))
    expect(html.indexOf('Codex')).toBeLessThan(html.indexOf('</details>'))
    if(page===5)expect(summary).toContain(lang==='zh-CN'?'原设备已停止':'original device has stopped')
    expect(html).not.toMatch(/<details[^>]*\sopen/)
    expect(html).not.toContain('网页操作')
    expect(html).toContain(lang==='zh-CN'?'复制对话示例':'Copy example')
    expect(html).toContain(lang==='zh-CN'?'例如':'For example')
    if(lang==='en-US')expect(html).not.toMatch(/[一-龥]/)
    const prompt=html.match(/<p[^>]*>([^<>]*DevFlow[^<>]*)<\/p>/)?.[1]
    expect(prompt).toBeTruthy()
    prompts.add(prompt!)
  }
  expect(prompts.size).toBe(6)
})

it('只读或嵌入模式保留操作区，不生成帮助占位和插件示例',async()=>{
 const app=createSSRApp({render:()=>h(FeatureWorkspace,{page:1,showGuide:false},()=>h('div','Main actions'))})
 const html=await renderToString(app)
 expect(html).toContain('Main actions')
 expect(html).not.toMatch(/<details|page-guide|Codex/)
})
