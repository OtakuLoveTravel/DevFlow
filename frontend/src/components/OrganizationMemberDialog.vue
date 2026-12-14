<script setup lang="ts">
import {t} from '../i18n'
import {computed,nextTick,ref} from 'vue'
import {ElMessage} from 'element-plus'
import {api} from '../api/client'
import {matchesKeyword} from '../composables/useKeywordFilter'
import type {Row} from '../domain'
import {useWorkspace} from '../stores/workspace'

type Member={user_id:string;role:'member'|'manager'}
type Side='available'|'selected'
const props=defineProps<{row:Row;project:boolean;editable:boolean}>()
const emit=defineEmits<{close:[]}>()
const store=useWorkspace()
const actorId=store.user?.id
const canEdit=computed(()=>props.editable&&actorId===store.user?.id&&store.user?.role!=='viewer')
const busy=ref(false),conflict=ref(false),error=ref('')
const selected=ref<Member[]>([]),original=ref<Member[]>([])
const search=ref({available:'',selected:''})
const checked=ref<Record<Side,string[]>>({available:[],selected:[]})
const checkedSets=computed(()=>({available:new Set(checked.value.available),selected:new Set(checked.value.selected)}))
const dragging=ref<{from:Side;ids:string[]}|null>(null)
const people=computed(()=>new Map(store.users.map(u=>[u.id,u])))
const members=computed(()=>new Map(selected.value.map(m=>[m.user_id,m])))
const initial=computed(()=>new Map(original.value.map(m=>[m.user_id,m.role])))
const managers=computed(()=>selected.value.filter(m=>m.role==='manager'&&people.value.get(m.user_id)?.role!=='viewer'))
const sides=computed<Side[]>(()=>canEdit.value?['available','selected']:['selected'])
const options=computed(()=>{
 const current=selected.value.map(m=>people.value.get(m.user_id)??{id:m.user_id,name:t('未公开姓名的成员')})
 return {available:store.users.filter(u=>!members.value.has(u.id)),selected:current}
})
function rows(side:Side){
 return options.value[side].filter(u=>matchesKeyword(search.value[side],u.name,u.username,u.email))
}
function reset(){
 original.value=(props.row.members||[]).map(({user_id,role}:Member)=>({user_id,role}))
 selected.value=original.value.map(m=>({...m}))
 // 旧数据中团队主管可能漏记或仅记为普通成员。保留原名单进行并发校验。
 if(canEdit.value&&!props.project&&props.row.manager_id){
  const leader=selected.value.find(m=>m.user_id===props.row.manager_id)
  if(leader)leader.role='manager'
  else selected.value.push({user_id:props.row.manager_id,role:'manager'})
 }
 search.value={available:'',selected:''}
 checked.value={available:[],selected:[]}
 conflict.value=false
 error.value=''
}
reset()
const changes=computed(()=>{
 const added=selected.value.filter(m=>!initial.value.has(m.user_id)).length
 const removed=original.value.filter(m=>!members.value.has(m.user_id)).length
 const changed=selected.value.filter(m=>initial.value.has(m.user_id)&&m.role!==initial.value.get(m.user_id)).length
 return {added,removed,changed,any:!!(added||removed||changed)}
})
function requiredManager(id:string){
 return props.project?managers.value.length===1&&managers.value[0]?.user_id===id:props.row.manager_id===id
}
function removable(id:string){
 return !requiredManager(id)&&!(props.project&&id===actorId&&initial.value.has(id))
}
function selectable(side:Side,id:string){
 return side==='available'?!members.value.has(id)&&people.value.has(id):members.value.has(id)&&removable(id)
}
const visible=computed(()=>({available:rows('available'),selected:rows('selected')}))
const checkable=computed(()=>({
 available:visible.value.available.map(u=>u.id),
 selected:visible.value.selected.filter(u=>removable(u.id)).map(u=>u.id)
}))
function checkedIds(side:Side){
 return checkable.value[side].filter(id=>checkedSets.value[side].has(id))
}
function toggleAll(side:Side,on:boolean){
 checked.value[side]=on?[...checkable.value[side]]:[]
}
function move(from:Side,ids:string[]){
 if(!canEdit.value||busy.value)return
 const batch=new Set(ids.filter(id=>selectable(from,id)))
 if(!batch.size)return
 if(from==='available'){
  for(const id of batch)selected.value.push({user_id:id,role:initial.value.get(id)||'member'})
 }else{
  if(props.project&&!managers.value.some(m=>!batch.has(m.user_id))){
   error.value=t('请至少保留一位项目负责人，可先设置新的负责人。')
   return
  }
  selected.value=selected.value.filter(m=>!batch.has(m.user_id))
 }
 checked.value[from]=checked.value[from].filter(id=>!batch.has(id))
 error.value=''
}
function setRole(id:string,role:string){
 const member=members.value.get(id)
 if(!canEdit.value||busy.value||!member||requiredManager(id))return
 if(role!=='manager'&&role!=='member')return
 if(role==='manager'&&people.value.get(id)?.role==='viewer'&&initial.value.get(id)!=='manager')return
 member.role=role
 error.value=''
}
function startDrag(event:DragEvent,from:Side,id:string){
 if(!canEdit.value||busy.value||!selectable(from,id)){event.preventDefault();return}
 const group=checkedIds(from)
 dragging.value={from,ids:group.includes(id)?group:[id]}
 if(event.dataTransfer){
  event.dataTransfer.effectAllowed='move'
  event.dataTransfer.setData('text/plain',t('成员'))
 }
}
function drop(side:Side){
 const source=dragging.value
 dragging.value=null
 if(source&&source.from!==side)move(source.from,source.ids)
}
async function reload(){
 if(busy.value||!canEdit.value)return
 busy.value=true
 try{await store.refresh();await nextTick();reset()}
 catch{error.value=t('加载最新名单失败，请重试。')}
 finally{busy.value=false}
}
async function save(){
 if(busy.value||!canEdit.value||conflict.value||!changes.value.any)return
 if(props.project&&!managers.value.length){error.value=t('请至少保留一位项目负责人。');return}
 if(!props.project&&members.value.get(props.row.manager_id)?.role!=='manager'){error.value=t('请保留当前团队主管。');return}
 busy.value=true
 error.value=''
 try{
  await api('/'+(props.project?'projects':'teams')+'/'+props.row.id+'/members','PUT',
   {members:selected.value,expected_members:original.value})
  ElMessage.success(t('成员授权已保存'))
  try{await store.refresh()}catch{ElMessage.warning(t('授权已保存，名单刷新失败，请刷新页面。'))}
  emit('close')
 }catch(e){
  conflict.value=(e as {status?:number}).status===409
  error.value=conflict.value?t('其他人已更新名单。重新加载会放弃当前修改，请核对后再保存。'):(e as Error).message
 }finally{busy.value=false}
}
</script>

