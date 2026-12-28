<script setup lang="ts">
import {computed,nextTick,onMounted,ref,watch} from 'vue'
import {Headset,MessagesSquare,Radio,RefreshCw,Send,Square} from 'lucide-vue-next'
import type {Account,Product} from './assist'
import {liveLabels,useLiveInbox} from './live'

const props=defineProps<{account:Account;products:Product[];session:string}>()
defineEmits<{settings:[id:string]}>()
const {state,items,ruleFor,selected,product,rule,qty,validQty,setup,can,pending,sending,target,
  ruleError,readError,feedback,updated,reload,act}=useLiveInbox(props)
const log=ref<HTMLElement>()
const roles={buyer:'买家',seller:'我方',other:'其他'}
const tone=computed(()=>state.value?.status==='auto'?'red':state.value?.status==='watching'?'mint':
  state.value?.status==='human'||state.value?.status==='lost'?'amber':'muted')
const label=computed(()=>product.value?product.value.name+' · '+product.value.variant:'规格已变更')
function ruleLabel(id:string){
  const saved=ruleFor(id)
  return !saved?' · 未设规则':saved.stale?' · 规则待更新':''
}
onMounted(reload)
watch(()=>state.value?.rev,async()=>{
  const el=log.value
  if(el&&el.scrollHeight-el.clientHeight-el.scrollTop>36)return
  await nextTick()
  if(log.value)log.value.scrollTop=log.value.scrollHeight
})
</script>

