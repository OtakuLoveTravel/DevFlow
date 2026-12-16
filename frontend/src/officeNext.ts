import type {OfficeNode} from './office'

const states:Record<string,[string,string]>={
 ready:['可接手','Ready to start'],waiting:['等待前置任务','Waiting for prerequisites'],
 unassigned:['待认领','Unassigned'],paused:['已暂停','Paused'],blocked:['受阻','Blocked'],
 review:['待验收','Awaiting review'],recheck:['交付待复核','Recheck delivery'],
 in_progress:['进行中','In progress'],frozen:['等待停机','Awaiting shutdown'],
 transfer:['等待接力','Awaiting handoff'],unknown:['状态待核对','Check status']
}

export function downstreamLabels(source:OfficeNode,nodes:OfficeNode[],names:Map<string,string>,locale:string){
 if(source.needs_review)return []
 const permitted=new Map(nodes.map(n=>[n.id,n]))
 const lang=locale==='en-US'?1:0
 // Older servers supply only the graph. Never infer readiness from an edge alone.
 const steps=source.next_steps??source.next_actions.map(task_id=>({task_id,state:'unknown',owner_id:null}))
 return steps.flatMap(({task_id,state,owner_id})=>{
  const child=permitted.get(task_id)
  if(!child||child.status==='cancelled'||(child.status==='accepted'&&!child.needs_review))return []
  if(child.needs_review){
   state='recheck'
   owner_id=child.acceptor_id
  }else if((state==='ready'||state==='transfer')&&(child.blocked||child.missing?.length)){
   state=child.missing?.length?'waiting':'blocked'
  }
  const label=Object.hasOwn(states,state)?states[state]!:states.unknown!
  const owner=owner_id?names.get(owner_id):null
  const recipient=owner||(state==='recheck'?(lang?'Reviewer unknown':'验收人未知'):state==='unassigned'?'':owner_id?(lang?'Owner unknown':'接手人未知'):(lang?'Unassigned':'待认领'))
  return [{ready:state==='ready'||state==='transfer',text:[child.number,label[lang],recipient].filter(Boolean).join(' · ')}]
 }).sort((a,b)=>Number(b.ready)-Number(a.ready)).map(row=>row.text)
}
