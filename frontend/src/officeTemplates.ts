function label(zh: string, en: string) {
  return Object.freeze({'zh-CN': zh, 'en-US': en})
}

export const roleNames = Object.freeze({
  self: label('本人', 'Me'),
  product: label('产品负责人', 'Product owner'),
  developer: label('开发人员', 'Developer'),
  tester: label('测试人员', 'Tester'),
  reviewer: label('人工验收人', 'Human reviewer'),
  implementer: label('实施人员', 'Implementation specialist'),
  support: label('客服人员', 'Support agent'),
  coordinator: label('协调人', 'Coordinator')
})
export type TemplateRole = keyof typeof roleNames

function step(id: string, role: TemplateRole, zh: string, en: string, ...after: string[]) {
  return Object.freeze({id, role, name: label(zh, en), after: Object.freeze(after)})
}

type Step = ReturnType<typeof step>
function scene(id: string, version: number, zh: string, en: string, steps: Step[]) {
  return Object.freeze({id, version, name: label(zh, en), steps: Object.freeze(steps)})
}

export const officeTemplates = Object.freeze([
  scene('personal', 1, '个人效率', 'Personal productivity', [
    step('todo', 'self', '整理私有待办', 'Organize private tasks'),
    step('today', 'self', '选出今日三项', 'Pick today’s top three', 'todo'),
    step('review', 'self', '个人回顾', 'Review the day', 'today')
  ]),
  scene('software', 1, '软件研发', 'Software development', [
    step('requirements', 'product', '确认需求', 'Confirm requirements'),
    step('frontend', 'developer', '前端开发', 'Build the frontend', 'requirements'),
    step('backend', 'developer', '后端开发', 'Build the backend', 'requirements'),
    step('regression', 'tester', '关联缺陷并回归测试', 'Link bugs and run regression tests', 'frontend', 'backend'),
    step('release', 'reviewer', '发布检查', 'Check release readiness', 'regression')
  ]),
  scene('ai', 1, 'AI 编程', 'AI coding', [
    step('workspace', 'developer', '工作区预检', 'Check the workspace'),
    step('tests', 'developer', '整理测试证据', 'Collect test evidence', 'workspace'),
    step('handoff', 'developer', '交接成果', 'Hand over the work', 'tests'),
    step('acceptance', 'reviewer', '人工验收', 'Review the delivery manually', 'handoff')
  ]),
  scene('implementation', 1, '项目实施', 'Project implementation', [
    step('customer', 'coordinator', '确认客户信息', 'Confirm customer details'),
    step('environment', 'implementer', '核对环境引用', 'Check environment references'),
    step('plan', 'implementer', '制定实施计划', 'Plan implementation', 'customer', 'environment'),
    step('onsite', 'reviewer', '现场确认', 'Verify on site', 'plan')
  ]),
  scene('support', 1, '售后支持', 'Customer support', [
    step('ticket', 'support', '登记工单', 'Log the ticket'),
    step('response', 'support', '首次响应', 'Acknowledge the ticket', 'ticket'),
    step('bug', 'developer', '核对关联缺陷', 'Check linked bugs', 'response'),
    step('reply', 'support', '回复客户', 'Reply to the customer', 'bug'),
    step('followup', 'support', '客户回访', 'Follow up', 'reply')
  ]),
  scene('product', 1, '产品团队', 'Product team', [
    step('backlog', 'product', '整理需求池', 'Refine the backlog'),
    step('rules', 'product', '明确业务规则', 'Define business rules', 'backlog'),
    step('priority', 'product', '评估优先级', 'Set priorities', 'rules'),
    step('plan', 'coordinator', '制定版本计划', 'Plan the release', 'priority')
  ]),
  scene('office', 1, '通用办公', 'General office', [
    step('minutes', 'coordinator', '整理会议纪要', 'Prepare meeting minutes'),
    step('files', 'self', '交付文件', 'Deliver files', 'minutes'),
    step('routine', 'self', '核对周期工作', 'Check recurring tasks', 'minutes'),
    step('report', 'coordinator', '汇总周报', 'Prepare the weekly report', 'files', 'routine')
  ])
])

// 岗位仅代表模拟已有人负责，不携带成员身份、权限或执行参数。
export function previewTemplate(template: ReturnType<typeof scene>, covered: readonly TemplateRole[] = []) {
  const {id, version, steps} = template
  const pending = new Map(steps.map(s => [s.id, s]))
  if (pending.size !== steps.length) throw new Error('duplicate step')
  if (steps.some(s => s.after.some(key => !pending.has(key)))) throw new Error('unknown dependency')

  const stages: Step[][] = []
  while (pending.size) {
    const stage = [...pending.values()].filter(s => s.after.every(key => !pending.has(key)))
    if (!stage.length) throw new Error('dependency cycle')
    stages.push(stage)
    for (const s of stage) pending.delete(s.id)
  }
  const roles = [...new Set(steps.map(s => s.role))]
  return {id, version, stages, roles, missing: roles.filter(role => !covered.includes(role))}
}
