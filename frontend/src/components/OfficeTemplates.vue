<script setup lang="ts">
import {useAssignmentLabel} from '../composables/useAssignmentLabel'
const assignmentLabel=useAssignmentLabel()
import {computed,ref,watch} from 'vue'
import {locale} from '../i18n'
import {tr,type Item} from '../content06'
import {officeTemplates,roleNames,type TemplateRole} from '../officeTemplates'
defineProps<{members?:Item[],canApply?:boolean}>()
defineEmits<{apply:[id:string]}>()
const index=ref(0)
const owners=ref<Partial<Record<TemplateRole,string>>>({})
watch(index,()=>owners.value={})
const scene=computed(()=>officeTemplates[index.value])
const roles=computed(()=>[...new Set(scene.value.steps.map(s=>s.role))].filter(r=>r!=='self'))
const order=(id:string)=>scene.value.steps.findIndex(s=>s.id===id)+1
</script>
<template>
 <section class="templates">
  <div class="row06">
   <label>{{tr('工作示例','Example')}}
    <select v-model="index">
     <option v-for="(item,i) in officeTemplates" :key="item.id" :value="i">{{item.name[locale]}}</option>
    </select>
   </label>
   <small>v{{scene.version}}</small>
   <button v-if="canApply" class="primary06" @click="$emit('apply',scene.id)">{{tr('把步骤加入待办清单','Add steps to notes')}}</button>
  </div>
  <table>
   <thead><tr><th>#</th><th>{{tr('要做什么','Work')}}</th><th v-if="roles.length">{{tr('谁来做','Role')}}</th><th>{{tr('先完成哪步','After step')}}</th></tr></thead>
   <tbody><tr v-for="(step,i) in scene.steps" :key="step.id">
    <td>{{i+1}}</td><td>{{step.name[locale]}}</td>
    <td v-if="roles.length">{{members?.find(m=>m.id===owners[step.role])?.name||roleNames[step.role][locale]}}</td>
    <td>{{step.after.map(order).join(', ')||'—'}}</td>
   </tr></tbody>
  </table>
  <p v-if="!roles.length">{{tr('个人清单只保存为自己的速记。','Personal lists are saved as private notes only.')}}</p>
  <details v-else-if="members?.length">
   <summary>{{tr('试排人选','Try assigning people')}}</summary>
   <p>{{tr('选择同事后，表格会显示分工。仅供预览，不派单、不授权。','Choose teammates to preview responsibilities. No assignments and no permissions are granted.')}}</p>
   <div class="grid06">
    <label v-for="r in roles" :key="r">{{roleNames[r][locale]}}
     <select v-model="owners[r]">
      <option :value="undefined">{{tr('暂不指定','Unassigned')}}</option>
      <option v-for="m in members" :key="m.id" :value="m.id">{{assignmentLabel(m)}}</option>
     </select>
    </label>
   </div>
  </details>
 </section>
</template>
<style scoped>
.templates{min-width:0;font-size:14px;line-height:1.55;overflow-wrap:anywhere;color:#1d302c}
label,.row06{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
select{max-width:100%;padding:6px 10px;border:1px solid #dfe7e4;border-radius:6px;background:white;color:inherit;font:inherit}
table{width:100%;border-collapse:collapse;margin:14px 0;text-align:left}
td,th{padding:9px 8px;border-bottom:1px solid #dfe7e4}
th{font-weight:500;background:#f7faf9}
th,small,p{color:#667772;font-size:13px}
summary{color:#166553;cursor:pointer;width:fit-content}
.row06 button{margin-left:auto}
</style>
