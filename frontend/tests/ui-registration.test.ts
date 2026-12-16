import { expect, it } from 'vitest'
import { createApp } from 'vue'
import { components, registerComponents } from '../src/ui'

const views=import.meta.glob('../src/**/*.vue',{eager:true,query:'?raw',import:'default'}) as Record<string,string>

it('生产环境注册每个页面实际使用的 Element Plus 组件和加载指令',()=>{
 const app=createApp({})
 registerComponents(app)
 const used=new Set(Object.values(views).flatMap(view=>
  Array.from(view.matchAll(/<(el-[\w-]+)/g), ([,tag])=>
   tag!.split('-').map(part=>part.charAt(0).toUpperCase()+part.slice(1)).join(''))))
 expect([...used].sort()).toEqual(Object.keys(components).sort())
 for(const name of used)expect(app.component(name),name).toBeTruthy()
 expect(app.directive('loading')).toBeTruthy()
})
