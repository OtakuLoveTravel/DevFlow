<script setup lang="ts">
import {computed,useId} from 'vue'
import {tr} from '../content06'

type Node={id:string,title:string,role:string,after:string[],join:'all'|'any'}
const props=defineProps<{plan:{nodes:Node[],stages:string[][],gaps:string[]}}>()
const marker=useId()
const diagram=computed(()=>{
  const {stages,nodes,gaps}=props.plan
  const height=Math.max(...stages.map(stage=>stage.length))*98
  const points=stages.flatMap((stage,i)=>stage.map((id,j)=>{
    const n=nodes.find(node=>node.id===id)!
    return {...n,x:12+i*220,y:(height-stage.length*98)/2+12+j*98,
      issue:gaps.some(g=>g.startsWith(id+':'))}
  }))
  const edges=points.flatMap(to=>to.after.map(id=>{
    const from=points.find(p=>p.id===id)!
    const x=from.x+166, y=from.y+34, end=to.y+34
    return {key:id+'→'+to.id,d:'M'+x+' '+y+' C'+(x+23)+' '+y+' '+(to.x-23)+' '+end+' '+(to.x-6)+' '+end}
  }))
  return {height,width:stages.length*220-28,points,edges}
})
</script>
<template>
  <div class="diagram" tabindex="0" :aria-label="tr('流程依赖图','Workflow dependencies')">
    <svg :width="diagram.width" :height="diagram.height" role="img" :aria-label="tr('从左至右交付','Hand-offs from left to right')">
      <defs><marker :id="marker" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><path d="M0 0 L6 3 L0 6Z" fill="#66897e"/></marker></defs>
      <path v-for="edge in diagram.edges" :key="edge.key" :d="edge.d" fill="none" stroke="#66897e" stroke-width="1.6" :marker-end="'url(#'+marker+')'"/>
      <g v-for="p in diagram.points" :key="p.id" :transform="'translate('+p.x+' '+p.y+')'">
        <title>{{p.id}} · {{p.title}} · {{p.role}}</title>
        <rect width="166" height="68" rx="10" :fill="p.issue?'#fff4e6':'#e6f6f0'" :stroke="p.issue?'#b36930':'#79ab9b'"/>
        <text x="10" y="25" fill="#183f36" font-size="14" font-weight="600">{{p.issue?'! ':''}}{{p.title.slice(0,9)}}{{p.title.length>9?'…':''}}</text>
        <text x="10" y="49" font-size="12" fill="#395c54">{{p.role.slice(0,6)}} {{p.after.length>1?(p.join==='all'?tr('全部汇合','ALL'):tr('任一汇合','ANY')):''}}</text>
      </g>
    </svg>
  </div>
</template>
<style scoped>
.diagram{max-height:420px;overflow:auto;max-width:100%}
svg{display:block}
</style>
