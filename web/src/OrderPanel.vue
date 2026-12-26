<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {ArrowUpRight,TriangleAlert,CheckCircle2,Pause,ReceiptText,RefreshCw} from 'lucide-vue-next'
import {id, state, openOrder, request, write, ask, trace, error, shopName,skuName,useTask} from './store'
import {date,money,deliveries,payments,summary,unitNames,type Order,type Unit} from './model'
const props=defineProps<{order:Order;inline?:boolean}>()
const {busy,run}=useTask()
const info=ref<{order:Order;units:Unit[]}>()
const paymentKey=ref(''),description=ref(''),carrier=ref(''),tracking=ref(''),change=ref('')
const choices=computed(()=>state.value.skus.filter(s=>s.shop_id===props.order.shop_id&&s.id!==props.order.sku_id))
const terminal=computed(()=>['refunded','closed'].includes(props.order.payment))
const loadError=ref(false)
async function details(){
  const {id,version}=props.order
  info.value=undefined
  loadError.value=false
  try{
    const result=await request<{order:Order;units:Unit[]}>('/orders/'+id)
    if(id===props.order.id&&version===props.order.version)info.value=result
  }catch(e){loadError.value=true;error(e)}
}
watch(()=>[props.order.id,props.order.version], details,{immediate:true})
async function emitEvent(type:string,replay=false){
  await run(async()=>{
    const o=props.order
    if(type==='close'&&!await ask('关闭后无法继续付款。','关闭模拟订单？','关闭订单'))return
    if(type==='refund'&&!await ask('系统将暂停该笔订单，需在订单详情中人工复核。','模拟买家申请退款？','提交申请'))return
    const args={order_id:o.id,type,event_id:replay&&paymentKey.value?paymentKey.value:id(),...type==='ship'?{carrier:carrier.value,tracking:tracking.value}:{}}
    await write('/sim/events',args,replay?'付款通知已重放，请核对出库记录':'订单状态已更新')
    if(type==='pay')paymentKey.value=args.event_id
  })
}
async function review(action:string,label:string){
  await run(async()=>{
    const o=props.order
    const desc=action==='confirm_delivered'?'请先确认买家已收到。此操作只补记结果，不会重发。':action==='change'?'改为 '+skuName(change.value)+'。按新规格原价计费，需重新核对。':skuName(o.sku_id)+' · '+o.buyer+' · '+money(o.amount)
    if(!['check','pause'].includes(action)&&!await ask(desc,label+'？',label))return
    await write('/orders/'+o.id+'/review',{version:o.version,action,reason:description.value,sku_id:action==='change'?change.value:''},'已提交处理结果')
    description.value=change.value=''
  })
}
async function approve(approve:boolean){
  await run(async()=>{
    const o=props.order
    if(!await ask(money(o.amount)+' → '+money(o.proposed),approve?'确认该笔订单改价？':'拒绝本次改价？',approve?'确认改价':'保留原价'))return
    await write('/orders/'+o.id+'/quote-approval',{version:o.version,approve},'审批结果已保存')
  })
}
</script>
<template>
  <div class="stack compact" data-testid="sim-order">
    <div class="row spread"><span class="chip" :class="terminal?'muted':['uncertain','held','approval'].includes(order.status)?'amber':'mint'">{{summary(order)}}</span>
      <button class="text" v-if="inline" @click="openOrder(order)">订单详情<ArrowUpRight/></button>
      <button class="text" v-else @click="trace(order.id)"><ReceiptText/>查看日志</button>
    </div>
    <dl class="pairs">
      <dt>订单号</dt><dd class="mono">{{order.id}}</dd>
      <dt>创建时间</dt><dd>{{date(order.created_at,true)}}</dd>
      <dt>买家</dt><dd>{{order.buyer}}</dd>
      <dt>店铺</dt><dd>{{shopName(order.shop_id)}}</dd>
      <dt>商品</dt><dd>{{skuName(order.sku_id)}} × {{order.qty}}</dd>
      <dt>交付</dt><dd>{{deliveries[order.delivery]}}</dd>
      <dt>订单金额</dt><dd><strong>{{money(order.amount)}}</strong> · {{payments[order.payment]}}</dd>
      <template v-if="order.proposed"><dt>申请改价</dt><dd>{{money(order.proposed)}}</dd></template>
      <template v-if="info?.order.requirements"><dt>需求</dt><dd>{{info.order.requirements}}</dd></template>
      <template v-if="order.tracking"><dt>模拟物流</dt><dd>{{order.carrier}} · {{order.tracking}}</dd></template>
    </dl>
    <div v-if="order.reason" :class="['uncertain','held','approval'].includes(order.status)?'warning':'hint'">{{order.reason}}</div>
    <div class="warning" v-if="loadError">详情加载失败<button class="text" @click="details">重试</button></div>
    <div v-if="info?.units.length" class="units" data-testid="sim-units">
      <b>模拟交付 · {{info.units.length}} 份</b>
      <div v-for="u in info.units" :key="u.id">
        <span>{{u.status==='used'?'已核销':unitNames[u.status]||u.status}}</span>
        <code v-if="u.status==='used'||['fulfilled','completed','shipped'].includes(order.status)">{{u.content}}</code>
        <small v-else>已锁定，核实结果前不再分配</small>
      </div>
    </div>
    <div class="warning" v-if="state.frozen">恢复核对中，确认后再处理订单。</div>
    <fieldset :disabled="busy||state.frozen" v-else-if="!terminal" class="stack compact">
      <div v-if="order.payment==='refunding'" class="row wrap">
        <button class="btn danger" @click="review('refund','确认退款')">确认退款</button>
        <button class="btn" @click="review('reject_refund','拒绝退款')">拒绝退款</button>
      </div>
      <template v-else>
        <div v-if="order.status==='approval'" class="row wrap">
          <button class="btn primary" @click="approve(true)">同意改为 {{money(order.proposed)}}</button>
          <button class="btn" @click="approve(false)">保留原价</button>
        </div>
        <div class="row wrap" v-if="order.status==='uncertain'">
          <button class="btn" @click="review('check','核对结果')">核对结果</button>
          <button class="btn primary" @click="review('confirm_delivered','确认已送达')">确认已送达</button>
        </div>
        <div class="row wrap" v-if="order.status==='held'">
          <button class="btn" @click="review('check','核对订单')">重新核对</button>
          <button class="btn primary" v-if="order.hold!=='history'" @click="review('resume','恢复处理')">恢复处理</button>
        </div>
        <div v-if="order.payment==='unpaid'&&order.status==='pending'" class="row wrap">
          <button class="btn primary" data-testid="sim-pay" @click="emitEvent('pay')"><CheckCircle2/>模拟付款</button>
          <button class="btn" v-if="['text','api','card'].includes(order.delivery)" data-testid="sim-timeout" @click="emitEvent('timeout')"><TriangleAlert/>付款并模拟回执超时</button>
        </div>
        <div v-if="order.status==='service'" class="stack compact">
          <label>完成说明<textarea v-model="description" maxlength="1000" placeholder="记录服务交付情况"/></label>
          <button class="btn primary" @click="review('complete','完成服务')">完成服务</button>
        </div>
        <div v-if="order.delivery==='parcel'&&order.payment==='paid'&&['pending','service'].includes(order.status)" class="stack compact">
          <label>模拟快递公司<input v-model="carrier" placeholder="留空自动生成" maxlength="80"></label>
          <label>模拟运单号<input v-model="tracking" placeholder="留空自动生成" maxlength="80"></label>
          <button class="btn primary" @click="emitEvent('ship')">模拟寄件</button>
        </div>
        <div class="row wrap">
          <button class="btn" v-if="['shipped','fulfilled'].includes(order.status)" @click="emitEvent('complete')">模拟确认收货</button>
          <button class="btn" v-if="order.payment==='paid'" data-testid="sim-replay" @click="emitEvent('pay',true)"><RefreshCw/>重放付款通知</button>
          <button v-if="order.payment==='unpaid'" class="btn" @click="emitEvent('close')">关闭订单</button>
          <button v-if="!inline&&order.payment==='unpaid'" class="btn" @click="emitEvent('refund')">模拟退款先到</button>
          <button v-if="order.payment==='paid'" class="btn" @click="emitEvent('refund')">申请退款</button>
        </div>
        <div v-if="!inline&&order.hold!=='history'&&order.payment==='unpaid'&&choices.length" class="row">
          <select v-model="change" class="fill" aria-label="更换规格"><option value="">更换规格…</option><option v-for="s in choices" :key="s.id" :value="s.id">{{skuName(s.id)}}</option></select>
          <button class="btn" :disabled="!change" @click="review('change','更换规格')">更换规格</button>
        </div>
        <div v-if="['pending','approval','service'].includes(order.status)" class="row wrap">
          <input class="fill" v-if="!inline&&order.status!=='service'" v-model="description" aria-label="暂停原因" maxlength="1000" placeholder="暂停原因（选填）">
          <button class="btn" @click="review('pause','暂停订单')"><Pause/>暂停订单</button>
        </div>
      </template>
    </fieldset>
  </div>
</template>
