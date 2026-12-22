// 保留原地址，按使用场景决定侧栏高亮和页内导航。
const sections = {
  '/mine': [
    ['/mine','任务列表','Tasks'],
    ['/feature-02','今日计划','Today'],
    ['/feature-03','任务通知','Notifications'],
  ],
  '/tasks': [
    ['/tasks','任务列表','Tasks'],
    ['/feature-05','执行进度','Execution'],
    ['/feature-06','批量建单','Batch drafts'],
  ],
  '/automation': [
    ['/automation','任务订阅','Task subscriptions'],
    ['/feature-01','插件与设备','Plugins & devices'],
    ['/automation?relay=1','Codex 自动接力','Codex handoff'],
  ],
} as const

export function workspaceSection(path:string, board:boolean, viewer:boolean) {
  if(path==='/feature-03' && board) return {parent:'/timeline',links:[]}
  if(viewer && path==='/feature-01') return {parent:path,links:[]}
  if(viewer && (path==='/tasks'||path==='/feature-05'||path==='/feature-06')){
    return {parent:'/tasks',links:sections['/tasks'].filter(([url])=>url!=='/feature-06')}
  }
  for(const [parent,links] of Object.entries(sections)){
    if(links.some(([url])=>url===path)) return {parent,links}
  }
  return {parent:path,links:[]}
}
