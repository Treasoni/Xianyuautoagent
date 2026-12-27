<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref,watch} from 'vue'
import {ArrowRight,ArrowUpRight,ClipboardCheck,FilePenLine,Link2,PackagePlus,RefreshCw,Search,Unlink2} from 'lucide-vue-next'
import type {Account,Product} from './assist'
import {date,money} from './model'
import {ask,go,request,success,useTask} from './store'
import {blankLookup,blankManual,compareInput,exampleFor,itemId,itemUrl,linkedFields,linkTarget,lookupInput,
  mappingInput,numbers,pastedAmounts,payments,refunds,type Lookup,type Mapping,type Result,type Status} from './reconcile'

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
const links=ref<Mapping[]>([]), editing=ref(linkedFields()), linksLoading=ref(true), linksFailed=ref(false)
const link=computed(()=>links.value.find(l=>l.product_id===selected.value))
const stale=computed(()=>!!link.value&&link.value.version!==product.value?.version)
const applied=computed(()=>stale.value?undefined:link.value)
const linkError=ref('')
const linkForm=ref<HTMLDetailsElement>()
const pasteNote=ref(''), pasteFailed=ref(false)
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
let revision=0, connectionRevision=0, linkRevision=0
function invalidate(){
  revision++
  result.value=undefined
  message.value=''
  pasteNote.value=''
}
function clear(){
  manual.value=blankManual()
  lookup.value={...blankLookup(),...linkedFields(applied.value)}
  demo.value=false
  invalidate()
}
function resetLink(){
  editing.value=linkedFields(link.value)
  linkError.value=''
  if(linkForm.value)linkForm.value.open=false
  lookup.value={...blankLookup(),...linkedFields(applied.value)}
}
async function readLinks(){
  const token=++linkRevision
  links.value=[]
  linksLoading.value=true
  linksFailed.value=false
  try{
    const rows=await request<Mapping[]>('/readonly/'+props.account.id+'/mappings')
    if(token===linkRevision)links.value=rows
  }catch{
    if(token===linkRevision)linksFailed.value=true
  }finally{
    if(token===linkRevision)linksLoading.value=false
  }
}
onMounted(readLinks)
watch([()=>props.account.id,()=>props.account.version],readLinks,{flush:'sync'})
watch([link,selected,()=>product.value?.version,authorized,reason],resetLink,{flush:'sync'})
function pasteManual(event:ClipboardEvent){
  if(locked.value||busy.value||authorized.value)return
  try{
    manual.value=pastedAmounts(event.clipboardData?.getData('text/plain')??'')
    demo.value=false
    pasteFailed.value=false
    pasteNote.value='已在本页填入金额。请核实数量、已退金额、付款及售后状态，再开始核对。'
  }catch{
    invalidate()
    pasteFailed.value=true
    pasteNote.value='未填入金额。请只粘贴应付、实付各一行，可加一行已退金额。请勿粘贴整单、订单号或个人信息。'
  }
}
function discard(event:Event){
  const input=event.target as HTMLInputElement
  input.value=''
}
function pasteItem(event:ClipboardEvent){
  try{
    editing.value.provider_item=itemId(event.clipboardData?.getData('text/plain')??'')
    linkError.value=''
  }catch{
    editing.value.provider_item=''
    linkError.value='请粘贴商品编号或 www.goofish.com 的商品页链接。短链接请先在浏览器中打开。'
  }
}
function saveLink(remove=false){
  run(async()=>{
    const p=product.value
    if(!p||locked.value||linksFailed.value||linksLoading.value||connecting.value)return
    const payload=remove?linkTarget(props.account,p,link.value):mappingInput(props.account,p,editing.value,link.value)
    const title=remove?'解除关联':'保存关联'
    const note=remove?'只删除本机记录，闲鱼商品不会改变。':'只在本机保存商品与规格编号，不保存订单号或原链接。请确认商品属于当前店铺。'
    const token=linkRevision, current=revision
    if(!await ask(note,title+' · '+p.name+' · '+p.variant,title)||current!==revision||token!==linkRevision)return
    const saved=await request<Mapping>('/readonly/mapping'+(remove?'/remove':''),payload)
    if(token!==linkRevision)return
    const others=links.value.filter(l=>l.product_id!==p.id)
    links.value=remove?others:[...others,saved]
    success(remove?'已解除本地关联':'编号已保存到本地')
  })
}
watch([manual,lookup],invalidate,{deep:true,flush:'sync'})
watch(()=>[manual.value.qty,manual.value.agreed,manual.value.freight,manual.value.discount,manual.value.adjusted],
  ()=>{manual.value.confirmed=false},{flush:'sync'})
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
onBeforeUnmount(()=>{connectionRevision++;linkRevision++;invalidate()})

