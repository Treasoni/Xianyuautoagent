<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,ref,watch} from 'vue'
import {ArrowRight,ClipboardCheck,FilePenLine,Link2,PackagePlus,RefreshCw,Search,Unlink2} from 'lucide-vue-next'
import type {Account,Product} from './assist'
import {date,money} from './model'
import {ask,go,request,useTask} from './store'
import {blankLookup,blankManual,compareInput,exampleFor,lookupInput,numbers,payments,refunds,
  type Lookup,type Result,type Status} from './reconcile'

const props=defineProps<{account:Account;products:Product[];paused:boolean}>()
const authorized=ref(false), selected=ref('')
const products=computed(()=>props.products.filter(p=>p.account_id===props.account.id))
watch(products,list=>{
  if(!list.some(p=>p.id===selected.value)) selected.value=list[0]?.id||''
},{immediate:true})
const product=computed(()=>products.value.find(p=>p.id===selected.value))
const reason=computed(()=>props.paused?'已暂停处理':props.account.blocked?'店铺已暂停':props.account.expired?'店铺核验记录已到期':'')
const manual=ref(blankManual()), lookup=ref(blankLookup()), demo=ref(false)
const status=ref<Status>(), loading=ref(false), failed=ref(false)
const result=ref<Result>(), message=ref(''), output=ref<HTMLElement>()
const {busy,run}=useTask()
const {busy:connecting,run:connectionTask}=useTask()
const statusLabel=computed(()=>!status.value?'读取中':status.value.connected?'已核验':
  !status.value.configured?'未配置':status.value.ready?'待核验':'条件未满足')
const locked=computed(()=>!!reason.value||!product.value)
const baseline=computed(()=>{
  const count=manual.value.qty, p=product.value
  if(!authorized.value&&p&&/^\d+$/.test(count)&&+count>=1&&+count<=100)
    return p.price*+count+p.shipping
})
const fields=Object.keys(numbers) as (keyof Lookup)[]
const time=(seconds:number)=>seconds?date(new Date(seconds*1000).toISOString(),true):'—'
function accountInput(){return {account_id:props.account.id,account_version:props.account.version}}

// A request may finish after the user changes a field, switches back or closes the page.
let revision=0, connectionRevision=0
function invalidate(){
  revision++
  result.value=undefined
  message.value=''
}
function clear(){
  manual.value=blankManual()
  lookup.value=blankLookup()
  demo.value=false
  invalidate()
}
watch([manual,lookup],invalidate,{deep:true,flush:'sync'})
watch([selected,()=>product.value?.version],clear,{flush:'sync'})
async function reload(){
  clear()
  const current=++connectionRevision
  status.value=undefined
  loading.value=authorized.value
  failed.value=false
  if(!authorized.value)return
  try{
    const response=await request<Status>('/readonly/'+props.account.id)
    if(current===connectionRevision)status.value=response
  }catch{
    if(current===connectionRevision)failed.value=true
  }finally{
    if(current===connectionRevision)loading.value=false
  }
}
watch([authorized,()=>props.account.id,()=>props.account.version,()=>props.account.blocked,
  ()=>props.account.expired,()=>props.paused],reload,{flush:'sync'})
watch(status,(value,_,cleanup)=>{
  if(!value?.connected)return
  const timer=setTimeout(()=>{
    if(status.value!==value)return
    clear()
    status.value={...value,connected:false}
    message.value='连接已过期。需要查询时请重新核验。'
  },Math.max(0,value.expires*1000-Date.now()))
  cleanup(()=>clearTimeout(timer))
})
onBeforeUnmount(()=>{connectionRevision++;invalidate()})

