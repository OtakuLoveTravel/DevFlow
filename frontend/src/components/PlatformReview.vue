<script setup lang="ts">
import {computed,onMounted,onScopeDispose,ref} from 'vue'
import {api} from '../api/client'
import {t,locale} from '../i18n'
import {agentScopeNames} from '../agentCredentialScopes'

type Fields=Record<string,unknown>
type Review={
  account:string;plugin:string;title:string;action:string;expires_at:string
  ids:Fields;query:Fields;body:Fields;private_fields:string[];native_url?:string
}
const props=defineProps<{id:string}>()
const review=ref<Review>()
const busy=ref(false),error=ref(''),status=ref('')
const secrets=ref<Record<string,string|null>>({})
function clearPassword(field:string,event:Event){
  secrets.value[field]=(event.target as HTMLInputElement).checked?null:''
}
const result=ref<Fields>()
const controller=new AbortController()
const path='/platform-reviews/'+encodeURIComponent(props.id)
const labels=computed<Record<string,string>>(()=>({
  password:t('密码'),current_password:t('当前密码'),new_password:t('新密码'),
  token:t('验证码'),secret:t('密钥'),server_password:t('服务器密码'),database_password:t('数据库密码'),
  ident:t('对象编号'),name:t('名称'),role:t('角色'),title:t('标题'),username:t('账号'),
  expected_version:t('版本'),temp_password:t('临时密码'),credentials:t('初始账号'),source:t('来源'),
  summary:t('交付说明'),reason:t('原因'),progress:t('进度'),kind:t('类型'),
  completed_on:t('实际完成日期'),owner_team_id:t('主责团队'),customer_id:t('客户'),type:t('任务类型'),
  test_passed:t('已核对本轮测试结果，确认通过'),due_date:t('截止日期'),
  user_id:t('成员编号'),project_id:t('项目编号'),project_ids:t('授权项目'),scopes:t('权限'),
  account_access:t('按本人账号使用平台'),permanent:t('长期有效'),expires_in_days:t('有效天数'),
  task_id:t('任务编号'),credential_id:t('凭证编号'),delivery_id:t('交付编号'),delivery_version:t('交付版本'),
  assignee_id:t('执行人'),acceptor_id:t('验收人'),test_evidence:t('测试证据'),links:t('链接'),
  file_ids:t('附件'),server_ip:t('服务器 IP'),environment:t('环境'),status:t('状态'),notes:t('备注')
}))
const rows=computed(()=>review.value?[review.value.ids,review.value.query,review.value.body]
  .flatMap(group=>Object.entries(group||{})):[])
const ready=computed(()=>!!review.value&&!busy.value&&!status.value&&!review.value.native_url&&
  review.value.private_fields.every(key=>!!secrets.value[key]||
    (review.value?.action==='deployments.update'&&secrets.value[key]===null)))
