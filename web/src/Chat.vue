<script setup lang="ts">
import {computed,nextTick,ref,watch} from 'vue'
import {Bot,Send,FlaskConical,MessagesSquare,ShoppingBag,UserRound,Search,Headset,RotateCcw} from 'lucide-vue-next'
import {state,dialogs,orders,skus,shopName,skuName,go,useTask,id,write,openOrder,targetSKU,targetDialog,timestamp} from './store'
import {money,date,strategies,deliveries,latestQuote,summary,matches,type Order} from './model'
import OrderPanel from './OrderPanel.vue'
const props=defineProps<{simulation:boolean}>()
const {busy,run}=useTask()
const buyer=ref('小林'),quantity=ref(1),skuId=ref(targetSKU.value||'sku-month'),chosen=ref(targetDialog.value),query=ref(''),handoffOnly=ref(false)
targetSKU.value=targetDialog.value=''
const drafts=ref<Record<string,string>>({}),created=ref<Record<string,string>>({}),requirements=ref<Record<string,string>>({})
const lastResult=ref<Record<string,{reason?:string;pending?:boolean;version?:number}>>({})
const usable=computed(()=>skus.value.filter(s=>state.value.shops.some(h=>h.id===s.shop_id&&h.enabled)))
watch(usable,list=>{if(!list.some(s=>s.id===skuId.value))skuId.value=list.find(s=>s.id==='sku-month')?.id||list[0]?.id||''},{immediate:true})
const visible=computed(()=>dialogs.value.filter(c=>(!handoffOnly.value||c.human)&&matches(query.value,c.buyer,skuName(c.sku_id),shopName(c.shop_id))))
const dialog=computed(()=>props.simulation?dialogs.value.find(c=>c.sku_id===skuId.value&&c.buyer===buyer.value.trim()):visible.value.find(c=>c.id===chosen.value)||visible.value[0])
const sku=computed(()=>props.simulation?usable.value.find(s=>s.id===skuId.value):skus.value.find(s=>s.id===dialog.value?.sku_id))
const pool=computed(()=>state.value.pools.find(p=>p.id===sku.value?.pool_id))
const key=computed(()=>props.simulation?JSON.stringify([skuId.value,buyer.value.trim()]):'chat-'+dialog.value?.id)
const list=computed(()=>dialog.value?state.value.messages.filter(m=>m.conversation_id===dialog.value?.id).reverse():[])
const notice=computed(()=>{
  const result=lastResult.value[key.value]
  if(!result||result.version!==dialog.value?.version||list.value.at(-1)?.role!=='buyer')return ''
  if(dialog.value?.human)return result.reason?'已转人工 · '+result.reason:''
  if(result.pending)return (result.reason||'模型暂时不可用')+'，系统将自动重试。'
  return ''
})
const related=computed(()=>orders.value.filter(o=>o.buyer===dialog.value?.buyer&&o.sku_id===dialog.value?.sku_id))
const order=computed(()=>orders.value.find(o=>o.id===created.value[key.value]))
const quote=computed(()=>latestQuote(state.value.quotes,dialog.value,sku.value,quantity.value,timestamp.value))
const total=computed(()=>useQuote.value&&quote.value?quote.value.price:(sku.value?.price||0)*quantity.value)
const {busy:changing,run:hand}=useTask()
const useQuote=ref(true),scroll=ref<HTMLElement>(),input=ref<HTMLTextAreaElement>()
const valid=computed(()=>!!sku.value&&!!buyer.value.trim()&&Number.isInteger(quantity.value)&&quantity.value>=1&&quantity.value<=100)
watch(()=>quote.value?.id,()=>useQuote.value=true)
watch(()=>[dialog.value?.id,list.value.at(-1)?.id,busy.value],async()=>{await nextTick();if(scroll.value)scroll.value.scrollTop=scroll.value.scrollHeight},{immediate:true})
function switchMode(){
  if(dialog.value){chosen.value=dialog.value.id;buyer.value=dialog.value.buyer;skuId.value=dialog.value.sku_id;query.value='';handoffOnly.value=false}
  go(props.simulation?'chat':'sim')
}
function takeover(){
  const c=dialog.value
  if(c)hand(()=>write('/conversations/'+c.id+'/handoff',{human:!c.human},c.human?'已恢复自动回复，请单独核对暂停的订单':'已接管会话'))
}
const requestKeys=new Map<string,string>()
async function once<T>(path:string,data:object,field:string){
  const fingerprint=path+JSON.stringify(data)
  const uuid=requestKeys.get(fingerprint)||id()
  requestKeys.set(fingerprint,uuid)
  const result=await write<T>(path,{...data,[field]:uuid})
  requestKeys.delete(fingerprint)
  return result
}
async function send(){
  const saved=key.value,text=drafts.value[saved]?.trim()
  if(!text||!sku.value||busy.value)return
  const args={text,buyer:buyer.value.trim(),sku_id:sku.value.id,shop_id:sku.value.shop_id,qty:quantity.value}
  await run(async()=>{
    if(props.simulation){
      const result=await once<{conversation_id:string;pending?:boolean;reason?:string}>('/sim/messages',args,'message_id')
      lastResult.value[saved]={...result,version:dialogs.value.find(c=>c.id===result.conversation_id)?.version}
    }
    else if(dialog.value?.human)await write('/conversations/'+dialog.value.id+'/reply',{text})
    else return
    if(drafts.value[saved]?.trim()===text)drafts.value[saved]=''
  })
  await nextTick()
  input.value?.focus()
}
function buy(){
  if(!valid.value||busy.value)return
  const saved=key.value
  const data={buyer:buyer.value.trim(),qty:quantity.value,sku_id:skuId.value,quote_id:useQuote.value?quote.value?.id:undefined,requirements:requirements.value[saved]||''}
  run(async()=>{
    const result=await once<Order>('/sim/orders',data,'request_id')
    created.value[saved]=result.id
  })
}
</script>
<template>
<div class="stack">
  <div class="heading">
    <div><h1>{{simulation?'模拟交易':'会话中心'}}</h1><p>{{simulation?'以买家身份咨询、议价和下单。付款与发货均为模拟操作。':'查看买家消息，随时接管会话或恢复自动回复。'}}</p></div>
    <button v-if="!simulation||dialog" class="btn" @click="switchMode"><MessagesSquare v-if="simulation"/><FlaskConical v-else/>{{simulation?'查看卖家会话':'切到买家视角'}}</button>
  </div>
  <div v-if="simulation&&!usable.length" class="card empty"><ShoppingBag/>暂无可演练的商品<button class="text" @click="go('products')">管理商品</button></div>
  <div v-else class="conversations" :class="{simulation}">
    <div v-if="!simulation" class="card contacts">
      <label class="finder"><Search/><input type="search" aria-label="搜索会话" v-model="query" placeholder="买家或商品"></label>
      <label class="check"><input type="checkbox" v-model="handoffOnly">只看人工接管</label>
      <div class="people">
        <button v-for="c in visible" :key="c.id" class="list-item" :class="{chosen:dialog?.id===c.id}" @click="chosen=c.id">
          <span class="avatar">{{c.buyer.slice(0,1)}}</span><div class="fill"><b class="clamp">{{c.buyer}}</b><small class="clamp">{{skuName(c.sku_id)}}</small></div>
          <Headset v-if="c.human" aria-label="人工接管"/>
        </button>
        <div v-if="!visible.length" class="empty">暂无匹配会话</div>
      </div>
    </div>
    <div v-else class="card choices">
      <label class="fill">店铺与商品规格
        <select data-testid="sim-sku" v-model="skuId"><option v-for="s in usable" :key="s.id" :value="s.id">{{shopName(s.shop_id)}} / {{skuName(s.id)}}</option></select>
      </label>
      <label>买家昵称<input data-testid="sim-buyer" v-model="buyer" maxlength="64" placeholder="换个名字开始新会话"></label>
      <label>数量<input data-testid="sim-qty" v-model.number="quantity" type="number" min="1" max="100"></label>
    </div>
    <div class="card empty" v-if="!sku"><MessagesSquare/>暂无买家消息<button class="text" @click="go('sim')">发起模拟咨询</button></div>
    <template v-else>
      <section class="card messenger">
        <div class="section-title">
          <div class="fill"><h2 class="clamp">{{simulation?shopName(sku.shop_id):dialog?.buyer}}</h2><small class="clamp">{{skuName(sku.id)}}</small></div>
          <span class="chip" :class="dialog?.human?'amber':'mint'">{{dialog?.human?'人工接管':'自动回复'}}</span>
          <button v-if="dialog" class="text" :disabled="changing||state.frozen" @click="takeover">{{dialog.human?'恢复自动':'接管'}}</button>
        </div>
        <div class="bubbles" ref="scroll" role="log" aria-label="对话记录">
          <div v-if="!list.length" class="empty"><Bot/>从一条消息开始<small>试试询问商品、运费或能否优惠</small></div>
          <div v-for="m in list" :key="m.id" class="bubble" :class="{mine:simulation===(m.role==='buyer')}">
            <small><UserRound v-if="m.role==='buyer'"/><Headset v-else-if="m.role==='human'"/><Bot v-else/>{{m.role==='buyer'?dialog?.buyer:m.role==='human'?'人工客服':'智能客服'}} · {{date(m.created_at)}}</small>
            <div>{{m.content}}</div>
            <small v-if="m.experts||m.source">{{[m.experts,m.source].filter(Boolean).join(' · ')}}</small>
          </div>
          <small v-if="busy">处理中…</small>
          <div v-else-if="notice" class="warning">{{notice}}</div>
        </div>
        <div v-if="simulation||dialog?.human" class="composer">
          <div class="row wrap" v-if="simulation">
            <button class="prompt" v-for="p in ['怎么发货？','能便宜点吗？','可以包邮吗？']" :key="p" @click="drafts[key]=p;input?.focus()">{{p}}</button>
          </div>
          <textarea ref="input" v-model="drafts[key]" data-testid="sim-input" :placeholder="simulation?'输入买家消息…':'以人工客服身份回复…'" aria-label="消息内容" maxlength="1500" @keydown.enter.exact="e=>{if(!e.isComposing){e.preventDefault();if(!simulation||valid)send()}}"/>
          <div class="row spread"><small>Enter 发送 · Shift + Enter 换行</small>
            <button class="btn primary" data-testid="sim-send" :disabled="!drafts[key]?.trim()||busy||state.frozen||simulation&&!valid" @click="send"><Send/>发送</button></div>
        </div>
        <div v-else class="composer row spread"><small>自动回复中，接管后可手动回复</small><button class="btn" :disabled="changing||state.frozen" @click="takeover"><Headset/>人工接管</button></div>
      </section>
      <section class="card checkout stack compact">
        <div class="row spread"><h2>{{simulation?'模拟订单':'关联订单'}}</h2>
          <button class="text" v-if="simulation&&order" @click="delete created[key]"><RotateCcw/>再下一单</button></div>
        <OrderPanel v-if="simulation&&order" :order="order" :key="order.id" inline/>
        <template v-else-if="simulation">
          <span class="tile mint"><ShoppingBag/></span><b>{{skuName(sku.id)}}</b>
          <dl class="pairs">
            <dt>单价</dt><dd>{{money(sku.price)}}</dd>
            <dt>议价方式</dt><dd>{{strategies[sku.strategy]}}</dd>
            <dt>发货方式</dt><dd>{{deliveries[sku.delivery]}}</dd>
            <template v-if="pool"><dt>可用库存</dt><dd>{{pool.available}}</dd></template>
          </dl>
          <label v-if="sku.delivery==='service'">服务需求<textarea v-model="requirements[key]" maxlength="2000" placeholder="记录定制要求"/></label>
          <div class="hint" v-if="quote">
            <label class="check"><input type="checkbox" v-model="useQuote">使用报价 {{money(quote.price)}}</label>
            <small>有效至 {{date(quote.expires_at)}} · {{sku.approval==='manual'?'需人工改价':'自动改价'}}</small>
          </div>
          <div class="row spread"><span>合计</span><strong>{{valid?money(total):'—'}}</strong></div>
          <button class="btn primary" data-testid="sim-buy" :disabled="!valid||busy||state.frozen" @click="buy">模拟下单</button>
        </template>
        <template v-else>
          <button class="list-item" v-for="o in related" :key="o.id" @click="openOrder(o)"><div class="fill"><b>{{money(o.amount)}}</b><small>{{date(o.created_at)}}</small></div><span class="chip muted">{{summary(o)}}</span></button>
          <div class="empty" v-if="!related.length"><ShoppingBag/>买家尚未下单</div>
        </template>
      </section>
    </template>
  </div>
</div>
</template>
