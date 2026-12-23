import {createSSRApp, h, shallowRef, defineComponent, type PropType} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {expect,it,vi} from 'vitest'
import {locale} from '../src/i18n'
import Feature01 from '../src/components/Feature01.vue'

const user=vi.hoisted(()=>({name:'Demo',id:'alice',role:'member'}))
vi.mock('../src/stores/workspace',()=>({useWorkspace:()=>({user})}))
vi.mock('../src/automation',()=>({
  useAutomationData:(path:()=>string)=>({
    value:shallowRef(path()==='/devices'
      ? {devices:[{id:'test',name:'Cursor Demo',version:'2.0.2',online:true,last_seen_at:'2026-12-13T16:01:02Z',client:'cursor',capabilities:['workbench']},
        {id:'removed',name:'Old disconnected',version:'0.0.1',revoked:true,capabilities:['execute']},
        {id:'runner',name:'Mac',client:'codex',version:'1.0.0',mode:'automatic',enabled:true,online:true,capabilities:['execute']},
        {id:'paused',name:'Laptop',client:'claude',mode:'directed',enabled:true,paused:true,capabilities:['execute']}]}
      : {options:[{name:'Test key',credential_id:'a',project:'Demo',project_id:'p'}],
         subscriptions:[{id:'example',credential_id:'a',project_id:'p'}],
         desktop_releases:[{arch:'x64',filename:'DevFlow-Windows-x64-1.1.1.zip',size:12000000,version:'1.1.1',sha256:'a'.repeat(64)}]}),
    error:shallowRef('')
  })
}))

it.each(['zh-CN','en-US'] as const)('接入状态、订阅地址与五个安装入口 %s',async language=>{
  locale.value=language
  user.role='member'
  const app=createSSRApp(Feature01)
  app.component('RouterLink',defineComponent({
    props:{to:{type:[String,Object] as PropType<string|{query:{install:string}}>,required:true}},
    setup:(props,{slots})=>()=>h('a',{href:typeof props.to==='string'?props.to:props.to.query.install},slots.default?.())
  }))
  const html=await renderToString(app)
  for(const name of ['codex','claude','codebuddy','codebuddy-ide','cursor'])expect(html).toContain('href="'+name+'"')
  expect(html).toContain(language==='zh-CN'?'试验':'Experimental')
  expect(html).toContain(language==='zh-CN'?'断开设备':'Disconnect')
  expect(html).toContain(language==='zh-CN'?'取消订阅':'Unsubscribe')
  expect(html).toContain('Test key / Demo')
  expect(html).toContain('href="/api/v1/integrations/help?lang='+language+'"')
  expect(html).toContain(language==='zh-CN'?'帮助与反馈':'Help and feedback')
  expect(html).toContain('2026-12-14 00:01:02')
  expect(html).toContain(language==='zh-CN'?'对话插件 2.0.2':'Chat plugin 2.0.2')
  expect(html).toContain(language==='zh-CN'?'订阅执行器 1.0.0':'Subscription runner 1.0.0')
  expect(html).not.toContain('Old disconnected')
  expect(html).toContain('href="/settings?tab=mcp"')
  expect(html).toContain('href="/automation"')
  for(const action of language==='zh-CN'?['暂停领取','恢复领取','切换为自动领取','仅接收指定任务']:['Pause claiming','Resume claiming','Switch to automatic claiming','Assigned requests only']){
    expect(html).toContain(action)
  }
  expect(html.split('Cursor Demo')[1].split('Mac')[0]).not.toMatch(/暂停领取|Pause claiming/)
  expect(html).toContain('/api/v1/integrations/example/events/{event_id}/ack')
  expect(html).toContain(language==='zh-CN'?'下载桌面端':'Download desktop app')
  expect(html).not.toContain('DevFlow-Windows-x64-1.1.1.zip')
})


it.each(['zh-CN','en-US'] as const)('只读成员可配对及断开本人连接，不能管理执行设备 %s',async language=>{
  locale.value=language
  user.role='viewer'
  try {
    const app=createSSRApp(Feature01)
    app.component('RouterLink',defineComponent({props:['to'],setup:p=>()=>h('a',{href:p.to?.query?.install||p.to})}))
    const html=await renderToString(app)
    expect(html).not.toContain('href="/automation"')
    expect(html).toContain('href="cursor"')
    expect(html).not.toContain('href="/api/v1/integrations/help')
    expect(html).not.toContain(language==='zh-CN'?'管理凭证与授权':'Manage credentials and approvals')
    expect(html).not.toContain(language==='zh-CN'?'选择你用的软件':'Select your app')
    expect(html).toContain(language==='zh-CN'?'我的连接':'My connections')
  }finally{user.role='member'}
})