<template>
 <el-dialog :model-value="true" :title="row.name+' · '+(canEdit?t('管理成员'):t('查看成员'))"
  :width="canEdit?'min(940px,96vw)':'min(540px,96vw)'" class="compact-editor-dialog"
  align-center :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy" @close="!busy&&emit('close')">
  <p v-if="canEdit" class="instructions">{{ t('拖动人员，或勾选后批量移动。') }}{{project?t('项目须保留至少一位负责人。'):t('团队主管不能移出或更改角色。')}}{{ t('保存后生效。') }}</p>
  <div class="member-transfer" :class="{readonly:!canEdit}" :aria-busy="busy">
   <template v-for="side in sides" :key="side">
    <div v-if="side==='selected'&&canEdit" class="move-buttons">
     <el-button type="primary" :disabled="busy||!checkedIds('available').length" @click="move('available',checkedIds('available'))">
      {{ t('加入') }} {{checkedIds('available').length||''}}<span aria-hidden="true">→</span>
     </el-button>
     <el-button :disabled="busy||!checkedIds('selected').length" @click="move('selected',checkedIds('selected'))">
      <span aria-hidden="true">←</span> {{ t('移出') }} {{checkedIds('selected').length||''}}
     </el-button>
    </div>
    <section :class="['member-pane',side,{target:dragging&&dragging.from!==side}]"
     @dragover.prevent @drop.prevent="drop(side)">
     <header>
      <b>{{side==='available'?t('待选成员'):canEdit?t('已选成员'):t('成员名单')}} · {{options[side].length}}</b>
      <label v-if="canEdit">
       <input type="checkbox" :disabled="busy||!checkable[side].length"
        :indeterminate="checkedIds(side).length>0&&checkedIds(side).length<checkable[side].length"
        :checked="!!checkable[side].length&&checkedIds(side).length===checkable[side].length"
        @change="toggleAll(side,($event.target as HTMLInputElement).checked)"/>{{ t('全选当前结果') }}
      </label>
     </header>
     <el-input v-model="search[side]" clearable :placeholder="t('搜索姓名、账号或邮箱')"
      :aria-label="side==='available'?t('搜索待选成员'):t('搜索已选成员')" @input="checked[side]=[]"/>
     <ul :aria-label="side==='available'?t('待选成员'):t('已选成员')">
      <li v-for="u in visible[side]" :key="u.id" :class="{checked:checkedSets[side].has(u.id)}"
       :draggable="canEdit&&!busy&&selectable(side,u.id)"
       @dragstart="startDrag($event,side,u.id)" @dragend="dragging=null">
       <label class="member-identity">
        <input v-if="canEdit" type="checkbox" :value="u.id" v-model="checked[side]"
         :disabled="busy||!selectable(side,u.id)" :aria-label="t('选择{name}',{name:u.name})"/>
        <span><strong>{{u.name}}</strong><small v-if="u.active===false"> {{ t('· 登录已停用') }}</small>
         <small class="account" :title="u.email||u.username">{{u.email||u.username}}</small>
        </span>
       </label>
       <template v-if="side==='selected'">
        <select v-if="canEdit" :aria-label="u.name+t('的角色')" :value="members.get(u.id)?.role"
         :disabled="busy||requiredManager(u.id)" @change="setRole(u.id,($event.target as HTMLSelectElement).value)">
         <option value="member">{{ t('成员') }}</option>
         <option v-if="u.role!=='viewer'||initial.get(u.id)==='manager'" value="manager">{{project?t('负责人'):t('主管')}}</option>
        </select>
        <span v-else>{{members.get(u.id)?.role==='manager'?(project?t('负责人'):t('主管')):t('成员')}}</span>
       </template>
       <button v-if="canEdit" type="button" class="move-one" :disabled="busy||!selectable(side,u.id)"
        :aria-label="(side==='available'?t('加入'):t('移出'))+u.name" @click="move(side,[u.id])">
        {{side==='available'?t('加入'):t('移出')}}
       </button>
      </li>
      <li v-if="!visible[side].length" class="empty">{{search[side]?t('暂无匹配成员'):side==='available'?t('暂无待选成员'):t('暂无成员')}}</li>
     </ul>
    </section>
   </template>
  </div>
  <template #footer>
   <div v-if="error" role="alert" class="member-error">{{error}}
    <el-button v-if="conflict" link type="primary" :disabled="busy" @click="reload">{{ t('重新加载名单') }}</el-button>
   </div>
   <div class="member-footer">
    <span v-if="canEdit" role="status">
     <span v-if="changes.any">{{ t('新增 {added} 人 · 移出 {removed} 人 · 调整角色 {changed} 人',changes) }}</span>
     <span v-else>{{ t('尚未修改') }}</span>
    </span>
    <div>
     <el-button :disabled="busy" @click="emit('close')">{{canEdit?t('取消'):t('关闭')}}</el-button>
     <el-button v-if="canEdit" type="primary" :loading="busy" :disabled="!changes.any||conflict" @click="save">{{ t('保存授权') }}</el-button>
    </div>
   </div>
  </template>
 </el-dialog>