function adjust(){
  const p=product.value, m=manual.value
  if(!p||!m.adjusted)return
  if(!m.agreed)m.agreed=(p.price/100).toFixed(2)
  if(!m.discount)m.discount='0'
  if(!m.freight)m.freight=(p.shipping/100).toFixed(2)
}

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
    if(!authorized.value||!status.value?.connected||locked.value||connecting.value||!p||linksLoading.value||linksFailed.value)return
    invalidate()
    const before=revision
    const params=lookupInput(props.account,p,lookup.value,link.value)
    const title='查询「'+props.account.name+'」的一笔订单？'
    const note='本次按「'+p.name+' · '+p.variant+'」核对。'+signing+'还将发送订单号，读取这笔订单的付款和退款信息。'
    if(!await ask(note,title,'查询这一单')||before!==revision)return
    // Discard the order number and unsaved identifiers before waiting for the network.
    lookup.value={...blankLookup(),...linkedFields(applied.value)}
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
        <div class="padded stack compact">
          <label>本地商品规格
            <select v-model="selected" data-testid="readonly-product">
              <option v-for="p in products" :key="p.id" :value="p.id">{{p.name}} · {{p.variant}}</option>
            </select>
          </label>
          <div v-if="linksFailed" class="row wrap spread" role="alert">
            无法读取商品关联，仍可手动核对。
            <button class="text" @click="readLinks">重新读取</button>
          </div>
          <small v-else-if="linksLoading">正在读取本地关联…</small>
          <template v-else>
            <div v-if="stale" class="warning" role="status">规格已编辑，请核实后重新保存或解除关联。确认前不能使用授权查询。</div>
            <details class="mapping" ref="linkForm">
              <summary data-testid="readonly-map-toggle">{{link?'管理商品关联':'关联闲鱼商品（可选）'}}</summary>
              <form class="stack compact" autocomplete="off" @submit.prevent="saveLink()">
                <small>个人卖家只需商品编号。粘贴网页链接时，仅提取编号，不读取闲鱼页面。</small>
                <fieldset class="stack compact" :disabled="locked||busy||connecting">
                  <label>闲鱼商品 ID 或网页链接
                    <input v-model="editing.provider_item" data-testid="readonly-map-item" required
                      placeholder="粘贴商品编号或商品页链接" @paste.prevent="pasteItem" @input="linkError=''">
                  </label>
                  <small v-if="linkError" class="warning" role="alert">{{linkError}}</small>
                  <div class="two">
                    <label>闲管家商品 ID（选填）<input v-model="editing.provider_product" inputmode="numeric" data-testid="readonly-map-product"></label>
                    <label>闲管家 SKU ID（选填）<input v-model="editing.provider_sku" inputmode="numeric" data-testid="readonly-map-sku"></label>
                  </div>
                  <small>有闲管家授权时可成对填写两个编号。编号保存在本机，关联不代表获得授权。</small>
                  <div class="row wrap">
                    <button class="btn" data-testid="readonly-map-save"><Link2/>保存关联</button>
                    <button v-if="link" type="button" class="text" data-testid="readonly-map-remove" @click="saveLink(true)">解除关联</button>
                    <button v-else-if="!authorized" type="button" class="text" @click="readLinks">刷新关联</button>
                  </div>
                </fieldset>
              </form>
            </details>
            <div v-if="link||authorized" class="row wrap spread">
              <a v-if="applied" data-testid="readonly-map-open" class="text item-link" :href="itemUrl(applied.provider_item)"
                 target="_blank" rel="noopener noreferrer">查看闲鱼商品 {{applied.provider_item}}<ArrowUpRight/></a>
              <button class="text" :disabled="busy||connecting" @click="readLinks">刷新关联</button>
            </div>
          </template>
          <form class="stack compact" autocomplete="off" @submit.prevent="authorized?query():compare()">
            <template v-if="!authorized">
              <small>对照平台订单填写，金额以元为单位。没有收款或退款时填 0。无需订单号，只核对本次，不保存订单。</small>
              <label>粘贴两行金额（可选）
                <input type="text" autocomplete="off" spellcheck="false" :disabled="locked||busy" data-testid="readonly-paste"
                  placeholder="仅在此处粘贴，不保留原文" aria-describedby="paste-help"
                  @paste.prevent="pasteManual" @beforeinput.prevent @drop.prevent @input="discard">
                <small id="paste-help">第一行「应付 ¥105.00」，第二行「实付 ¥104.99」。可加「已退金额 0」。不含个人信息。成功后会重填本表，请先保存所需信息。</small>
              </label>
              <p v-if="pasteNote" :class="pasteFailed?'warning':'hint'" data-testid="readonly-paste-note" role="status">{{pasteNote}}</p>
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
              <label class="choice"><input type="checkbox" v-model="manual.adjusted" :disabled="locked" @change="adjust" data-testid="readonly-adjust">按议价、优惠或调整后的运费核对</label>
              <fieldset v-if="manual.adjusted" class="stack compact" :disabled="locked">
                <div class="two">
                  <label>成交单价<input v-model="manual.agreed" inputmode="decimal" required data-testid="readonly-agreed"></label>
                  <label>额外整单优惠<input v-model="manual.discount" inputmode="decimal" required data-testid="readonly-discount"></label>
                  <label>实收整单运费<input v-model="manual.freight" inputmode="decimal" required data-testid="readonly-freight"></label>
                </div>
                <small>按成交单价 × 数量 − 额外优惠 ＋ 运费核对。已计入单价的优惠不重复填写。减免的运费会占用让价空间。</small>
                <label class="choice"><input type="checkbox" v-model="manual.confirmed" data-testid="readonly-confirmed" required>已与买家确认上述成交条件</label>
              </fieldset>
            </template>
            <template v-else>
              <small>仅核对所选规格。请逐项对照编号，无独立 SKU ID 时请改用手动核对。</small>
              <fieldset class="two" :disabled="locked||busy||connecting||linksLoading||linksFailed||stale">
                <label v-for="key in fields" :key="key">{{numbers[key]}}
                  <input inputmode="numeric" required autocomplete="off" :data-testid="'readonly-'+key"
                    :value="lookup[key]" :readonly="key!=='order_no'&&!!applied?.[key]"
                    :placeholder="key==='order_no'?'10 至 32 位数字':'1 至 20 位正整数'" @input="inputID(key,$event)">
                </label>
              </fieldset>
              <small>确认后将向闲管家发送订单号并查询付款、退款等信息。商品与规格编号只在本地比对。提交后清空订单号和未保存的编号。</small>
            </template>
            <div class="row wrap spread">
              <button class="text" type="button" data-testid="readonly-clear" @click="clear">一键清空</button>
              <button v-if="authorized" type="submit" class="btn primary" data-testid="readonly-lookup" :disabled="locked||busy||connecting||linksLoading||linksFailed||stale">
                <Search/>{{busy?'等待查询…':'查询这一单'}}
              </button>
              <button v-else type="submit" class="btn primary" data-testid="readonly-compare" :disabled="locked||busy">
                <ClipboardCheck/>{{busy?'正在核对…':'开始核对'}}
              </button>
            </div>
          </form>
        </div>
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
            <template v-if="result.pricing">
              <dt>成交单价</dt><dd>{{money(result.pricing.unit)}}</dd>
              <dt>额外整单优惠</dt><dd>{{money(result.pricing.discount)}}</dd>
              <dt>实收整单运费</dt><dd>{{money(result.pricing.freight)}}</dd>
              <dt>约定成交合计</dt><dd>{{money(result.pricing.calculated)}}</dd>
            </template>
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
.mapping{padding:10px 14px;background:#f5faf8;border-radius:10px}
.mapping summary{cursor:pointer;color:var(--brand);font-weight:600}
.mapping form{margin-top:14px}
.choice{flex-direction:row;align-items:center;cursor:pointer}
.item-link{max-width:100%;overflow-wrap:anywhere}
input[readonly]{background:#f4f7f8}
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