function example(){
  if(!product.value||locked.value)return
  manual.value=exampleFor(product.value)
  demo.value=true
}
function inputID(key:keyof Lookup,event:Event){
  const input=event.target as HTMLInputElement
  // Never silently truncate a pasted identifier or turn embedded text into another order number.
  if(!/^\d*$/.test(input.value)||input.value.length>(key==='order_no'?32:20)){
    input.value=lookup.value[key]=''
    invalidate()
    message.value=numbers[key]+'只能填写半角数字，最多 '+(key==='order_no'?32:20)+' 位'
    return
  }
  lookup.value[key]=input.value
}
async function show(value:Result){
  result.value=value
  await nextTick()
  if(result.value)output.value?.focus({preventScroll:false})
}
function compare(){
  run(async()=>{
    if(authorized.value||locked.value||!product.value)return
    invalidate()
    const current=revision, params=compareInput(props.account,product.value,manual.value)
    try{
      const value=await request<Result>('/readonly/compare',params)
      if(current===revision)await show(value)
    }catch(e){if(current===revision)throw e}
  })
}
const signing='鱼伴会向闲管家发送应用标识、时间戳和签名，查询店铺授权。应用密钥仅在本机用于签名。'
function connect(disconnect=false){
  connectionTask(async()=>{
    if(!authorized.value||!status.value)return
    const current=connectionRevision
    if(!disconnect){
      if(reason.value||!status.value.ready)return
      if(!await ask(signing,'联网核验「'+props.account.name+'」？','联网核验')||current!==connectionRevision)return
    }
    clear()
    try{
      const next=await request<Status>(disconnect?'/readonly/disconnect':'/readonly/connect',accountInput())
      if(current!==connectionRevision)return
      status.value=next
      if(disconnect)message.value='本机已断开，此操作不会撤销服务商授权。'
    }catch(e){if(current===connectionRevision)throw e}
  })
}
function query(){
  run(async()=>{
    const p=product.value
    if(!authorized.value||!status.value?.connected||locked.value||connecting.value||!p)return
    invalidate()
    const before=revision
    const params=lookupInput(props.account,p,lookup.value)
    const title='查询「'+props.account.name+'」的一笔订单？'
    const note='本次按「'+p.name+' · '+p.variant+'」核对。'+signing+'还将发送订单号，读取这笔订单的付款和退款信息。'
    if(!await ask(note,title,'查询这一单')||before!==revision)return
    // Remove all four identifiers before waiting for the network, even when it fails.
    lookup.value=blankLookup()
    if(!status.value.connected||status.value.expires*1000<=Date.now())return
    const current=revision
    try{
      const value=await request<Result>('/readonly/lookup',params)
      if(current===revision)await show(value)
    }catch(e){
      if(current!==revision)return
      // A failed lookup may revoke the server's short-lived connection.
      const next=connectionRevision+1
      await reload()
      if(next===connectionRevision)throw e
    }
  })
}
</script>

