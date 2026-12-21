<script setup lang="ts">
import {computed,onMounted,onScopeDispose,ref,shallowRef} from 'vue'
import {ElMessage} from 'element-plus'
import {useWorkspace} from '../stores/workspace'
import {useAutomationData} from '../automation'
import type {Row} from '../domain'
import {locale,t} from '../i18n'
import {desktop} from '../desktop'
import {checkSignature,copyInstallText,knownClient,olderPluginReport,pluginNames,verifyManifest,type PluginClient,type Plugin} from '../pluginInstall'

const props=defineProps<{client:string}>()
const manifest=shallowRef<Map<PluginClient, Plugin>>()
const store=useWorkspace()
const site=location.origin
const http=location.protocol==='http:'
const verified=ref(false)
const {value:devices,refresh,error}=useAutomationData<{devices:Row[]}>(()=>'/devices',()=>store.user?.id)
const matches=computed(()=>devices.value?.devices?.filter(d=>d.client===props.client&&!d.revoked)||[])
const en=computed(()=>locale.value==='en-US')
// 同一客户端可以分别登记对话插件和执行器，两者的版本号不能直接比较。
function connectionKind(device:Row){
  if(!Array.isArray(device.capabilities))return 'unknown'
  if(device.capabilities.includes('execute'))return 'worker'
  return device.capabilities.includes('workbench')?'plugin':'unknown'
}
function versionLabel(device:Row){
  switch(connectionKind(device)){
    case 'worker':return en.value?'Background worker version':'后台执行器版本'
    case 'plugin':return en.value?'Last plugin report':'交互插件最近上报'
    default:return t('上次连接版本')
  }
}
function connectionStatus(device:Row){
  if(device.paused)return t('已暂停')
  if(connectionKind(device)==='worker')return device.enabled?t('后台执行已启用'):t('后台执行未启用')
  if(device.can_claim)return t('直接领取和批量送验')
  if(device.can_work)return device.client==='codex'?t('对话处理 · 可按任务授权自动接力'):t('对话处理 · 逐次确认')
  if(connectionKind(device)==='plugin')return en.value?'In-chat execution unavailable':'未开通对话处理'
  return en.value?'Capabilities not reported':'未上报可用功能'
}
const failed=ref(false)
const plugin=computed(()=>knownClient(props.client)?manifest.value?.get(props.client):undefined)
const manual=ref('')
const controller=new AbortController()
onScopeDispose(()=>controller.abort())
async function load(){
  failed.value=false
  try{
    const response=await fetch('/agent-subscription/v2/manifest.json',{
      redirect:'error',cache:'no-store',signal:controller.signal
    })
    if(!response.ok)throw Error()
    const entries=verifyManifest(await response.json(),site)
    const current=knownClient(props.client)?entries.get(props.client):undefined
    if(current)verified.value=await checkSignature(current)
    if(current?.sidecar)verified.value=(await checkSignature(current.sidecar))&&verified.value
    manifest.value=entries
  }catch{failed.value=true}
}
onMounted(load)
async function copy(text:string){
  manual.value=''
  if(await copyInstallText(text))ElMessage.success(t('已复制'))
  else manual.value=text
}
</script>
<template>
<section class="plugin-panel">
  <RouterLink :to="desktop?'/feature-01':'/automation'">{{ desktop?t('返回连接插件'):t('返回智能订阅') }}</RouterLink>
  <nav :aria-label="t('选择客户端')">
    <RouterLink v-for="(label,key) in pluginNames" :key="key" :to="{path:'/automation',query:{install:key}}"
      replace :aria-current="client===key?'page':undefined">{{ label }}</RouterLink>
  </nav>
  <p v-if="failed" role="alert">{{ t('无法读取清单、来源不一致或签名校验失败。请核对站点和发布版本。') }}
    <button type="button" @click="load">{{ t('重试') }}</button>
  </p>
  <p v-else-if="!manifest" role="status">{{ t('正在核对安装包…') }}</p>
  <p v-else-if="!plugin" role="alert">{{ t('客户端不可用，请重新选择。') }}</p>
  <template v-else>
    <h3>{{ pluginNames[plugin.client] }} · {{en?'Available package':'可安装插件'}} v{{ plugin.version }}</h3>
    <p v-if="plugin.publisher">{{t('发布者')}}　{{plugin.publisher}}　{{plugin.supported_os?.map(os=>({macos:'macOS',windows:'Windows',linux:'Linux'} as Record<string,string>)[os]||os).join(' / ')}}</p>
    <p>{{t('来源')}} · {{site}} · {{verified?t('签名与清单一致'):t('浏览器未验证签名')}}</p>
    <p v-if="http" role="alert">{{t('HTTP 明文传输可能泄露凭证或被篡改。仅限可信网络，请先向管理员核对发布指纹。')}}</p>
    <p v-if="!verified" role="alert">{{t('当前环境不支持 WebCrypto 或 Ed25519。下载分离签名后，请在可信设备上离线验签。')}}</p>
    <details class="signature">
      <summary>{{t('核对发布指纹与来源')}}</summary>
      <p>{{t('请通过独立渠道向管理员核对 Ed25519 公钥指纹，确认一致后再安装。')}}</p>
      <code>SHA-256 · {{plugin.signature.fingerprint}}</code>
      <p>{{t('请从管理员处获取可信的 verify.cjs、指纹与版本。将命令中的占位路径替换为实际文件路径。')}}</p>
      <code>node verify.cjs "{{t('安装包路径')}}" "{{t('签名文件路径')}}" "{{t('可信指纹')}}" "{{site}}" "{{plugin.version}}"</code>
      <a :href="plugin.signature_url" :download="client+'-signature.json'">{{t('下载分离签名')}}</a>
    </details>
    <p v-if="client==='codex'&&desktop">{{ t('复制下面的安装指令，粘贴到 Codex 对话里，核对服务地址后发送。') }}</p>
    <p v-else-if="client==='codex'">{{ t('打开 Codex 后核对预填指令并发送。浏览器未唤起应用时，可复制指令到客户端。') }}</p>
    <p v-else-if="client==='claude'">{{ t('双击下载的 .mcpb 文件，在 Claude Desktop 核对来源并安装。') }}</p>
    <p v-else>{{ t('解压安装包后，在 macOS 或 Linux 运行 install.command，在 Windows 运行 install.cmd。') }}</p>
    <div class="choices">
      <a v-if="client==='codex'&&!desktop" class="primary" :href="'codex://new?prompt='+encodeURIComponent(plugin.prompt)">{{ t('在 Codex 中打开') }}</a>
      <a v-else-if="client!=='codex'" class="primary" :href="plugin.url" download>{{ t('下载插件') }} · {{ plugin.name }}</a>
      <button v-if="client!=='claude'" :class="{primary:desktop&&client==='codex'}" type="button" @click="copy(plugin.prompt)">{{ t('复制安装指令') }}</button>
      <a v-if="client==='codex'&&desktop" :href="plugin.url" download>{{ t('下载插件') }}</a>
    </div>
    <details v-if="plugin.sidecar">
      <summary>{{ t('可选 · 安装 CodeBuddy IDE 工作台侧栏') }}</summary>
      <p>{{ t('先连接 CodeBuddy IDE 插件。核对签名与摘要后，在扩展管理中选择从 VSIX 安装，再从活动栏打开 DevFlow。授权变更后，请点击侧栏右上角刷新。') }}</p>
      <a :href="plugin.sidecar.url" download>{{t('下载侧栏扩展')}} · {{plugin.sidecar.name}} · v{{plugin.sidecar.version}}</a>
      <code>SHA-256 · {{plugin.sidecar.sha256}}</code>
      <a :href="plugin.sidecar.url+'.signature.json'" download="workbench.vsix.signature.json">{{t('下载侧栏分离签名')}}</a>
    </details>
    <div class="notice">
      <strong>{{ t('首次连接时核对设备') }}</strong>
      <p>{{ t('打开插件后，浏览器会显示授权页。只授权刚刚发起连接且核对码一致的设备，选择允许访问的项目。无需手动创建密钥。') }}</p>
      <p v-if="client==='cursor'">{{t('试验版 · 本地 MCP。仅支持查询与可选的草稿创建。宿主兼容性待验证，无法显示卡片时请打开网页工作台。')}}</p>
      <p v-else>{{t('默认只读。创建草稿、指定设备和在此对话处理任务需分别授权。查询结果可能进入对话，请遵守组织的数据使用要求。')}}</p>
      <p v-if="client==='codex'">{{t('配对时可单独授权直接领取和批量送验。已有对话处理权限的 Codex 可在「在线 MCP」中调整此项。自动接力另行授权。')}}</p>
      <p v-else-if="client!=='cursor'">{{ t('在对话中处理本人已授权的执行任务，每次都需先在网页确认。后台执行需在智能订阅中另行启用。') }}</p>
    </div>
    <details>
      <summary>{{ client==='claude'?t('核对安装包'):t('命令安装与离线安装包') }}</summary>
      <template v-if="client!=='claude'">
        <p>{{ t('命令安装需要 Node.js 18 或更高版本。运行前请确认命令中的站点地址。') }}</p>
        <div v-for="([os,command]) in [['macOS / Linux',plugin.command],['Windows',plugin.windows_command]]" :key="os">
          <button type="button" @click="copy(command)">{{ t('复制安装命令') }} · {{ os }}</button>
          <code>{{ command }}</code>
        </div>
        <a :href="plugin.url" download>{{ t('下载插件') }} · {{ plugin.name }}</a>
      </template>
      <code>SHA-256 · {{ plugin.sha256 }}</code>
      <p>{{ t('订阅地址') }}　{{ plugin.subscription_url }}</p>
    </details>
    <details>
      <summary>{{t('更新与回退')}}</summary>
      <p v-if="client==='claude'">{{t('在 Claude Desktop 重新导入新版 .mcpb 文件。回退时重新导入已核验的旧版。')}}</p>
      <template v-else>
        <p>{{t('重新运行最新版安装命令可更新插件并保留上一版。回退时，在解压目录中运行以下命令。')}}</p>
        <code>node install.cjs --rollback</code>
        <p>{{t('可在本机查看安装历史。')}}</p>
        <code>~/.devflow/marketplaces/{{client}}/.devflow-managed.json</code>
      </template>
    </details>
    <h3>{{t('设备诊断')}}</h3>
    <p v-if="error" role="alert">{{error}}</p>
    <p v-else-if="devices&&!matches.length">{{t('尚无该客户端的设备记录。请在本机确认插件已启用，完成配对后查询任务。')}}</p>
    <p v-for="device in matches" :key="device.id">
      {{device.name}} · {{versionLabel(device)}} {{device.version||'—'}} · {{device.online?t('最近已连接'):t('最近未连接')}} ·
      {{connectionStatus(device)}}
      <small v-if="client==='codex'&&connectionKind(device)==='plugin'&&olderPluginReport(device.version,plugin.version)" class="version-note">
        {{en?'An older conversation may still be reporting this version. If you already updated, save your work, restart Codex, ask for your tasks in a new project conversation, then refresh here. There’s no need to pair again for a version difference.':'旧对话可能仍在上报这个版本。若已更新，请保存工作后重启 Codex，在项目中新开对话查询任务，再刷新这里。仅版本不同无需重新配对。'}}
      </small>
    </p>
    <div class="choices">
      <button type="button" @click="refresh">{{t('刷新')}}</button>
      <RouterLink to="/automation">{{t('打开任务工作台')}}</RouterLink>
      <RouterLink v-if="client!=='cursor'" :to="{path:'/automation',query:{preview:client==='codebuddy-ide'?'codebuddy':client}}">{{t('预览自动执行')}}</RouterLink>
    </div>
    <label v-if="manual">{{ t('无法自动复制，请选中下方内容手动复制。') }}
      <textarea readonly rows="4" :value="manual" @focus="($event.target as HTMLTextAreaElement).select()"/>
    </label>
  </template>
</section>
</template>
<style scoped>
@import './pluginPanel.css';
.plugin-panel{padding:0 0 18px;font-size:14px}
.version-note{display:block;line-height:1.6;margin-top:4px}
nav,.choices{display:flex;gap:14px;align-items:center;flex-wrap:wrap;margin:12px 0}
nav{border-bottom:1px solid #dce5e1;gap:0 20px}
nav a{padding:6px 0;border-bottom:2px solid transparent}
nav a[aria-current=page]{border-color:#176955;color:#105745;font-weight:600}
details{border-bottom:1px solid #dee9e4;padding:9px 0}
.signature{margin:0;border:0;padding:4px 0}
summary{cursor:pointer;color:#176955}details[open] summary{margin-bottom:8px}
code,textarea{display:block;width:100%;box-sizing:border-box;min-width:0;background:#f5f8f7;white-space:pre-wrap;padding:10px;border-radius:2px;margin:8px 0 14px}
</style>
