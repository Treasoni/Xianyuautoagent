<script setup lang="ts">
import { computed,ref,watch,onMounted,onBeforeUnmount,nextTick } from 'vue'
import {ElDrawer} from 'element-plus'
import { LayoutDashboard, MessagesSquare, Package, Bot, Database, FlaskConical, ClipboardList, Store, ChartNoAxesCombined, Bell, Settings2, LogOut, Menu, X, RefreshCw, BellRing, ChevronDown, ShieldAlert } from 'lucide-vue-next'
import { state, signedIn, shop, todos, ready, route, connection, boot, stop, go, refresh, ask, error, modalOrder, request } from './store'
import Auth from './Auth.vue'
import Home from './Home.vue'
import Chat from './Chat.vue'
import Inventory from './Inventory.vue'
import Orders from './Orders.vue'
import OrderView from './OrderView.vue'
import Config from './Config.vue'
import Audit from './Audit.vue'
import System from './System.vue'

const groups=[
  {name:'日常运营',pages:[['home','工作台',LayoutDashboard],['chat','会话中心',MessagesSquare],['sim','模拟交易',FlaskConical],['orders','订单管理',ClipboardList]]},
  {name:'店铺管理',pages:[['shops','我的店铺',Store],['products','商品与规格',Package],['pools','库存管理',Database]]},
  {name:'配置与记录',pages:[['models','模型配置',Bot],['notices','通知与待办',Bell],['audit','日志中心',ChartNoAxesCombined],['system','系统设置',Settings2]]}
] as const
const page=computed(()=>groups.flatMap(g=>g.pages as readonly (readonly [string,string,unknown])[]).find(p=>p[0]===route.value)?.[1]||'工作台')
const drawer=ref(false),nav=ref<HTMLElement>(),failed=ref(''), refreshing=ref(false)
const media=window.matchMedia('(max-width:1020px)')
const mobile=ref(media.matches)
const resize=()=>{mobile.value=media.matches;drawer.value=false}
const focusContent=()=>nav.value?.focus({preventScroll:true})
const attach=()=>{drawer.value=false;modalOrder.value='';route.value=location.hash.slice(1)||'home';window.scrollTo({top:0});nextTick(focusContent)}
watch(page,n=>document.title=n+' · 鱼伴',{immediate:true})
const connect=async()=>{failed.value='';try{await boot()}catch(e){failed.value=(e as Error).message}}
onMounted(()=>{window.addEventListener('hashchange',attach);media.addEventListener('change',resize);connect()})
onBeforeUnmount(()=>{window.removeEventListener('hashchange',attach);media.removeEventListener('change',resize);stop()})
async function logout(){
  if(!await ask('未保存的表单内容将丢失。','退出当前登录？','退出登录'))return
  try{await request('/logout',{});stop();go('home')}catch(e){error(e)}
}
async function reload(){
  refreshing.value=true
  try{await refresh()}catch(e){error(e)}finally{refreshing.value=false}
}
</script>
<template>
<div v-if="!ready" class="splash">
 <img src="/fish.svg" width="56" alt="鱼伴">
 <template v-if="failed"><p>连接服务失败 · {{failed}}</p><button class="btn primary" @click="connect">重新连接</button></template>
 <p v-else>正在连接工作台…</p>
</div>
<Auth v-else-if="!signedIn"/>
<div v-else class="layout">
  <a class="skip" href="#" @click.prevent="nav?.focus()">跳到主要内容</a>
  <component :is="mobile?ElDrawer:'div'" v-bind="mobile?{modelValue:drawer,title:'导航',class:'nav-mobile',direction:'ltr',withHeader:false,size:'min(82vw, 280px)',showClose:false}:{}" @update:model-value="drawer=$event" @closed="focusContent">
    <aside>
      <a class="brand" href="#home" @click="drawer=false"><img src="/fish.svg" alt="">鱼伴 <span>客服台</span></a>
      <button class="icon close-nav" v-if="drawer" aria-label="收起导航" @click="drawer=false"><X/></button>
      <nav aria-label="页面导航">
        <div v-for="group in groups" :key="group.name">
          <div class="group">{{group.name}}</div>
          <a v-for="[key,title,icon] in group.pages" :key="key" :data-testid="'nav-'+key" :href="'#'+key" :aria-current="route===key?'page':undefined" @click="drawer=false">
            <component :is="icon"/>{{title}}<i v-if="key==='notices'&&todos.length" class="counter">{{todos.length}}</i>
          </a>
        </div>
      </nav>
      <footer class="row"><div class="avatar">管</div><div><b>管理员</b><small>个人工作台</small></div>
        <button class="icon push" aria-label="退出登录" title="退出登录" @click="logout"><LogOut/></button></footer>
    </aside>
  </component>
  <div class="workspace">
    <header class="row">
      <button class="icon mobile" @click="drawer=true" aria-label="打开导航"><Menu/></button>
      <b class="crumb">{{page}}</b>
      <span class="chip amber"><FlaskConical/>模拟环境</span>
      <div class="push row">
        <span class="runtime">{{state.models.some(m=>m.enabled)?'模型已启用':'本地规则'}} · {{state.channels.some(c=>c.enabled)?'通知外发已开启':'通知仅站内'}}</span>
        <span class="link-state" :class="{live:connection==='live'}"><i/>{{connection==='live'?'实时同步':connection==='loading'?'连接中':'重新连接中'}}</span>
        <label class="picker"><Store/><select aria-label="筛选店铺" v-model="shop"><option value="">全部店铺</option><option v-for="s in state.shops" :key="s.id" :value="s.id">{{s.name}}</option></select><ChevronDown/></label>
        <button class="icon refresh" :disabled="refreshing" @click="reload" title="刷新工作台" aria-label="刷新工作台"><RefreshCw :class="{spin:refreshing}"/></button>
        <button class="icon bell" aria-label="通知与待办" title="通知与待办" @click="go('notices')"><BellRing/><i v-if="todos.length"/></button>
      </div>
    </header>
    <main tabindex="-1" ref="nav" class="content">
      <div class="warning" v-if="state.frozen"><ShieldAlert/>已从备份恢复，自动处理暂停。<button @click="go('system')" class="text">前往核对</button></div>
      <div class="warning" v-if="connection==='reconnecting'">连接中断，正在重试。操作前请核对最新状态。</div>
      <Chat v-if="['chat','sim'].includes(route)" :simulation="route==='sim'"/>
      <Orders v-else-if="route==='orders'"/>
      <Inventory v-else-if="['shops','products','pools'].includes(route)" :key="route"/>
      <Config v-else-if="['notices','models'].includes(route)" :key="route"/>
      <Audit v-else-if="route==='audit'"/>
      <System v-else-if="route==='system'"/>
      <Home v-else/>
    </main>
    <OrderView v-if="modalOrder" :key="modalOrder" :id="modalOrder" @close="modalOrder=''"/>
  </div>
</div>
</template>