<template>
  <div class="stack reconciliation">
    <div class="tabs" role="group" aria-label="核对方式">
      <button class="row" :class="{chosen:!authorized}" :aria-pressed="!authorized" data-testid="readonly-manual" @click="authorized=false">
        <FilePenLine/>手动核对<span class="chip mint">推荐</span>
      </button>
      <button class="row" :class="{chosen:authorized}" :aria-pressed="authorized" data-testid="readonly-authorized" @click="authorized=true">
        <Link2/>授权查询
      </button>
    </div>
    <p v-if="reason" role="status" class="warning">{{reason}}，暂时无法核对或联网查询。</p>
    <section v-if="authorized" class="card">
      <div class="section-title wrap">
        <h2 class="row wrap">闲管家自研应用
          <span class="chip" :class="status?.connected?'mint':'muted'" data-testid="readonly-status">
            {{failed?'读取失败':statusLabel}}
          </span>
        </h2>
        <button class="text" data-testid="readonly-refresh" :disabled="busy||loading||connecting" @click="reload">
          <RefreshCw/>刷新本机状态
        </button>
      </div>
      <div class="padded stack compact">
        <p v-if="failed" role="alert" class="warning">无法读取本机授权状态，请刷新重试或使用手动核对。</p>
        <template v-if="status">
          <div class="heading">
            <div class="fill">
              <p v-if="status.connected">本机连接有效至 {{time(status.expires)}}。只核对本次，不保存订单。断开本机连接不会撤销服务商授权。</p>
              <p v-else>仅供已有自研应用和店铺授权的卖家使用。没有授权也能手动核对。</p>
              <small v-if="status.checked_at">上次核验于 {{time(status.checked_at)}}</small>
            </div>
            <button v-if="status.connected" class="btn" data-testid="readonly-disconnect" :disabled="connecting" @click="connect(true)">
              <Unlink2/>断开连接
            </button>
            <button v-else class="btn" data-testid="readonly-connect" :disabled="busy||connecting||!status.ready||!!reason" @click="connect()">
              <Link2/>{{connecting?'正在核验…':'联网核验'}}
            </button>
          </div>
          <ul v-if="status.reasons.length" class="notes">
            <li v-for="line in status.reasons" :key="line">{{line}}</li>
          </ul>
          <div v-if="!status.connected" class="row spread wrap">
            <small>本机档案编号　<code>{{account.id}}</code></small>
            <button class="text" @click="go('access')">核对店铺接入条件<ArrowRight/></button>
          </div>
          <small>{{signing}}请勿在页面输入密钥、登录信息或买家资料。</small>
        </template>
      </div>
    </section>
    <p v-if="message" class="warning" role="status">{{message}}</p>
    <section class="empty card" v-if="!product">
      <PackagePlus/><h2>先为这家店添加商品规格</h2>
      <p>鱼伴会用本地规格的单价和运费核对订单金额。</p>
      <button class="btn primary" data-testid="readonly-add-product" @click="go('assist')">前往辅助客服<ArrowRight/></button>
    </section>
    <div v-else-if="!authorized||status?.connected" class="home-grid pane">
      <section class="card">
        <div class="section-title wrap">
          <h2>{{authorized?'核对一笔授权订单':'录入订单信息'}}</h2>
          <button v-if="!authorized" class="text" data-testid="readonly-example" :disabled="locked||busy" @click="example">填入示例</button>
        </div>
        <form class="padded stack compact" autocomplete="off" @submit.prevent="authorized?query():compare()">
          <label>本地商品规格
            <select v-model="selected" data-testid="readonly-product">
              <option v-for="p in products" :key="p.id" :value="p.id">{{p.name}} · {{p.variant}}</option>
            </select>
          </label>
          <template v-if="!authorized">
            <small>对照平台订单填写，金额以元为单位。没有收款或退款时填 0。无需订单号，只核对本次，不保存订单。</small>
            <p class="hint" v-if="demo">当前为手工演练，使用前请清空示例。</p>
            <fieldset class="two" :disabled="locked">
              <label>购买数量<input data-testid="readonly-qty" v-model="manual.qty" inputmode="numeric" placeholder="1 至 100" required></label>
              <label>订单应付（含运费）<input data-testid="readonly-expected" v-model="manual.expected" inputmode="decimal" required></label>
              <label>支付状态
                <select data-testid="readonly-payment" v-model="manual.payment">
                  <option v-for="(name,key) in payments" :key="key" :value="key">{{name}}</option>
                </select>
              </label>
              <label>已付金额<input data-testid="readonly-paid" v-model="manual.paid" inputmode="decimal" required></label>
              <label>售后退款
                <select data-testid="readonly-refund" v-model="manual.refund">
                  <option v-for="(name,key) in refunds" :key="key" :value="key">{{name}}</option>
                </select>
              </label>
              <label>已退金额<input data-testid="readonly-refunded" v-model="manual.refunded" inputmode="decimal" required></label>
            </fieldset>
          </template>
          <template v-else>
            <small>仅核对所选规格。请逐项对照编号，无独立 SKU ID 时请改用手动核对。</small>
            <fieldset class="two" :disabled="locked||busy||connecting">
              <label v-for="key in fields" :key="key">{{numbers[key]}}
                <input inputmode="numeric" required autocomplete="off" :data-testid="'readonly-'+key"
                  :value="lookup[key]" :placeholder="key==='order_no'?'10 至 32 位数字':'1 至 20 位正整数'" @input="inputID(key,$event)">
              </label>
            </fieldset>
            <small>确认后将向闲管家发送订单号并查询付款、退款等信息。三个商品与规格编号仅供本次本地比对。提交后清空所有编号。</small>
          </template>
          <div class="row wrap spread">
            <button class="text" type="button" data-testid="readonly-clear" @click="clear">一键清空</button>
            <button v-if="authorized" type="submit" class="btn primary" data-testid="readonly-lookup" :disabled="locked||busy||connecting">
              <Search/>{{busy?'等待查询…':'查询这一单'}}
            </button>
            <button v-else type="submit" class="btn primary" data-testid="readonly-compare" :disabled="locked||busy">
              <ClipboardCheck/>{{busy?'正在核对…':'开始核对'}}
            </button>
          </div>
        </form>
      </section>
      <section class="card">
        <div class="section-title wrap">
          <h2>核对结果</h2>
          <span class="chip muted">{{authorized?'闲管家查询':demo?'手工演练':'手动录入'}}</span>
        </div>
        <div v-if="result" ref="output" role="status" tabindex="-1" class="padded stack compact output" data-testid="readonly-result">
          <div :class="result.matched?'hint':'warning'">
            <b>{{result.matched?'本次核对未发现差异':'请人工复核'}}</b>
          </div>
          <ul v-if="result.issues.length" class="notes">
            <li v-for="line in result.issues" :key="line">{{line}}</li>
          </ul>
          <p>{{product.name}} · {{product.variant}} × {{result.qty}}</p>
          <dl>
            <dt>按本地标价含运费</dt><dd>{{money(result.baseline)}}</dd>
            <dt>订单应付</dt><dd>{{money(result.expected)}}</dd>
            <dt>已付金额</dt><dd>{{money(result.paid)}}</dd>
            <template v-if="result.expected!==result.paid">
              <dt>{{result.paid<result.expected?'少付金额':'多付金额'}}</dt>
              <dd class="delta">{{money(Math.abs(result.expected-result.paid))}}</dd>
            </template>
            <dt>已退金额</dt><dd>{{money(result.refunded)}}</dd>
            <dt>{{result.source==='manual'?'支付状态':'渠道订单状态'}}</dt><dd>{{result.payment}}</dd>
            <dt>售后退款</dt><dd>{{result.refund}}</dd>
          </dl>
          <small>{{time(result.checked_at)}} 核对。{{result.source==='manual'?'仅依据手动录入的信息。':''}}请在平台核实最新订单、收款及退款状态。此结果不能作为发货凭证。</small>
        </div>
        <div v-else class="padded stack compact">
          <div>
            <small>{{baseline===undefined?'当前规格单价':'本地标价合计 · 含运费'}}</small>
            <strong>{{money(baseline??product.price)}}</strong>
          </div>
          <small>标价 {{money(product.price)}} / 件　整单运费 {{money(product.shipping)}}</small>
          <p>{{authorized?'确认查询后':'录入订单并开始核对后'}}，这里会显示订单金额、付款和退款的核对结果。</p>
          <small>只读核对不会更改订单、扣库存或发货。</small>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.tabs button,h2{gap:8px}
.tabs svg{width:17px}
.pane{align-items:start}
fieldset{margin:0}
.notes{margin:0;padding-left:20px;line-height:1.75;overflow-wrap:anywhere}
.notes li+li{margin-top:5px}
code{color:var(--ink);overflow-wrap:anywhere}
.output{scroll-margin-block:92px;outline-offset:-4px}
.output:focus{outline:2px solid #9cd3c4;border-radius:12px}
.delta{color:#986110;font-weight:700}
dl{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:10px;margin:0;font-variant-numeric:tabular-nums}
dt{color:var(--sub)}
dd{margin:0;text-align:right;font-weight:600}
@media(max-width:760px){
  .tabs{gap:12px}
  .tabs button{gap:5px;min-height:40px}
  .text{min-height:36px}
  .two{gap:12px 8px}
}
@media(max-width:390px){
  .tabs svg{display:none}
  .two{grid-template-columns:minmax(0,1fr)}
}
</style>