function display(v:unknown,key?:string){
  if(typeof v==='boolean')return v?t('是'):t('否')
  if(Array.isArray(v)&&key==='scopes')return v.map(name=>agentScopeNames[name]||name).join(' · ')
  if(Array.isArray(v)&&!v.length&&key==='project_ids')return t('全部项目（含后续新增）')
  if(Array.isArray(v)&&v.every(item=>typeof item==='string'))return v.join(' · ')||'—'
  return typeof v==='string'?v:JSON.stringify(v,null,2)
}
const nativeURL=computed(()=>{
  const url=review.value?.native_url
  return url && /^\/(automation\?|api\/v1\/workspace-change\/|devflow-batch-publish\/|oauth\/authorize\?)/.test(url)?url:''
})
onMounted(async()=>{
  try{review.value=await api(path,'GET',undefined,{signal:controller.signal})}
  catch(e){error.value=(e as Error).message}
})
onScopeDispose(()=>{controller.abort();secrets.value={};result.value=undefined})
async function decide(decision:'approve'|'deny'){
  if(!review.value||busy.value||status.value||(decision==='approve'&&!ready.value))return
  busy.value=true
  try{
    const data=await api(path,'POST',{decision,...(decision==='approve'?{secrets:secrets.value}:{})},{signal:controller.signal})
    status.value=data.status
    if(data.status==='done'){
      if(review.value.action==='account.logout'){window.location.replace('/');return}
      const keys=['token','password','temp_password','credentials','source']
      const entries=Object.entries(data.result||{}).filter(([key])=>keys.includes(key))
      if(entries.length)result.value=Object.fromEntries(entries)
    }
  }catch(e){error.value=(e as Error).message}
  finally{secrets.value={};busy.value=false}
}
</script>
<template>
<section class="review panel">
  <RouterLink to="/feature-01">{{t('返回插件与设备')}}</RouterLink>
  <p v-if="error" role="alert">{{error}}</p>
  <p v-else-if="!review" role="status">{{t('加载中…')}}</p>
  <template v-else>
    <h2>{{locale==='en-US'?review.action:review.title}}</h2>
    <p class="muted">{{review.account}} · {{review.plugin}}</p>
    <template v-if="status">
      <p role="status">{{status==='done'?t('操作已完成'):t('已拒绝')}}</p>
      <template v-if="result">
        <p>{{t('仅显示一次，离开页面后无法再次查看。')}}</p>
        <div v-for="(value,key) in result" :key="key">
          <strong>{{key==='token'?t('访问令牌'):labels[key]||key}}</strong>
          <pre>{{display(value)}}</pre>
        </div>
        <button type="button" @click="result=undefined">{{t('隐藏')}}</button>
      </template>
    </template>
    <form v-else @submit.prevent="decide('approve')">
      <dl>
        <template v-for="([key,value],idx) in rows" :key="idx">
          <dt>{{labels[key]||key}}</dt><dd>{{display(value,key)}}</dd>
        </template>
      </dl>
      <div v-for="field in review.private_fields" :key="field">
        <label>{{labels[field]||field}}
          <input v-model="secrets[field]" type="password" :autocomplete="field==='current_password'?'current-password':'off'"
            :disabled="busy||secrets[field]===null" maxlength="8192" required>
        </label>
        <label v-if="review.action==='deployments.update'" class="clear-password">
          <input type="checkbox" :disabled="busy" :checked="secrets[field]===null" @change="clearPassword(field,$event)">
          {{t('清除此密码')}}
        </label>
      </div>
      <p class="muted">{{t('有效期至')}} {{new Date(review.expires_at).toLocaleString(locale)}}</p>
      <footer>
        <a v-if="nativeURL" :href="nativeURL" class="text-link">{{t('前往原页面确认')}}</a>
        <button v-else class="primary" type="submit" :disabled="!ready">{{t('确认操作')}}</button>
        <button type="button" :disabled="busy" @click="decide('deny')">{{t('拒绝')}}</button>
      </footer>
    </form>
  </template>
</section>
</template>
<style scoped>
.review{max-width:42rem;margin:0 auto;padding:clamp(14px,3vw,28px);overflow-wrap:anywhere}
.review h2{font-size:1.2rem;margin:20px 0 6px}
.review dl{display:grid;grid-template-columns:minmax(5rem,30%) 1fr;gap:10px}
.review dt{color:var(--el-text-color-secondary)}
.review dd,.review pre{white-space:pre-wrap;min-width:0;margin:0;user-select:text;unicode-bidi:plaintext}
.review pre{max-height:48vh;overflow:auto;padding:12px;background:var(--el-fill-color-light)}
.review label{display:grid;gap:6px;margin:12px 0}
.review .clear-password{display:flex;align-items:center}
.review input[type=password]{min-width:0;padding:9px;border:1px solid var(--el-border-color);border-radius:6px;background:var(--el-bg-color);color:inherit}
.review footer{display:flex;gap:10px;align-items:center}
</style>
