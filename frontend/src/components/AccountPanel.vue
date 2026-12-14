<script setup lang="ts">
import {reactive,ref} from 'vue'
import {ElMessage} from 'element-plus'
import {api} from '../api/client'
import {useWorkspace} from '../stores/workspace'

const store=useWorkspace()
const pending=ref<''|'email'|'code'|'password'>('')
const email=ref(''),token=ref(''),requested=ref('')
const password=reactive({current:'',next:'',confirm:''})
async function request(){
 if(pending.value)return
 const address=email.value.trim()
 if(!/^[^\s@]+@[^\s@]+$/.test(address)){ElMessage.warning('请填写有效邮箱地址');return}
 pending.value='email'
 try{
  await api('/auth/email/bind/request','POST',{email:address})
  requested.value=address
  token.value=''
  ElMessage.success('验证码已发送，请查收待绑定邮箱')
 }catch(e){ElMessage.error((e as Error).message)}
 finally{pending.value=''}
}
async function confirm(){
 if(pending.value)return
 if(!token.value.trim()){ElMessage.warning('请填写邮箱收到的验证码');return}
 pending.value='code'
 try{
  await api('/auth/email/bind/confirm','POST',{token:token.value.trim()})
  token.value='';requested.value='';email.value=''
  await store.refresh()
  ElMessage.success('邮箱绑定并验证成功')
 }catch(e){ElMessage.error((e as Error).message)}
 finally{pending.value=''}
}
async function changePassword(){
 if(pending.value)return
 if(!password.current||password.next.length<8||password.next!==password.confirm){
  ElMessage.warning('请填写当前密码，以及至少8位且一致的新密码')
  return
 }
 pending.value='password'
 try{
  await store.changePassword(password.current,password.next)
  Object.assign(password,{current:'',next:'',confirm:''})
  ElMessage.success('密码已修改')
 }catch(e){ElMessage.error((e as Error).message)}
 finally{pending.value=''}
}
</script>

<template>
 <div class="account-body">
  <section>
   <h3>我的账号</h3>
   <el-descriptions :column="1" border>
    <el-descriptions-item label="姓名">{{store.user?.name}}</el-descriptions-item>
    <el-descriptions-item label="用户名">{{store.user?.username||'—'}}</el-descriptions-item>
    <el-descriptions-item label="邮箱">
     {{store.user?.email||'未绑定'}}
     <el-tag v-if="store.user?.email" :type="store.user?.email_verified?'success':'warning'">{{store.user?.email_verified?'已验证':'未验证'}}</el-tag>
    </el-descriptions-item>
   </el-descriptions>
  </section>
  <section>
   <h3>绑定本人邮箱</h3>
   <p>验证后，这个邮箱可接收任务通知和你订阅的报告。</p>
   <el-form label-position="top" :disabled="!!pending" @submit.prevent="confirm" aria-label="绑定本人邮箱">
    <el-form-item label="待绑定邮箱">
     <div class="binding-row">
      <el-input v-model="email" type="email" placeholder="输入本人邮箱" autocomplete="email" @keydown.enter.prevent="request"/>
      <el-button :loading="pending==='email'" :disabled="!email.trim()" @click="request">{{requested&&requested===email.trim()?'重新发送验证码':'申请绑定验证码'}}</el-button>
     </div>
    </el-form-item>
    <el-form-item label="邮箱收到的验证码">
     <div class="binding-row">
      <el-input v-model="token" autocomplete="one-time-code" placeholder="输入验证码"/>
      <el-button native-type="submit" type="primary" :loading="pending==='code'" :disabled="!token.trim()">确认绑定</el-button>
     </div>
    </el-form-item>
    <p v-if="requested" role="status">验证码已发送至 {{requested}}。请使用该邮箱收到的验证码。</p>
   </el-form>
  </section>
  <section>
   <h3>修改登录密码</h3>
   <el-form label-position="top" :disabled="!!pending" @submit.prevent="changePassword">
    <div class="form-grid three">
     <el-form-item label="当前密码"><el-input v-model="password.current" type="password" show-password autocomplete="current-password"/></el-form-item>
     <el-form-item label="新密码（至少8位）"><el-input v-model="password.next" type="password" show-password autocomplete="new-password"/></el-form-item>
     <el-form-item label="确认新密码"><el-input v-model="password.confirm" type="password" show-password autocomplete="new-password"/></el-form-item>
    </div>
    <el-button native-type="submit" :loading="pending==='password'">修改密码</el-button>
   </el-form>
  </section>
 </div>
</template>

<style scoped>
.account-body{max-width:960px;padding:3px 0 12px;overflow-wrap:anywhere}
.account-body section+section{border-top:1px solid #e6ede8;margin-top:23px;padding-top:20px}
.account-body h3{font-size:15px;margin:0 0 15px;color:#223d35}
.account-body p{color:#64766e;font-size:13px;margin:-6px 0 16px;line-height:1.55}
.account-body :deep(.el-descriptions__label){width:120px}
.account-body :deep(.el-descriptions__content){word-break:break-word}
.account-body :deep(.el-tag){margin-left:6px}
.binding-row{display:grid;grid-template-columns:minmax(0,1fr) 142px;width:100%;max-width:600px;gap:12px;align-items:center}
.binding-row .el-input{min-width:0}
.binding-row .el-button{width:100%;margin:0}
@media(max-width:640px){
 .binding-row{grid-template-columns:minmax(0,1fr) 115px;gap:8px}
 .binding-row .el-button{padding:0 6px}
 .binding-row :deep(.el-input__wrapper){min-height:34px}
 .account-body :deep(.el-descriptions__label){width:76px}
}
@media(max-width:350px){.binding-row{grid-template-columns:1fr}}
</style>
