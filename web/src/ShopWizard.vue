<script setup lang="ts">
import {onBeforeUnmount,onMounted,ref,watch} from 'vue'
import type {Account} from './assist'
import {ask,go,request,timestamp,useTask} from './store'
import {ArrowUpRight, RefreshCw} from 'lucide-vue-next'

interface State {personal:boolean;can_identify:boolean;connected:boolean;expires:number;reasons:string[]}
interface Review {ticket:string;confirm_before:number;nickname:string;suffix:string;expires:number}
const props=defineProps<{account:Account;paused:boolean}>()
const state=ref<State>(), candidate=ref<Review>(), message=ref('')
const {busy,run}=useTask()
let revision=0
const date=(n:number)=>new Date(n*1000).toLocaleString('zh-CN',{hour12:false})
async function load(){
  const n=++revision
  candidate.value=state.value=undefined
  message.value=''
  if(props.account.channel!=='partner')return
  try{
    const latest=await request<State>('/readonly/'+props.account.id)
    if(n===revision)state.value=latest
  }catch{if(n===revision)message.value='读取本机状态失败，请刷新。'}
}
onMounted(load)
watch([()=>props.account.id,()=>props.account.version,()=>props.paused],load)
watch(timestamp,now=>{
  if(candidate.value&&candidate.value.confirm_before*1000<=now){
    candidate.value=undefined
    message.value='店铺确认已过期，请重新识别。'
  }
  if(state.value?.connected&&state.value.expires*1000<=now)void load()
})
onBeforeUnmount(()=>{revision++})
function act(action:'identify'|'bind'|'disconnect'){
  run(async()=>{
    const n=revision
    const body={account_id:props.account.id,account_version:props.account.version}
    const disconnect=action==='disconnect'
    const match=candidate.value
    if(action==='identify'&&!await ask('向闲管家查询该应用已授权的店铺。仅在一个有效店铺时显示脱敏信息，不查询订单。','识别已授权的个人店铺？','查询店铺'))return
    if(action==='bind'&&(!match||!await ask('确认这是「'+props.account.name+'」的店铺？将再次核实店铺身份与有效期，连接最长保留 15 分钟。','确认这家店铺','确认连接')))return
    if(revision!==n||(!disconnect&&(!state.value?.can_identify||props.paused))||
      (action==='bind'&&match!==candidate.value))return
    message.value=''
    try{
      const result=await request<State|Review>('/readonly/'+action,disconnect?body:{...body,confirm:true,...(match?{ticket:match.ticket}:{})})
      if(n!==revision)return
      if('ticket' in result)candidate.value=result
      else {state.value=result;candidate.value=undefined}
    }catch(e){
      if(n!==revision)return
      await load()
      if(revision===n+1)message.value=e instanceof Error?e.message:'无法连接，请核对授权。'
    }
  })
}
</script>
<template>
  <section class="card padded stack compact wizard">
    <h2>个人店铺怎么用？</h2>
    <p>选择「仅在本地使用」并保存，去个人卖家助手扫码登录闲鱼官网。选好会话后可监听拟稿，再单独决定是否开启自动回复。</p>
    <button class="btn" @click="go('assist')" data-testid="wizard-local">去辅助客服</button>
    <details :open="account.channel==='partner'">
      <summary>可选 · 授权后查询一笔订单</summary>
      <div class="stack compact steps">
        <p>仅适用于已有闲管家自研进销存应用的店铺。需确认类目及订购权益，不能用它收发私信。</p>
        <a class="text" href="https://share.apifox.cn/3ac13d69-5a38-4536-ae9b-a54001854ef8/doc-8472075" target="_blank" rel="noopener noreferrer">查看服务商说明<ArrowUpRight/></a>
        <p>先选「授权服务商」，按真实材料填写类目、代号、有效期，核对商品、订单和退款三项，保存记录。</p>
        <p v-if="!state?.personal">首次使用请关闭旧程序，在便携包目录打开终端，执行 <code>.\Yuban.exe --personal</code>。在终端输入应用信息后回到此页。已有环境配置可直接去只读核对。</p>
        <template v-if="account.channel==='partner'">
          <div class="row wrap spread">
            <b data-testid="wizard-state">{{state?.connected?'店铺已核验':state?.personal?'已加载临时应用':'本机接入状态'}}</b>
            <button class="text" :disabled="busy" @click="load" data-testid="wizard-refresh"><RefreshCw/>刷新</button>
          </div>
          <p v-if="state?.connected" class="hint">本次只读连接截至 {{date(state.expires)}}</p>
          <div v-else-if="candidate" class="hint" data-testid="wizard-candidate">
            <b>昵称 {{candidate.nickname}}</b>
            <p v-if="candidate.suffix">授权编号尾号 {{candidate.suffix}}</p>
            <p>授权或订购截至 {{date(candidate.expires)}}。请核对这是否为当前档案的店铺，无法辨认时取消。</p>
            <p>请在 {{date(candidate.confirm_before)}} 前确认。</p>
          </div>
          <ul v-else-if="state&&!state.can_identify&&state.reasons.length"><li v-for="reason in state.reasons" :key="reason">{{reason}}</li></ul>
          <button v-if="state?.can_identify&&!candidate" class="btn primary" data-testid="wizard-identify" :disabled="busy||paused" @click="act('identify')">识别我的店铺</button>
          <button v-if="candidate" class="btn primary" data-testid="wizard-bind" :disabled="busy||paused" @click="act('bind')">核对无误，连接此店</button>
          <button v-if="state?.connected" class="btn primary" @click="go('readonly')">去只读核对</button>
          <button v-if="candidate||state?.connected" class="text" data-testid="wizard-cancel" :disabled="busy" @click="act('disconnect')">{{candidate?'取消识别':'断开连接'}}</button>
          <p v-if="message" class="warning" role="alert">{{message}}</p>
        </template>
      </div>
    </details>
    <details><summary>查看其他授权渠道</summary>
      <p>申请前按类目核实主体要求和接口用途。商品、订单、聊天和发货权限需逐项确认。</p>
      <a class="text" href="https://open.goofish.com/" target="_blank" rel="noopener noreferrer">闲鱼开放平台<ArrowUpRight/></a>
    </details>
  </section>
</template>
<style scoped>
.wizard{overflow-wrap:anywhere;gap:12px}
summary{cursor:pointer;color:var(--brand);font-weight:600}
.wizard details{border-top:1px solid var(--line);padding-top:12px}
.steps,.wizard details>p{margin-top:10px}
.wizard ul{margin:0;padding-left:18px}
.wizard li+li{margin-top:8px}
.wizard a{align-self:flex-start}
code{word-break:break-all}
</style>
