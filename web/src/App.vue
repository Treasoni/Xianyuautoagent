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
import { BookOpenCheck, MessageSquareText, PauseCircle, PlayCircle } from 'lucide-vue-next'
import AssistWorkspace from './AssistWorkspace.vue'
import { write, useTask, activeAccount } from './store'
import {autoReplies,returnToLive} from './live'

const groups=[
  {name:'工作空间',pages:[['home','工作台',LayoutDashboard],['assist','辅助客服',MessageSquareText],['readonly','只读核对',ClipboardList],['access','店铺接入',BookOpenCheck]]},
  {name:'模拟运营',pages:[['chat','会话中心',MessagesSquare],['sim','模拟交易',FlaskConical],['orders','订单管理',ClipboardList],['shops','我的店铺',Store],['products','商品与规格',Package],['pools','库存管理',Database]]},
  {name:'配置与记录',pages:[['models','模型配置',Bot],['notices','通知与待办',Bell],['audit','日志中心',ChartNoAxesCombined],['system','系统设置',Settings2]]}
] as const
const page=computed(()=>groups.flatMap(g=>g.pages as readonly (readonly [string,string,unknown])[]).find(p=>p[0]===route.value)?.[1]||'工作台')
const assistant=computed(()=>['access','assist','readonly'].includes(route.value))
function returnToInbox(id:string){
  returnToLive.value=id
  go('assist')
}
function warnOnExit(event:BeforeUnloadEvent){
  if(!autoReplies.size)return
  event.preventDefault()
  event.returnValue=true
}
watch([signedIn,()=>state.value.paused,()=>state.value.frozen],()=>{
  if(!signedIn.value||state.value.paused||state.value.frozen){
    autoReplies.clear()
    returnToLive.value=''
  }
})
onMounted(()=>window.addEventListener('beforeunload',warnOnExit))
onBeforeUnmount(()=>window.removeEventListener('beforeunload',warnOnExit))
const {busy:changing,run:change}=useTask()
function emergency(){
  change(async()=>{
    const pause=!state.value.paused
    if(!pause && !await ask('恢复本地建议和模拟操作。已取消的请求不会重放。闲鱼网页登录需重新扫码，值守规则、模型和通知需手动启用，服务商查询需重新核验。','确认已核对在途任务？','恢复本地处理'))return
    await write('/assist/pause',{paused:pause},pause?'已暂停处理，模型和外发通知已停用':'本地处理已恢复')
  })
}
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
  if(!await ask('未保存的表单内容将丢失。本次登录打开的闲鱼专用窗口会关闭，下次需重新扫码。','退出当前登录？','退出登录'))return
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
      <span class="chip blue" v-if="route==='readonly'"><ClipboardList/>只读</span>
      <span class="chip mint" v-else-if="assistant"><MessageSquareText/>店铺</span>
      <span class="chip amber" v-else><FlaskConical/>模拟环境</span>
      <div class="push row">
        <span class="runtime" v-if="route==='readonly'">逐单核对 · 不改价或发货</span>
        <span class="runtime" v-else-if="assistant">本地档案 · 官网多会话客服</span>
        <span class="runtime" v-else>{{state.models.some(m=>m.enabled)?'演练模型已启用':'本地规则'}} · {{state.channels.some(c=>c.enabled)?'通知外发已开启':'通知仅站内'}}</span>
        <span class="link-state" :class="{live:connection==='live'}"><i/>{{connection==='live'?'本机已连接':connection==='loading'?'连接中':'重新连接中'}}</span>
        <label class="picker" v-if="!assistant"><Store/><select aria-label="筛选店铺" v-model="shop"><option value="">全部店铺</option><option v-for="s in state.shops" :key="s.id" :value="s.id">{{s.name}}</option></select><ChevronDown/></label>
        <span class="account-label clamp" v-else-if="activeAccount">{{activeAccount.name}}</span>
        <button class="btn halt" :class="{danger:!state.paused}" :disabled="changing" data-testid="safety-toggle" @click="emergency" :title="state.paused?'核对后恢复本地处理':'立即暂停建议和演练，停用模型与外发通知'">
          <PlayCircle v-if="state.paused"/><PauseCircle v-else/><span>{{state.paused?'恢复处理':'紧急暂停'}}</span>
        </button>
        <button class="icon refresh" :disabled="refreshing" @click="reload" title="刷新工作台" aria-label="刷新工作台"><RefreshCw :class="{spin:refreshing}"/></button>
        <button class="icon bell" aria-label="通知与待办" title="通知与待办" @click="go('notices')"><BellRing/><i v-if="todos.length"/></button>
      </div>
    </header>
    <main tabindex="-1" ref="nav" class="content">
      <div v-if="autoReplies.size" class="warning live-reminder" role="status" data-testid="live-reminder">
        <ShieldAlert/>切换页面或会话不会停止自动回复。点店铺查看或全部接管。
        <button v-for="[id,name] in autoReplies" :key="id" class="text" @click="returnToInbox(id)">{{name}}</button>
      </div>
      <div class="warning" role="status" v-if="state.paused"><PauseCircle/>已紧急暂停。建议、核对、模拟操作和新外发均已停止，已提交的请求可能仍在处理。恢复后需单独启用值守规则、模型和通知，服务商查询需重新核验。</div>
      <div class="warning" v-if="state.frozen"><ShieldAlert/>已从备份恢复，自动处理暂停。<button @click="go('system')" class="text">前往核对</button></div>
      <div class="warning" v-if="connection==='reconnecting'">连接中断，正在重试。操作前请核对最新状态。</div>
      <AssistWorkspace v-if="assistant" :access="route==='access'" :review="route==='readonly'"/>
      <Chat v-else-if="['chat','sim'].includes(route)" :simulation="route==='sim'"/>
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
<style scoped>
.live-reminder button{max-width:100%;overflow-wrap:anywhere;min-height:32px}
</style>
