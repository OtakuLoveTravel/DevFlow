import {computed, ref, watch} from 'vue'
import type {OfficeDesk, OfficeTask} from './office'

export const focusLimit=3

export function useOfficeFocus(props:{desk:OfficeDesk|null, userId:string}, open:(id:string)=>void) {
  const ids=ref<string[]>([])
  const ownDesk=computed(()=>!!props.userId.trim() && props.desk?.id===props.userId)
  const tasks=computed(()=>{
    const desk=props.desk
    const visible=new Map<string,OfficeTask>()
    if(ownDesk.value && desk) {
      for(const task of [desk.current,...(desk.parallel??[]),...desk.queue,...desk.waiting]) {
        if(task?.id && !visible.has(task.id)) visible.set(task.id,task)
      }
    }
    return visible
  })

  // Keep only IDs and resolve every title and action against the latest snapshot.
  watch(()=>props.userId,()=>{ ids.value=[] },{flush:'sync'})
  watch(tasks,visible=>{
    ids.value=ids.value.filter(id=>visible.has(id))
  },{flush:'sync'})

  const selected=computed(()=>ids.value.map(id=>tasks.value.get(id)!))
  const available=computed(()=>Array.from(tasks.value.values()).filter(task=>!ids.value.includes(task.id)))

  function add(id:string) {
    if(tasks.value.has(id) && ids.value.length<focusLimit && !ids.value.includes(id)) ids.value.push(id)
  }
  function remove(id:string) {
    ids.value=ids.value.filter(item=>item!==id)
  }
  function move(id:string, direction:-1|1) {
    const order=ids.value.slice()
    const index=order.indexOf(id)
    const target=index+direction
    if(index<0 || target<0 || target>=order.length) return
    order.splice(index,1)
    order.splice(target,0,id)
    ids.value=order
  }
  function openTask(id:string) {
    if(tasks.value.has(id)) open(id)
  }
  return {ownDesk, selected, available, add, remove, move, openTask}
}
