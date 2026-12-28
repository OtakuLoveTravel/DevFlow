<script setup lang="ts">
import {computed,ref} from 'vue'
import {ElMessage} from 'element-plus'
import type {Row} from '../domain'
import {t} from '../i18n'
import {useWorkspace} from '../stores/workspace'
import {dispatchStage,testingMembers,personalStage,type Stage} from '../taskTesting'

const props=defineProps<{task:Row,compact?:boolean,disabled?:boolean}>()
const emit=defineEmits<{open:[id:string],changed:[]}>()
const store=useWorkspace(),busy=ref(false),choosing=ref<Stage>(),assignee=ref(''),due=ref(''),passed=ref(false)
const members=computed(()=>testingMembers(store.users,store.projects.find(p=>p.id===props.task.project_id)))
const mine=computed(()=>members.value.find(m=>m.id===store.user?.id))
const labels=computed(()=>({
 development:{action:t('转开发'),sent:t('已转开发'),view:t('查看开发任务')},
 test:{action:t('转测试'),sent:t('已派测试'),view:t('查看测试工单')},
 operations:{action:t('转运维'),sent:t('已转运维'),view:t('查看运维工单')}
}))
const stages=computed(()=>{
 const available=(['development','test','operations'] as Stage[]).filter(stage=>
  props.task.allowed_actions?.includes('dispatch_'+stage)||props.task[stage+'_dispatched'])
 return props.compact?available.slice(0,1):available
})
function continueHere(stage:Stage){
 return stages.value[0]===stage&&personalStage(props.task,stage,mine.value?.id)
}
function takeNext(stage:Stage){
 if(!mine.value||!continueHere(stage)||stage==='operations')return
 assignee.value=mine.value.id
 due.value=''
 passed.value=false
 return send(stage)
}
function choose(stage:Stage){
 if(busy.value||props.disabled)return
 if(props.task[stage+'_dispatched']){
  emit('open',props.task[stage+'_ticket_id']||props.task.id)
  return
 }
 // 点击「转测试」只打开分派表单，明确选择后才发布。自己继续处理仍可直接接手。
 assignee.value=stage!=='test'&&mine.value&&(members.value.length===1||continueHere(stage))?mine.value.id:''
 due.value=''
 passed.value=false
 choosing.value=stage
}
async function send(stage:Stage){
 const source=props.task,account=store.user?.id
 if(props.disabled||busy.value||!source.allowed_actions?.includes('dispatch_'+stage))return
 if(stage==='operations'&&!passed.value)return
 busy.value=true
 try{
  const result=await dispatchStage(source,stage,assignee.value,due.value,passed.value)
  if(account!==store.user?.id||source.id!==props.task.id)return
  choosing.value=undefined
  if(result.reused||props.compact)ElMessage.success(result.reused?t('已打开本轮交接任务'):labels.value[stage].sent)
  emit('changed')
  emit('open',result.ticket.id)
 }catch(e){
  ElMessage.error((e as Error).message)
  emit('changed')
 }finally{busy.value=false}
}
</script>
<template>
 <template v-for="(stage,index) in stages" :key="stage">
  <el-button v-if="stage!=='operations'&&continueHere(stage)" type="primary" :text="compact" :loading="busy" :disabled="disabled"
    @click.stop="takeNext(stage)">{{stage==='test'?t('我来测试'):t('我来开发')}}</el-button>
  <el-button :type="index||(stage!=='operations'&&continueHere(stage))?'default':'primary'" :text="compact" :loading="busy" :disabled="disabled"
   @click.stop="choose(stage)">
    {{task[stage+'_ticket_id']?labels[stage].view:task[stage+'_dispatched']?labels[stage].sent:labels[stage].action}}
  </el-button>
 </template>
 <el-dialog v-if="choosing" :model-value="true" append-to-body width="min(450px,94vw)"
  :title="labels[choosing].action" :close-on-click-modal="false" :show-close="!busy" :close-on-press-escape="!busy" @close="choosing=undefined">
  <strong>{{task.title}}</strong>
  <p class="muted small">{{task.project_name}} · {{t('新任务由你验收，执行人可自行完成。')}}</p>
  <el-form label-position="top" :disabled="busy">
   <el-form-item :label="t('下一步由谁处理')">
    <el-select v-model="assignee" filterable :placeholder="t('待项目成员认领')">
     <el-option :label="t('待项目成员认领')" value=""/>
     <el-option v-for="member in members" :key="member.id" :value="member.id"
      :label="member.id===store.user?.id?t('我自己'):store.assignmentLabel(member,{due_date:due})"/>
    </el-select>
    <el-button v-if="mine&&assignee!==mine.id" type="primary" link @click="assignee=mine.id">{{t('我自己')}}</el-button>
   </el-form-item>
   <el-form-item :label="t('截止日期（可选）')">
    <el-date-picker :calendar-project="task.project_id" v-model="due" value-format="YYYY-MM-DD" style="width:100%"/>
   </el-form-item>
   <template v-if="choosing==='operations'">
    <el-checkbox v-model="passed">{{t('已核对本轮测试结果，确认通过')}}</el-checkbox>
    <p class="muted small">{{t('仅创建运维工单，不会执行部署。')}}</p>
   </template>
  </el-form>
  <template #footer>
   <el-button :disabled="busy" @click="choosing=undefined">{{t('取消')}}</el-button>
   <el-button type="primary" :disabled="choosing==='operations'&&!passed" :loading="busy" @click="send(choosing)">
    {{assignee?t('交给执行人'):t('发布待认领任务')}}
   </el-button>
  </template>
 </el-dialog>
</template>
