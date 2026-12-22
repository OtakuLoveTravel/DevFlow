<script setup lang="ts">
import {computed,ref} from 'vue'
import {ElMessage} from 'element-plus'
import type {Row} from '../domain'
import {t} from '../i18n'
import {useWorkspace} from '../stores/workspace'
import {dispatchTest,testingMembers} from '../taskTesting'

const props=defineProps<{task:Row,compact?:boolean,disabled?:boolean}>()
const emit=defineEmits<{open:[id:string],changed:[]}>()
const store=useWorkspace(),busy=ref(false),choosing=ref(false),tester=ref(''),due=ref('')
const members=computed(()=>testingMembers(store.users,store.projects.find(p=>p.id===props.task.project_id)))
async function send(assigned=false){
 const source=props.task,account=store.user?.id
 if(props.disabled||busy.value||(assigned&&!tester.value)||!source.allowed_actions?.includes('dispatch_test'))return
 busy.value=true
 try{
  const result=await dispatchTest(source,assigned?tester.value:undefined,assigned?due.value:undefined)
  if(account!==store.user?.id||source.id!==props.task.id)return
  choosing.value=false
  ElMessage.success(result.reused?t('本次验收已派发测试工单'):t('已派发测试工单'))
  emit('changed')
  emit('open',result.ticket.id)
 }catch(e){
  ElMessage.error((e as Error).message)
  emit('changed')
 }finally{busy.value=false}
}
</script>
<template>
 <template v-if="task.allowed_actions?.includes('dispatch_test')">
  <el-button type="primary" :text="compact" :loading="busy" :disabled="disabled"
   :title="t('将标题和验收标准发布到本项目，待成员领取')" @click.stop="send()">{{t('派发测试工单')}}</el-button>
  <el-button v-if="!compact&&members.length" :disabled="disabled||busy" @click="choosing=true">{{t('指定测试人')}}</el-button>
  <el-dialog v-if="choosing" :model-value="true" append-to-body width="min(440px,94vw)"
   :title="t('派发测试工单')" :close-on-click-modal="false" :show-close="!busy" :close-on-press-escape="!busy" @close="choosing=false">
   <strong>{{task.title}}</strong>
   <el-form label-position="top" style="margin-top:16px" :disabled="busy">
    <el-form-item required :label="t('测试人')">
     <el-select v-model="tester" filterable :placeholder="t('选择测试人')">
      <el-option v-for="member in members" :key="member.id" :label="store.assignmentLabel(member,{due_date:due})" :value="member.id"/>
     </el-select>
    </el-form-item>
    <el-form-item :label="t('测试截止日期')"><el-date-picker :calendar-project="task.project_id" v-model="due" value-format="YYYY-MM-DD" style="width:100%"/></el-form-item>
   </el-form>
   <template #footer>
    <el-button :disabled="busy" @click="choosing=false">{{t('取消')}}</el-button>
    <el-button type="primary" :disabled="!tester" :loading="busy" @click="send(true)">{{t('派发给指定成员')}}</el-button>
   </template>
  </el-dialog>
 </template>
 <el-button v-else-if="task.test_ticket_id" type="primary" :text="compact" @click.stop="emit('open',task.test_ticket_id)">{{t('查看测试工单')}}</el-button>
 <el-button v-else-if="task.test_dispatched&&compact" type="primary" text @click.stop="emit('open',task.id)">{{t('已派测试')}}</el-button>
 <el-tag v-else-if="task.test_dispatched">{{t('已派测试')}}</el-tag>
</template>
