<script setup lang="ts">
import {computed,onMounted,reactive,ref,watch} from 'vue'
import {ElMessage} from 'element-plus'
import {api} from '../api/client'
import {useWorkspace} from '../stores/workspace'
import {nameOf,type Row} from '../domain'
const store=useWorkspace(),rows=ref<Row[]>([]),saving=ref(false),loading=ref(false),form=reactive({project_id:'',customer_id:'',local_directory:''})
const customers=computed(()=>store.customers.filter(c=>store.projectCustomers.some(r=>r.project_id===form.project_id&&r.customer_id===c.id)))
watch(()=>form.project_id,()=>{if(form.customer_id&&!customers.value.some(c=>c.id===form.customer_id))form.customer_id=''})
async function load(){loading.value=true;try{rows.value=await api('/workspaces')}catch(e){ElMessage.error((e as Error).message)}finally{loading.value=false}}
async function save(){if(!form.project_id||!form.local_directory.trim()){ElMessage.warning('请选择项目并填写本人本地目录');return}saving.value=true;try{await api('/workspaces','PUT',{project_id:form.project_id,customer_id:form.customer_id||null,local_directory:form.local_directory});form.local_directory='';await load();ElMessage.success('本人工作区已保存')}catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}}
async function remove(row:Row){saving.value=true;try{await api('/workspaces/'+row.id,'DELETE');await load()}catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}}
onMounted(load)
</script>
<template><h3>我的本地工作区</h3><p class="muted">目录仅本人可见。未指定客户时作为项目默认目录；客户目录优先使用。</p><el-form label-position="top" @submit.prevent="save"><div class="form-grid"><el-form-item label="项目"><el-select v-model="form.project_id"><el-option v-for="p in store.projects" :key="p.id" :label="p.name" :value="p.id"/></el-select></el-form-item><el-form-item label="客户（留空为项目默认）"><el-select v-model="form.customer_id" clearable><el-option v-for="c in customers" :key="c.id" :label="c.name" :value="c.id"/></el-select></el-form-item></div><el-form-item label="本人电脑上的目录"><el-input v-model="form.local_directory" placeholder="例如 /Users/me/work/product"/></el-form-item><el-button native-type="submit" type="primary" :loading="saving">保存本人目录</el-button></el-form><el-table :data="rows" v-loading="loading"><el-table-column label="项目"><template #default="{row}">{{nameOf(store.projects,row.project_id)}}</template></el-table-column><el-table-column label="客户"><template #default="{row}">{{row.customer_id?nameOf(store.customers,row.customer_id):'项目默认'}}</template></el-table-column><el-table-column prop="local_directory" label="本人目录" min-width="250"/><el-table-column label="操作" width="150"><template #default="{row}"><el-button text @click="Object.assign(form,{project_id:row.project_id,customer_id:row.customer_id||'',local_directory:row.local_directory})">编辑</el-button><el-button text type="danger" :disabled="saving" @click="remove(row)">删除</el-button></template></el-table-column></el-table><el-empty v-if="!loading&&!rows.length" description="尚未配置本人的本地目录"/></template>
