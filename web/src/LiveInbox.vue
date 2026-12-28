<script setup lang="ts">
import {computed,nextTick,onMounted,ref,watch} from 'vue'
import {ExternalLink,Headset,History,MessagesSquare,Radio,RefreshCw,Send,Square,Timer} from 'lucide-vue-next'
import type {Account,Product} from './assist'
import {liveLabels,useLiveInbox,type LiveSlot} from './live'

const props=defineProps<{account:Account;products:Product[];session:string}>()
defineEmits<{settings:[id:string]}>()
const {state,slot,slots,multi,opened,switchSlot,items,ruleFor,selected,product,rule,qty,validQty,delay,
  validDelay,countdown,remaining,setup,can,pending,sending,target,ruleError,readError,feedback,updated,reload,act}=useLiveInbox(props)
const log=ref<HTMLElement>()
const roles={buyer:'买家',seller:'我方',other:'其他'}
const tone=computed(()=>state.value?.status==='auto'?'red':state.value?.status==='watching'?'mint':
  state.value?.status==='human'||state.value?.status==='lost'?'amber':'muted')
const label=computed(()=>product.value?product.value.name+' · '+product.value.variant:'规格已变更')
const duration=computed(()=>Math.floor(remaining.value/60)+' 分 '+String(remaining.value%60).padStart(2,'0')+' 秒')
const recordTime=(at:number)=>new Date(at*1000).toLocaleTimeString('zh-CN',{hour12:false})
function slotStatus(row:LiveSlot){
  if(readError.value)return '待核实'
  if(row.status==='idle')return row.opened?'已打开':'未打开'
  if(row.status==='human')return '需人工'
  if(row.busy)return '处理中'
  return {watching:'仅拟稿',auto:'自动回复',lost:'已失效'}[row.status]
}
function ruleLabel(id:string){
  const saved=ruleFor(id)
  return !saved?' · 未设规则':saved.stale?' · 规则待更新':''
}
onMounted(reload)
watch([slot,()=>state.value?.rev],async()=>{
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
        <button v-if="multi" class="btn danger" data-testid="live-takeover-all" :disabled="!can.takeover_all"
          title="接管本档案全部官网会话" @click="act('takeover_all')">
          <Headset/>{{sending==='takeover_all'?'正在接管…':'全部接管'}}
        </button>
        <button class="icon" aria-label="刷新实时客服" title="刷新实时客服" data-testid="live-refresh"
          :disabled="!!sending||!!pending" @click="reload"><RefreshCw/></button>
      </div>
    </div>
    <div class="stack compact padded">
      <template v-if="multi">
        <div class="sessions" role="group" aria-label="切换工作台会话">
          <button v-for="row in slots" :key="row.slot" :data-testid="'live-slot-'+row.slot" class="session"
            :aria-pressed="slot===row.slot" :disabled="!!sending" @click="switchSlot(row.slot)">
            <span class="session-label">
              <b>会话 {{row.slot}}</b>
              <span class="marker" :class="row.status">{{slotStatus(row)}}</span>
            </span>
            <small v-if="!readError" class="counts"><span>新增 {{row.received}}</span><span>已发 {{row.sent}}</span></small>
          </button>
        </div>
        <small>切换工作台会话不会停止其他会话的回复。请在各自的官网标签中选择不同的买家。</small>
      </template>
      <p v-if="readError||ruleError" role="alert" class="warning">{{readError||ruleError}}</p>
      <p v-if="feedback" role="alert" class="warning" data-testid="live-feedback">{{feedback}}</p>
      <div v-if="multi||target" class="row wrap actions">
        <button v-if="multi" class="btn" :class="{primary:!opened}" data-testid="live-open" :disabled="!can.open" @click="act('open')">
          <ExternalLink/>{{sending==='open'?'正在打开…':opened?'查看官网标签 '+slot:'打开官网标签 '+slot}}
        </button>
        <button v-if="can.takeover||sending==='takeover'" class="btn danger" data-testid="live-takeover"
          :disabled="!can.takeover" @click="act('takeover')"><Headset/>{{sending==='takeover'?'接管中…':'人工接管'}}</button>
        <button v-if="target" class="btn" data-testid="live-stop" :disabled="!can.stop" @click="act('stop')">
          <Square/>{{sending==='stop'?'停止中…':'停止监听'}}
        </button>
      </div>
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
          <label v-if="multi" class="delay">自动回复延迟（秒）
            <input v-model="delay" data-testid="live-delay" inputmode="numeric" autocomplete="off" :aria-invalid="!validDelay"
              :disabled="!!sending||!!pending" placeholder="0 至 30">
          </label>
          <button class="btn primary" :disabled="!can.watch" data-testid="live-watch" @click="act('watch')">
            <Radio/>{{sending==='watch'?'正在核对…':state.status==='lost'?'重新监听并拟稿':'监听并拟稿'}}
          </button>
        </div>
        <div v-if="items.length" class="row wrap spread rule">
          <small v-if="!validQty" role="alert">购买数量请填写 1 至 100 的整数。</small>
          <small v-else-if="!validDelay" role="alert">自动回复延迟请填写 0 至 30 的整数。</small>
          <small v-else-if="!rule||rule.stale">请先在「自动值守」保存此规格的规则，无需开启外部接入。</small>
          <small v-else-if="rule.enabled">此规格已启用外部回复，官网消息仅可拟稿。</small>
          <small v-else>{{rule.policy.model?'本机模型 · '+rule.policy.model:'本地值守规则'}} · 不回放历史消息</small>
          <button class="text" data-testid="live-settings" :disabled="!!sending||!!pending" @click="$emit('settings',selected)">
            {{!rule||rule.stale?'去设置值守规则':'查看值守规则'}}
          </button>
        </div>
        <div v-else class="hint">先在下方添加一个商品规格，再到「自动值守」保存对应的规则。</div>
        <small v-if="multi&&items.length">延迟可设 0 至 30 秒，从生成建议时起算。新消息会取消原建议，重新拟稿并计时。接管即停发。</small>
        <small>请选中你有权处理且已有消息的会话。历史消息仅用于确定监听起点。新消息在本机拟稿，发送需另行确认。</small>
      </template>
      <template v-else-if="state">
        <div class="row wrap spread">
          <div class="row wrap context">
            <b>会话短码 {{state.thread}}</b><span>{{label}} × {{state.qty}}</span>
          </div>
          <small>其他可见未读会话 {{state.unread}} · 更新于 {{updated}}</small>
        </div>
        <div v-if="multi" class="stats" data-testid="live-stats">
          <span>本轮新增 <b>{{state.received}}</b></span>
          <span>我方已发 <b>{{state.sent}}</b></span>
          <span>自动回复延迟 <b>{{state.delay_seconds}} 秒</b></span>
          <span>剩余 <b>{{duration}}</b></span>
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
            <template v-if="state.status==='auto'">
              <div v-if="state.wait_seconds" role="timer" class="pending" data-testid="live-countdown">
                <Timer/><b>{{countdown?'约 '+countdown+' 秒后自动发送':'正在核对发送状态'}}</b>
              </div>
              <p v-if="state.draft" class="hint" data-testid="live-draft">{{state.draft}}</p>
              <p>只自动回复本会话的新消息。{{state.delay_seconds?'收到新消息会重新拟稿和计时。':''}}离开前请接管或停止。</p>
            </template>
            <p v-else-if="state.status==='human'">请在官网回复。{{multi?'恢复拟稿后只处理后续新消息，不会开启自动发送。':'需要再次拟稿时，请先停止监听。'}}</p>
            <p v-else-if="state.draft" class="hint" data-testid="live-draft">{{state.draft}}</p>
            <p v-else>收到可回复的新咨询后，这里会显示建议。</p>
            <small v-if="state.busy">官网正在输入或处理消息，请稍候并核对发送结果。</small>
            <div v-if="state.status!=='auto'" class="row wrap actions">
              <button v-if="multi&&state.status==='human'" class="btn primary" data-testid="live-resume"
                :disabled="!can.resume" @click="act('resume')">{{sending==='resume'?'核对中…':'恢复仅拟稿'}}</button>
              <button v-if="state.status==='watching'&&state.draft" class="btn primary" data-testid="live-send"
                :disabled="!can.send" @click="act('send')"><Send/>{{sending==='send'?'正在核实…':'发送建议'}}</button>
              <button class="btn" data-testid="live-auto" :disabled="!can.auto" @click="act('auto')">
                <Radio/>{{sending==='auto'?'正在核对…':'开启本会话自动回复'}}
              </button>
            </div>
          </div>
        </div>
        <p class="warning scope">「人工接管」仅影响当前会话。{{multi?'「全部接管」停止本档案所有官网会话的自动回复。':''}}外部程序的自动交付需另行停用。</p>
        <small>单次监听最多 30 分钟、发送 20 次。更换商品、数量或买家前，请先停止监听。</small>
      </template>
      <details v-if="state?.records" :key="slot" class="records" data-testid="live-records">
        <summary data-testid="live-records-toggle"><span class="row"><History/>最近处理记录（{{state.records.length}}）</span></summary>
        <p v-if="!state.records.length">本会话暂无处理记录。</p>
        <ol v-else>
          <li v-for="(entry,i) in state.records" :key="i">
            <time>{{recordTime(entry.at)}}</time><b>{{entry.event}}</b><p>{{entry.detail}}</p>
          </li>
        </ol>
      </details>
    </div>
  </section>
</template>

<style scoped>
.live{scroll-margin-top:95px}
.live h2,.actions,.context,.rule{gap:8px}
.live h2 svg{color:var(--brand)}
.sessions{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
.session{border:1px solid var(--line);border-radius:10px;padding:11px 15px;text-align:left}
.session:hover{border-color:#8bbdb3}
.session[aria-pressed=true]{border-color:var(--brand);box-shadow:inset 0 0 0 1px var(--brand);background:#f0faf6}
.session-label,.counts,.stats,.pending{display:flex;align-items:center;flex-wrap:wrap;gap:4px 14px}
.session-label{justify-content:space-between}
.marker{font-size:12px;color:var(--sub)}
.marker.auto{font-weight:600;color:#a33332}
.marker.human,.marker.lost{font-weight:600;color:#945406}
.marker.watching{color:var(--brand)}
.counts{margin-top:4px;font-variant-numeric:tabular-nums}
.stats{color:var(--sub);font-size:13px;font-variant-numeric:tabular-nums}
.stats b{color:var(--ink)}
.pending{color:#9e3d24;gap:7px;font-variant-numeric:tabular-nums}
.records{border-top:1px solid var(--line);padding-top:10px}
.records summary{cursor:pointer;color:var(--brand);padding:6px 0}
.records summary span{display:inline-flex;vertical-align:middle;gap:6px}
.records ol{margin:5px 0 0;padding:0;max-height:240px;overflow:auto}
.records li{display:grid;grid-template-columns:auto minmax(5em,auto) 1fr;gap:6px 14px;padding:8px 0;border-top:1px solid var(--line);font-size:13px}
.records time{color:var(--sub);font-variant-numeric:tabular-nums}
.selection{align-items:flex-end}
.choice{flex:1 1 200px}
.count{width:94px}
.delay{width:136px}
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
  .session{padding:10px}
  .conversation{grid-template-columns:minmax(0,1fr)}
  .bubbles{min-height:120px;max-height:250px}
  .bubbles p{margin-top:18px}
  .proposal{padding:14px}
  .actions .btn{padding-inline:9px}
}
@media(max-width:680px){
  .sessions{gap:6px}
  .session{padding:9px 7px}
  .session-label{align-items:flex-start;flex-direction:column;gap:1px}
  .counts{gap:0 6px}
  .records li{grid-template-columns:auto minmax(0,1fr)}
  .records li p{grid-column:1/-1}
}
@media(max-width:560px){
  .choice,.selection .btn{flex-basis:100%}
  .count{flex:1}
  .delay{flex:1.35}
  .stats{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}
  .live .section-title{gap:9px}
  .live .text{min-height:36px}
}
</style>
<style>
.live-confirm .el-message-box__message p{white-space:pre-wrap;max-height:52dvh;overflow-y:auto}
</style>
