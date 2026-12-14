import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { createRouter, createWebHistory } from 'vue-router'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/dist/index.css'
import './styles.css'
import App from './App.vue'
const routes=['/','/tasks','/tasks/:id','/mine','/timeline','/reports','/assistant','/organization','/deployments','/customers','/branches','/settings','/automation'].map(path=>({path,component:{template:'<span />'}}))
const router=createRouter({history:createWebHistory(),routes})
createApp(App).use(createPinia()).use(router).use(ElementPlus,{locale:zhCn}).mount('#app')
