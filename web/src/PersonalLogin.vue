<script setup lang="ts">
import {computed,onMounted,onBeforeUnmount,watch} from 'vue'
import {Check,MessagesSquare,QrCode,RefreshCw,Unplug} from 'lucide-vue-next'
import type {Account,Product} from './assist'
import {labels,usePersonalLogin} from './personal'
import LiveInbox from './LiveInbox.vue'
import {autoReplies} from './live'

const props=defineProps<{account:Account;paused:boolean;products?:Product[]}>()
defineEmits<{settings:[id:string]}>()
const {state,actions,busy,issue,blocked,refresh,act}=usePersonalLogin(props)
watch(state,s=>{
  if(s&&s.status!=='connected')autoReplies.delete(props.account.id)
})
const badge=computed(()=>{
  if(!state.value)return 'muted'
  if(state.value.status==='connected')return 'mint'
  if(['verify','confirm','expired','failed','mismatch','conflict'].includes(state.value.status))return 'amber'
  return actions.value?.poll?'blue':'muted'
})
function checkOnFocus(){
  if(state.value)void refresh()
}
onMounted(()=>{
  void refresh()
  window.addEventListener('focus',checkOnFocus)
})
onBeforeUnmount(()=>window.removeEventListener('focus',checkOnFocus))
</script>

<template>
  <section id="personal-login" class="card login" data-testid="personal-login" aria-label="闲鱼网页登录">
    <div class="row intro">
      <span class="tile mint"><QrCode/></span>
      <div class="fill" role="status" aria-live="polite">
        <div class="row wrap title">
          <h2>闲鱼网页登录</h2>
          <span class="chip" :class="badge" data-testid="personal-status">{{state?labels[state.status]:issue?'状态未知':'读取中'}}</span>
          <span v-if="state?.bound&&!actions?.messages" class="bound">档案已关联</span>
        </div>
        <p v-if="state?.hint">{{state.hint}}</p>
        <p v-if="state?.identity&&(actions?.confirm||actions?.messages)" class="identity">
          <b>{{state.identity}}</b> · 档案「{{account.name}}」
        </p>
        <p v-if="blocked&&state?.status!=='unavailable'">当前档案已暂停或过期，暂时无法登录或打开消息。</p>
        <p v-if="issue" class="issue">{{issue}}</p>
        <small>点「打开消息」进入标签 1。在官网选择一个会话时，监听和自动回复需分别开启。也可在下方设置本次登录的新客接待。关闭专用窗口后需重新扫码。</small>
        <small>本机用官网显示的本人昵称和头像生成核对码，无法唯一识别平台账号。改名或更换头像后可能需重新关联。</small>
      </div>
    </div>
    <div class="row wrap controls">
      <template v-if="actions">
        <button v-if="actions.start||state?.status==='unavailable'" class="btn primary" data-testid="personal-start"
          :disabled="!!busy||blocked||!actions.start" @click="act('start')">
          <QrCode/>{{busy==='start'?'正在打开…':actions.start&&state?.status!=='idle'?'重新扫码':'扫码登录'}}
        </button>
        <button v-if="actions.confirm" class="btn primary" data-testid="personal-confirm"
          :disabled="!!busy||blocked" @click="act('confirm')"><Check/>核对无误，确认关联</button>
        <button v-if="actions.messages" class="btn primary" data-testid="personal-messages"
          :disabled="!!busy||blocked" title="打开第一个官网消息标签" @click="act('messages')"><MessagesSquare/>打开消息</button>
        <button v-if="actions.disconnect" class="btn" data-testid="personal-disconnect"
          :disabled="!!busy" @click="act('disconnect')"><Unplug/>断开连接</button>
        <button v-if="actions.forget" class="text unbind" data-testid="personal-forget" :disabled="!!busy" @click="act('forget')">解除关联</button>
      </template>
      <button class="icon" :disabled="!!busy" title="刷新登录状态" aria-label="刷新登录状态" data-testid="personal-refresh" @click="refresh">
        <RefreshCw/>
      </button>
    </div>
  </section>
  <LiveInbox v-if="state?.bound&&actions?.messages&&!blocked" :account="account" :products="products??[]"
    :session="state.session" @settings="$emit('settings',$event)"/>
</template>

<style scoped>
.login{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:18px 20px;background:linear-gradient(105deg,#eefaf5,#fff 78%);border-color:#c9e9dc;scroll-margin-top:120px}
.intro{align-items:flex-start;flex:1 1 340px}
.title,.controls{gap:8px}
.title{margin-bottom:4px}
.title h2{font-size:16px}
.login p{color:var(--ink);line-height:1.6;font-size:13px}
.login small{margin-top:4px}
.identity b,.bound{color:var(--deep)}
.bound{font-size:12px}
.login .issue,.unbind{color:#a33332}
.controls{max-width:44%;justify-content:flex-end}
.controls .text{min-height:36px;padding-inline:4px}
@media(max-width:880px){
  .login{flex-direction:column;align-items:stretch;gap:12px;padding:14px}
  .intro{flex:auto}
  .controls{max-width:none;justify-content:flex-start}
  .controls .icon{margin-left:auto}
  .controls .btn{padding-inline:10px}
}
</style>