<template>
  <section class="card live" data-testid="live-inbox" aria-label="实时客服">
    <div class="section-title wrap">
      <div class="row wrap">
        <h2 class="row"><MessagesSquare/>实时客服</h2>
        <span role="status" class="chip" :class="tone" data-testid="live-status">
          {{state?liveLabels[state.status]:readError?'状态未知':'读取中'}}
        </span>
      </div>
      <div class="row wrap actions">
        <button v-if="can.takeover||sending==='takeover'" class="btn danger" data-testid="live-takeover"
          :disabled="!can.takeover" @click="act('takeover')"><Headset/>{{sending==='takeover'?'接管中…':'人工接管'}}</button>
        <button v-if="target" class="btn" data-testid="live-stop" :disabled="!can.stop" @click="act('stop')">
          <Square/>{{sending==='stop'?'停止中…':'停止监听'}}
        </button>
        <button class="icon" aria-label="刷新实时客服" title="刷新实时客服" data-testid="live-refresh"
          :disabled="!!sending||!!pending" @click="reload"><RefreshCw/></button>
      </div>
    </div>
    <div class="stack compact padded">
      <p v-if="readError||ruleError" role="alert" class="warning">{{readError||ruleError}}</p>
      <p v-if="feedback" role="alert" class="warning" data-testid="live-feedback">{{feedback}}</p>
      <p v-if="state?.hint" role="status" :class="{warning:state.status==='lost'}" data-testid="live-hint">{{state.hint}}</p>
      <template v-if="state&&setup">
        <div v-if="items.length" class="row wrap selection">
          <label class="choice">本地商品规格
            <select v-model="selected" data-testid="live-product" :disabled="!!sending||!!pending">
              <option v-for="p in items" :key="p.id" :value="p.id">{{p.name}} · {{p.variant}}{{ruleLabel(p.id)}}</option>
            </select>
          </label>
          <label class="count">购买数量
            <input v-model="qty" data-testid="live-qty" inputmode="numeric" autocomplete="off" :aria-invalid="!validQty"
              :disabled="!!sending||!!pending">
          </label>
          <button class="btn primary" :disabled="!can.watch" data-testid="live-watch" @click="act('watch')">
            <Radio/>{{sending==='watch'?'正在核对…':state.status==='lost'?'重新监听并拟稿':'监听并拟稿'}}
          </button>
        </div>
        <div v-if="items.length" class="row wrap spread rule">
          <small v-if="!validQty" role="alert">购买数量请填写 1 至 100 的整数。</small>
          <small v-else-if="!rule||rule.stale">请先在「自动值守」保存此规格的规则，无需开启外部接入。</small>
          <small v-else-if="rule.enabled">此规格已启用外部回复，官网消息仅可拟稿。</small>
          <small v-else>{{rule.policy.model?'本机模型 · '+rule.policy.model:'本地值守规则'}} · 不回放历史消息</small>
          <button class="text" data-testid="live-settings" :disabled="!!sending||!!pending" @click="$emit('settings',selected)">
            {{!rule||rule.stale?'去设置值守规则':'查看值守规则'}}
          </button>
        </div>
        <div v-else class="hint">先在下方添加一个商品规格，再到「自动值守」保存对应的规则。</div>
        <small>请在专用窗口选中你有权处理且已有消息的会话。历史消息仅用于确定监听起点。新消息在本机拟稿，发送需另行确认。</small>
      </template>
      <template v-else-if="state">
        <div class="row wrap spread">
          <div class="row wrap context">
            <b>会话短码 {{state.thread}}</b><span>{{label}} × {{state.qty}}</span>
          </div>
          <small>其他可见未读会话 {{state.unread}} · 更新于 {{updated}}</small>
        </div>
        <div class="conversation">
          <div ref="log" role="log" aria-label="最近消息" tabindex="0" class="bubbles" data-testid="live-messages">
            <p v-if="!state.messages.length">等待新消息。监听开始前的聊天不会带入。</p>
            <div v-for="(m,i) in state.messages" :key="i" class="bubble" :class="{mine:m.role==='seller'}">
              <small>{{roles[m.role]}}</small>
              <div>{{m.text}}</div>
            </div>
          </div>
          <div class="stack compact proposal">
            <b>{{state.status==='auto'?'正在自动回复':state.status==='human'?'人工处理':'待发建议'}}</b>
            <p v-if="state.status==='auto'">只自动回复本会话的新消息。切换工作台页面不会停发，离开前请接管或停止。</p>
            <p v-else-if="state.status==='human'">请在官网回复。需要再次拟稿时，先停止监听再重新选择会话。</p>
            <p v-else-if="state.draft" class="hint" data-testid="live-draft">{{state.draft}}</p>
            <p v-else>收到可回复的新咨询后，这里会显示建议。</p>
            <small v-if="state.busy">官网正在输入或处理消息，请稍候并核对发送结果。</small>
            <div v-if="state.status!=='auto'" class="row wrap actions">
              <button v-if="state.status==='watching'&&state.draft" class="btn primary" data-testid="live-send"
                :disabled="!can.send" @click="act('send')"><Send/>{{sending==='send'?'正在核实…':'发送建议'}}</button>
              <button class="btn" data-testid="live-auto" :disabled="!can.auto" @click="act('auto')">
                <Radio/>{{sending==='auto'?'正在核对…':'开启本会话自动回复'}}
              </button>
            </div>
          </div>
        </div>
        <p class="warning scope">接管只会停止本会话的网页回复。外部程序的自动交付需另行停用。</p>
        <small>单次监听最多 30 分钟、发送 20 次。更换商品、数量或买家前，请先停止监听。</small>
      </template>
    </div>
  </section>
</template>

<style scoped>
.live{scroll-margin-top:95px}
.live h2,.actions,.context,.rule{gap:8px}
.live h2 svg{color:var(--brand)}
.selection{align-items:flex-end}
.choice{flex:1 1 200px}
.count{width:94px}
.context{flex:1 1 230px;overflow-wrap:anywhere}
.conversation{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(0,1fr);border:1px solid var(--line);border-radius:12px;overflow:hidden}
.bubbles{max-height:335px;min-height:185px}
.bubbles p{margin-top:40px;text-align:center}
.bubble:last-child{margin-bottom:0}
.proposal{padding:18px}
.proposal .hint{white-space:pre-wrap}
.proposal .actions{margin-top:auto}
.scope{font-size:13px;padding:9px 13px}
@media(max-width:880px){
  .conversation{grid-template-columns:minmax(0,1fr)}
  .bubbles{min-height:120px;max-height:250px}
  .bubbles p{margin-top:18px}
  .proposal{padding:14px}
  .actions .btn{padding-inline:9px}
}
@media(max-width:560px){
  .choice{flex-basis:100%}
  .count{flex:1}
  .live .section-title{gap:9px}
  .live .text{min-height:36px}
}
</style>
<style>
.live-confirm .el-message-box__message p{white-space:pre-wrap;max-height:52dvh;overflow-y:auto}
</style>
