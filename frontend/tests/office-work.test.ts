import {expect,it} from 'vitest'
import {h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {locale} from '../src/i18n'
import OfficeAgents from '../src/components/OfficeAgents.vue'
import OfficeFlow from '../src/components/OfficeFlow.vue'
import OfficeBrowser from '../src/components/OfficeBrowser.vue'
import type {OfficeDesk,OfficeNode,OfficeSession,OfficeSnapshot} from '../src/office'
import * as work from '../src/officeWork'

const at='2026-12-24T06:00:00Z',next='2026-12-24T06:01:00Z'
const first={key:'1a2b3c',client:'codex'},second={key:'a2b3c4',client:'codex'}
const desk:OfficeDesk={id:'u',name:'小林',complete:true,current:null,waiting:[],queue:[],profile:{role:'member',active:true,teams:[]}}
const other={...desk,id:'m',name:'周宁'}
const signal:OfficeSession={session_alias:'session-1',attempt_id:'first',current:false,client:'codex',step_id:'audit',
 actor_id:'u',agent:first,state:'succeeded',summary:'核对样表',occurred_at:at,received_at:at}
const task:OfficeNode={id:'t',number:'TC-101',title:'导出金额',position:null,mode:null,status:'accepted',
 assignee_id:'u',acceptor_id:'m',updated_at:next,needs_claim:false,blocked:false,next_actions:[],
 last_claim:{actor_id:'u',at,agent:second},sessions:[signal,{...signal,step_id:'test'},{...signal,session_alias:'session-2'}],
 steps:[{id:'s',action:'session_signal',actor_id:'u',agent:first,signal,source:'agent',at},
  {id:'e',action:'submit',actor_id:'u',source:'agent',agent:second,at:next,delivery_version:2}],
 deliveries:[{id:'v2',version:2,at:next,from_id:'u',recorded:true}]}
const handoff={id:'v2',task_id:'t',number:'TC-101',step_id:'e',kind:'submit',recorded:true,version:2,from_id:'u',to_id:'m',at:next}
const snapshot:OfficeSnapshot={viewer_id:'u',as_of:next,desks:[desk,other],nodes:[task],handoffs:[handoff],edges:[],decisions:[],cursor:null}

it('同一成员的多个连接分开，多个会话和步骤不重复计任务，验收人不继承 Agent',()=>{
 const groups=work.agentGroups(desk,[task,{...task,id:'t2',sessions:[],steps:[]}])
 expect(groups).toHaveLength(2)
 const a=groups.find(group=>group.key===first.key)!
 expect(a.tasks).toHaveLength(1)
 expect(a.tasks[0].sessions).toHaveLength(2)
 expect(groups.find(group=>group.key===second.key)?.tasks.map(t=>t.node.id).sort()).toEqual(['t','t2'])
 expect(work.agentGroups(other,[task])).toEqual([])
})

it('本人流转保留已转出和已完结工单，未记录的接收人不能用当前验收人补齐',()=>{
 const past={...task,id:'past',assignee_id:'m',steps:[],sessions:[],deliveries:[],last_claim:undefined}
 const old={...handoff,id:'old',task_id:'past',step_id:null,from_id:'m',to_id:'u',kind:'publish'}
 const data={...snapshot,nodes:[task,past,{...past,id:'outside'}],handoffs:[handoff,old]}
 expect(work.memberTasks(data,desk).map(n=>n.id).sort()).toEqual(['past','t'])
 const legacy={...data,handoffs:[handoff,{...old,recorded:false}]}
 expect(work.memberTasks(legacy,desk).map(n=>n.id)).toEqual(['t'])
 const entries=work.taskTrail(past,[{...old,recorded:false}])
 expect(entries[0].to?.name).toBe('历史接收人未知')
})

it('领取显示人到 Agent，送验显示 Agent 到指定验收人，一次交付只出现一次',()=>{
 const entries=work.taskTrail(task,[handoff])
 const claim=entries.find(e=>e.action==='agent_claim')!
 expect(claim.from.id).toBe('u')
 expect(claim.to?.agent?.key).toBe(second.key)
 const sent=entries.filter(e=>e.action==='submit')
 expect(sent).toHaveLength(1)
 expect(sent[0].from.agent?.key).toBe(second.key)
 expect(sent[0].to?.id).toBe('m')
 expect(sent[0].deliveryId).toBe('v2')
})

it('按编号、标题、协作人、项目、Agent 与会话组合搜索，大小写和空白不影响结果',()=>{
 for(const q of ['TC-10','导出','周宁','客户甲','codEX','Session-1','  Codex 小林  金额 ']){
  expect(work.taskMatches(task,q,['小林','周宁'],'客户甲')).toBe(true)
 }
 expect(work.taskMatches(task,'客户乙',['小林','周宁'],'客户甲')).toBe(false)
})

it('成员的多 Agent 视图显示已完成任务和去重后的会话，任务流转展示两端与交付版本',async()=>{
 const html=await renderToString(h(OfficeAgents,{groups:work.agentGroups(desk,[task])}))
 expect(html).toContain('Codex · 1A2B3C')
 expect(html).toContain('Codex · A2B3C4')
 expect(html).toContain('已完成')
 const trail=()=>renderToString(h(OfficeFlow,{snapshot,nodes:[task]}))
 const zh=await trail()
 for(const value of ['小林','周宁','提交验收','v2','核对样表','Codex · A2B3C4','→'])expect(zh).toContain(value)
 try{
  locale.value='en-US'
  expect(await trail()).not.toMatch(/提交验收|流转|查看任务|认领|成功|会话上报/)
 }finally{locale.value='zh-CN'}
})
it('离职成员只在任务和交接记录中保留署名，不能从历史署名进入实时工位',async()=>{
 const data={...snapshot,viewer_id:other.id,desks:[other],history_people:[{id:desk.id,name:desk.name}]}
 const render=(initial:'people'|'closed')=>renderToString(h(OfficeBrowser,{
  snapshot:data,desks:data.desks,initial,work:work.workIndex(data.desks),projects:[]
 }))
 expect(await render('people')).not.toContain(desk.name)
 expect(await render('closed')).toMatch(/<button[^>]*disabled[^>]*>\s*执行人 小林/)
 expect(await renderToString(h(OfficeFlow,{snapshot:data,nodes:data.nodes}))).toContain(desk.name)
})

it('从阻塞进入弹窗只列出该组任务，显示可检索入口与负责人',async()=>{
 const blocked={...task,status:'in_progress',blocked:true}
 const waiting={...blocked,priority:'normal',role:'execute' as const}
 const desks=[{...desk,waiting:[waiting]},other]
 const html=await renderToString(h(OfficeBrowser,{snapshot:{...snapshot,desks,nodes:[blocked,{...task,id:'z',number:'TC-999'}]},
  desks,initial:'blocked',work:work.workIndex(desks),projects:[]}))
 expect(html).toContain('type="search"')
 expect(html).toContain('TC-101')
 expect(html).not.toContain('TC-999')
 expect(html).toContain('小林')
})

it('接力用明确的前后连接展示 Agent 到 Agent，不重复列同一次领取',()=>{
 const relay={...task,status:'in_progress',deliveries:[],steps:[{id:'relay',at:next,actor_id:'u',action:'receive_handoff',source:'agent',agent:second,previous_agent:first}]}
 const events=work.taskTrail(relay,[])
 expect(events.map(e=>e.action)).toEqual(['receive_handoff'])
 expect(events[0].from.agent?.key).toBe(first.key)
 expect(events[0].to?.agent?.key).toBe(second.key)
})

it('旧交付事件缺少步骤关联时按本任务版本合并，未记录的接收人标为未知',()=>{
 const old={...task,last_claim:undefined,steps:[task.steps[1]],deliveries:[{...task.deliveries[0],recorded:false}]}
 const events=work.taskTrail(old,[{...handoff,step_id:null,recorded:false}])
 expect(events).toHaveLength(1)
 expect(events[0].to?.name).toBe('历史接收人未知')
 expect(events[0].deliveryId).toBe('v2')
 const legacy=work.taskTrail({...old,steps:[]},[])
 expect(legacy).toHaveLength(1)
 expect(legacy[0].to?.name).toBe('历史接收人未知')
})

it('上一次由 Agent 开始的任务也展示成员到 Agent 的路线，旧连接不冒充最近接手者',()=>{
 const node={...task,steps:[{id:'s',action:'start',actor_id:'u',source:'agent',agent:first,at}]}
 const entries=work.taskTrail(node,[])
 const start=entries.find(e=>e.action==='start')!
 expect(start.from.id).toBe('u')
 expect(start.from.agent).toBeUndefined()
 expect(start.to?.agent).toEqual(first)
 expect(entries.find(e=>e.action==='agent_claim')?.to?.agent).toEqual(second)
})

it('改派由原执行人流向新执行人，操作人单列，原执行人也能查到变更',()=>{
 const reassigned={...task,assignee_id:'new',last_claim:undefined,sessions:[],deliveries:[],
  steps:[{id:'assign',actor_id:'m',action:'reassign',at:next,source:'member',previous_assignee_id:'u',receiver_id:'new'}]}
 const data={...snapshot,handoffs:[],nodes:[reassigned]}
 expect(work.memberTasks(data,desk)).toEqual([reassigned])
 const [event]=work.taskTrail(reassigned,[])
 expect(event.from.id).toBe('u')
 expect(event.to?.id).toBe('new')
 expect(event.operator?.id).toBe('m')
})

it('历史查询排除未选成员的完成任务，保留已转出的任务，不影响在办数字',async()=>{
 const outside={...task,id:'z',number:'TC-999',assignee_id:'m',last_claim:undefined,sessions:[],deliveries:[],steps:[]}
 const data={...snapshot,nodes:[task,outside,{...task,id:'waiting',number:'TC-8',needs_review:true}]}
 const html=await renderToString(h(OfficeBrowser,{snapshot:data,desks:[desk],initial:'closed',work:work.workIndex([desk]),projects:[],scoped:true}))
 expect(html).toContain('TC-101')
 expect(html).not.toContain('TC-999')
 expect(html).not.toContain('TC-8')
})

it('可按改派前的执行人和原 Agent 搜索，不把旧领取算在现任执行人头上',async()=>{
 const original={...first,client:'cursor'}
 const assigned={...task,assignee_id:'m',sessions:[],deliveries:[],steps:[
  {id:'agent',at,action:'receive_handoff',actor_id:'u',source:'agent',agent:second,previous_agent:original},
  {id:'new',at:next,action:'reassign',actor_id:'m',source:'member',previous_assignee_id:'u',receiver_id:'m'}]}
 const data={...snapshot,nodes:[assigned],handoffs:[]}
 const ids=work.taskMembers(data).get('t')!
 const names=data.desks.filter(d=>ids.has(d.id)).map(d=>d.name)
 expect(work.taskMatches(assigned,'小林 周宁 Cursor',names)).toBe(true)
 const html=await renderToString(h(OfficeBrowser,{snapshot:data,desks:data.desks,initial:'closed',work:work.workIndex(data.desks),projects:[]}))
 expect(html).toContain('执行人 周宁')
 expect(html).toContain('最近领取 · 小林 · Codex')
 expect(work.agentGroups(other,[assigned])).toEqual([])
})

it('仅按已记录的交接两端关联成员，认领从公共收件位流向实际领取者',()=>{
 const empty={...task,sessions:[],steps:[],assignee_id:null,acceptor_id:null,deliveries:[],last_claim:undefined}
 const map=work.taskMembers({...snapshot,nodes:[empty],handoffs:[{...handoff,recorded:false}]})
 expect([...map.get('t')!]).toEqual(['u'])
 const claim={id:'c',at,action:'claim',actor_id:'u',source:'member'}
 const [row]=work.taskTrail({...empty,steps:[claim]},[])
 expect(row.from.id).toBe('@inbox')
 expect(row.to?.id).toBe('u')
})

it('可只看交接或当前成员参与的动作，保留本人 Agent、接收方和改派操作人',async()=>{
 const history=work.taskTrail(task,[handoff])
 const signal=history.find(e=>e.signal)!
 const submission=history.find(e=>e.action==='submit')!
 const change={...submission,action:'reassign',operator:{id:'lead'}}
 expect(work.inFlow(signal,true)).toBe(false)
 expect(work.inFlow(signal,false,'u')).toBe(true)
 expect(work.inFlow(signal,false,'m')).toBe(false)
 expect(work.inFlow(submission,true,'m')).toBe(true)
 expect(work.inFlow(change,true,'lead')).toBe(true)
 expect(work.inFlow(change,true,'other')).toBe(false)
 const html=await renderToString(h(OfficeFlow,{snapshot,nodes:[task],memberId:'u'}))
 expect(html).toContain('只看交接')
 expect(html).toContain('只看小林参与的记录')
})