</template>

<style scoped>
.instructions{margin:0 0 12px;font-size:13px;color:#50665d}
.member-transfer{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);align-items:center;gap:12px}
.member-transfer.readonly{grid-template-columns:minmax(0,1fr)}
.member-pane{min-width:0;padding:12px 12px 0;align-self:stretch;border:1px solid #dce7e1;border-radius:10px;background:#fcfefd}
.member-pane.target{border-color:#22745f;background:#eef9f3}
.member-pane header,.member-pane label,.member-pane li,.member-footer{display:flex;align-items:center;gap:8px}
.member-pane header,.member-footer{justify-content:space-between;flex-wrap:wrap}
.member-pane header{font-size:13px;color:#27463b;margin-bottom:10px}
.member-pane label{cursor:pointer;min-width:0;color:#516a60;font-size:12px}
.member-pane input[type=checkbox]{width:16px;height:16px;flex:none;margin:0;accent-color:#20745e}
.member-pane ul{list-style:none;padding:0;overflow:auto;overscroll-behavior:contain;margin:8px 0 0;height:clamp(155px,46dvh,420px)}
.member-pane li{padding:5px 2px;border-top:1px solid #e7eeea;min-height:52px;font-size:13px}
.member-pane li[draggable=true]{cursor:grab}
.member-pane li.checked{background:#e7f4ee}
.member-identity{flex:1;overflow-wrap:anywhere;align-self:stretch}
.member-identity strong{color:#203f34;font-size:13px;font-weight:550}
.member-identity small{color:#63756e;font-size:11px}
.account{display:block;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.member-identity span{min-width:0}
.member-pane select,.move-one{height:32px;flex:none;background:white;border:1px solid #ccdcd4;border-radius:6px;color:#284a3c;font-size:12px;cursor:pointer}
.move-one{min-width:40px;color:#146451}
.selected .move-one{color:#9d4737}
.member-pane :disabled{color:#75837d;background-color:#f3f6f5;cursor:default}
.move-buttons{display:grid;gap:10px}
.move-buttons .el-button{margin:0;min-width:90px}
.member-pane .empty{color:#63756e;justify-content:center}
.member-error{text-align:left;color:#aa4138;font-size:13px;margin:0 0 6px;overflow-wrap:anywhere}
.member-footer{font-size:12px;color:#536e63}
.member-footer>div{margin-left:auto}
@media(max-width:740px){
 .member-transfer{grid-template-columns:minmax(0,1fr);gap:7px}
 .member-pane{padding:8px 8px 0}
 .member-pane header{margin-bottom:6px}
 .member-pane ul{height:clamp(106px,calc(50dvh - 235px),200px)}
 .readonly ul{height:45dvh}
 .member-pane select,.move-one{height:36px}
 .move-buttons{display:flex;justify-content:center}
 .move-buttons span{transform:rotate(90deg)}
 .instructions{font-size:12px;margin-bottom:6px}
}
</style>
