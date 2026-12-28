<script setup lang="ts">
import {t} from '../i18n'
import {useWorkspace} from '../stores/workspace'
const store=useWorkspace()
</script>

<template>
<el-select v-model="store.projectId" :aria-label="t('筛选项目')" filterable clearable :placeholder="t('全部项目')">
 <el-option v-for="p in store.projectOptions" :key="p.id" :label="p.name" :value="p.id"/>
</el-select>
<el-select v-model="store.customerId" :aria-label="t('筛选客户')" filterable clearable :placeholder="t('全部客户')">
 <el-option v-for="c in store.customerOptions.filter(c=>!store.projectId||store.projectCustomers.some(r=>r.project_id===store.projectId&&r.customer_id===c.id))" :key="c.id" :label="c.name" :value="c.id"/>
</el-select>
</template>
