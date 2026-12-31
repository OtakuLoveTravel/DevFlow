import { createApp, h, watchEffect } from 'vue'
import { createPinia } from 'pinia'
import { createRouter, createWebHistory } from 'vue-router'
import {locale,t} from './i18n'
import en from 'element-plus/es/locale/lang/en'
import dayjs from 'dayjs'
import updateLocale from 'dayjs/plugin/updateLocale'
import 'dayjs/locale/zh-cn'
import { ElConfigProvider } from 'element-plus'
import { registerComponents } from './ui'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import './elementStyles'
import './styles.css'
import App from './App.vue'
const routes=['/','/feature-01','/feature-02','/feature-03','/feature-05','/feature-06','/office','/leave','/platform-review/:id','/tasks','/tasks/:id','/mine','/timeline','/documents','/reports','/assistant','/organization','/deployments','/customers','/branches','/settings','/automation'].map(path=>({path,component:{template:'<span />'}}))
const router=createRouter({history:createWebHistory(),routes:[
 {path:'/opc',component:{template:'<span />'}},
 ...routes,{path:'/feature-04',redirect:to=>({path:'/reports',query:{...to.query,tab:'activity'},hash:to.hash})}
]})
dayjs.extend(updateLocale)
dayjs.updateLocale('en',{weekStart:1})
watchEffect(()=>{
 document.documentElement.lang=locale.value
 document.title=t('研发任务中心')+' · DevFlow'
 dayjs.locale(locale.value==='en-US'?'en':'zh-cn')
})
const app=createApp({
 render:()=>h(ElConfigProvider,{locale:locale.value==='en-US'?en:zhCn},()=>h(App))
}).use(createPinia()).use(router)
registerComponents(app)
app.mount('#app')
