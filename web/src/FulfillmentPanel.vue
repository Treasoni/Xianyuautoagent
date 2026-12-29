<script setup lang="ts">
import {computed,onBeforeUnmount,ref,shallowRef,watch} from 'vue'
import {ClipboardCheck,RefreshCw} from 'lucide-vue-next'
import type {Account,Product} from './assist'
import type {Rule} from './duty'
import {money,toCents} from './model'
import {ask,request,state,success,timestamp} from './store'

const modes={off:'关闭',approval:'每单审批',auto:'自动'}
const kinds={text:'固定文字',card:'卡密券码',parcel:'登记发货',api:'接口交付',service:'服务工单'}
const labels={approval:'待审批',approved:'待重新核单',held:'转人工',pending:'待回执',unknown:'待查证',failed:'执行失败',done:'已确认'}
type Mode=keyof typeof modes
interface Task {
  id:string; revision:number; current:boolean; operation:'price'|'delivery'; delivery:keyof typeof kinds
  qty:number; due:number; shipping:number; target:number; reason:string; status:keyof typeof labels
  checked_at:number; units:{piece:number;status:'pending'|'done'|'failed'|'unknown'}[]
}
interface Panel {
  revision:number; price_mode:Mode; delivery_mode:Mode; stale:boolean; tasks:Task[]
  mapping:null|{provider_item:string;provider_product:string;provider_sku:string;mapping_version:number}
}
const props=defineProps<{
  account:Account; product:Product; rule?:Rule; ready:boolean; active:boolean; unavailable:boolean; edited:boolean
}>()
const panel=shallowRef<Panel>()
const pricing=ref<Mode>('off'), delivery=ref<Mode>('off')
const prices=ref<Record<string,string>>({})
const error=ref(''), loadError=ref(''), busy=ref(false), loading=ref(false)
const base='/duty/fulfillment/'
const dirty=computed(()=>!!panel.value&&(pricing.value!==panel.value.price_mode||delivery.value!==panel.value.delivery_mode))
const activeMode=computed(()=>panel.value&&(panel.value.price_mode!=='off'||panel.value.delivery_mode!=='off'))
const blocked=computed(()=>!!loadError.value||!props.active||props.unavailable||busy.value)
const missing=computed(()=>{
  if(!props.ready)return '未配置订单接入密钥。先接入有权限的本机订单程序，扫码登录不提供订单权限。'
  if(props.edited||!props.rule?.sku||props.rule.stale)return '先填写接入规格代号并保存当前值守规则。'
  if(props.rule.auto_delivery)return '请先关闭下方的旧版自动交付并保存规则，避免两条渠道重复处理。'
  if(!panel.value?.mapping)return '请在「只读核对」中关联闲鱼商品，并补齐闲管家商品和 SKU 编号。'
  return ''
})
const pending=computed(()=>panel.value?.tasks.filter(t=>t.status==='approval').length??0)
const canDiscount=computed(()=>!!props.product.floor&&props.product.floor<props.product.price)
const name=computed(()=>props.account.name+' · '+props.product.name+' · '+props.product.variant)
const identity=()=>({account_id:props.account.id,account_version:props.account.version,
  product_id:props.product.id,version:props.product.version})
let mounted=true, generation=0
onBeforeUnmount(()=>{mounted=false;generation++})

async function load(reset=false){
  if(!props.active||!mounted||busy.value||loading.value)return
  const n=++generation
  loading.value=true
  try{
    const next=await request<Panel>(base+props.account.id+'/'+props.product.id)
    if(n!==generation||!mounted)return
    if(!panel.value||reset||panel.value.revision!==next.revision||
      panel.value.mapping?.mapping_version!==next.mapping?.mapping_version||panel.value.stale!==next.stale){
      if(!reset&&dirty.value)error.value='授权或映射已变化，请重新确认交易设置。'
      pricing.value=next.price_mode
      delivery.value=next.delivery_mode
      prices.value={}
    }
    panel.value=next
    loadError.value=''
  }catch{if(n===generation)loadError.value='交易状态无法读取。请刷新核对，勿重复执行。'}
  finally{if(n===generation)loading.value=false}
}
watch([()=>props.active,()=>state.value.serial,()=>Math.floor(timestamp.value/15000)],()=>void load(),{immediate:true})

async function confirm(path:string,body:object,title:string,message:string,button:string){
  if(blocked.value||loading.value)return
  busy.value=true
  error.value=''
  let submitted=false
  try{
    const token=generation
    if(!await ask(name.value+'\n'+message,title,button,'live-confirm'))return
    if(!mounted||token!==generation||!props.active||props.unavailable)return
    submitted=true
    await request(base+path,body)
    if(mounted)success(path==='settings'?'已保存交易设置':'已记录决定，请等待渠道核对')
  }catch(e){if(mounted)error.value=e instanceof Error?e.message:'提交结果不明，请刷新核对。'}
  finally{
    busy.value=false
    if(mounted&&submitted)await load()
  }
}
function save(disable=false){
  const current=panel.value
  if(!current||!disable&&missing.value)return
  const price_mode=disable?'off':pricing.value, delivery_mode=disable?'off':delivery.value
  void confirm('settings',{...identity(),price_mode,delivery_mode,rule_revision:props.rule?.revision??0,
    mapping_version:current.mapping?.mapping_version??0,revision:current.revision},
    '确认交易设置？','订单改价 · '+modes[price_mode]+'\n'+kinds[props.product.delivery]+' · '+modes[delivery_mode]+
    '\n更改后，原授权下的待审批订单需人工核对。已经下发的指令无法撤回。'+
    (disable?'':'本机授权程序可按此设置操作真实订单。'),'确认保存')
}
function decide(t:Task,approve:boolean){
  if(approve&&(!t.current||!!missing.value||dirty.value))return
  let target=t.target
  if(approve&&t.operation==='price'&&!target){
    try{target=toCents(prices.value[t.id]??'')}
    catch{error.value='请输入要审批的含运费总价，最多两位小数。';return}
    const floor=(props.product.floor??props.product.price)*t.qty+t.shipping
    if(target<floor||target>=t.due){error.value='总价不得低于 '+money(floor)+'，且必须低于当前应付。';return}
  }
  void confirm('decision',{...identity(),id:t.id,revision:t.revision,decision:approve?'approve':'reject',
    verified:approve,target},approve?'已在授权程序核实订单？':'停止这笔操作？','核对码 '+t.id+'\n'+
    (approve?'请核对实际订单与买家、规格、数量 '+t.qty+' 件及含运费总价 '+money(target)+'。确认后渠道可在 2 分钟内重新核单并'+
      (t.operation==='price'?'改价。':'执行'+kinds[t.delivery]+'。'):'停止这笔指令并转人工。不会取消平台上的订单。'),
    approve?'已核实并批准':'停止处理')
}
</script>

<template>
  <details class="card fulfillment">
    <summary data-testid="trade-toggle">
      <strong>订单改价与分件交付</strong>
      <span class="chip" :class="pending||loadError?'amber':activeMode&&ready?'mint':'muted'">
        {{loadError?'读取失败':pending?pending+' 笔待审批':!ready?'未接入':activeMode?'规则已开启':'已关闭'}}
      </span>
      <small>仅限授权订单渠道</small>
    </summary>
    <div class="body stack compact">
      <div class="row wrap spread">
        <div class="row"><ClipboardCheck/><b>{{kinds[product.delivery]}} · {{product.variant}}</b></div>
        <button type="button" class="text" data-testid="trade-refresh" :disabled="loading||busy" @click="load()"><RefreshCw/>刷新核对</button>
      </div>
      <small>个人账号的官网会话只能辅助报价。不能凭昵称或私信认定订单、付款或收货。已配置密钥也需渠道具备对应权限。</small>
      <div v-if="loadError" class="warning" role="alert">{{loadError}}</div>
      <template v-if="panel">
        <div v-if="missing" role="status" class="hint">{{missing}}
          <a v-if="ready&&!panel.mapping" class="text" href="#readonly">去核对关联</a>
        </div>
        <small v-if="panel.mapping">闲鱼商品 {{panel.mapping.provider_item}} · 渠道商品 {{panel.mapping.provider_product}} · SKU {{panel.mapping.provider_sku}}</small>
        <p v-if="panel.stale" role="status" class="warning">绑定已变化，原授权失效。请核对后重新保存。</p>
        <fieldset class="modes" :disabled="blocked||!!missing">
          <label>待付款改价
            <select v-model="pricing" data-testid="trade-price">
              <option v-for="(label,key) in modes" :key="key" :value="key" :disabled="key!=='off'&&!canDiscount">{{label}}</option>
            </select>
          </label>
          <label>已付款交付
            <select v-model="delivery" data-testid="trade-delivery">
              <option v-for="(label,key) in modes" :key="key" :value="key">{{label}}</option>
            </select>
          </label>
          <button class="btn primary" type="button" data-testid="trade-save" :disabled="!dirty||loading" @click="save()">保存交易设置</button>
        </fieldset>
        <small v-if="!canDiscount">设置低于售价的底价后，才可启用改价。</small>
        <small v-else>自动改价只采信同一渠道会话已确认的有效报价。网页议价须核实订单并单独审批。</small>
        <small>改动规则、关联或交易设置后需重新核对。指令只下发一次，回执不明时请先联系渠道查证。</small>
        <div v-if="activeMode"><button class="text stop" type="button" :disabled="blocked||loading" @click="save(true)">关闭本规格改价与分件交付</button></div>
        <div v-if="error" role="alert" class="warning">{{error}}</div>
        <div class="tasks">
          <p v-if="!panel.tasks.length" class="muted">本规格暂无授权渠道订单。试聊和模拟交易不会计入。</p>
          <article v-for="t in panel.tasks" :key="t.id" class="entry stack compact" data-testid="trade-task">
            <div class="row wrap spread">
              <b>{{t.operation==='price'?'改价':kinds[t.delivery]}} · {{t.qty}} 件 · {{money(t.due)}}</b>
              <span class="chip" :class="t.status==='done'?'mint':t.status==='failed'||t.status==='held'?'red':'amber'">{{labels[t.status]}}</span>
            </div>
            <small>核对码 <code>{{t.id}}</code> · {{new Date(t.checked_at*1000).toLocaleString()}}</small>
            <small>含运费 {{money(t.shipping)}}<template v-if="t.operation==='price'&&t.target"> · 目标总价 {{money(t.target)}}</template> · {{t.reason}}</small>
            <details v-if="t.units.length"><summary>分件结果 · {{t.units.filter(u=>u.status==='done').length}} / {{t.units.length}} 已确认</summary>
              <div class="row wrap"><span v-for="u in t.units" :key="u.piece">第 {{u.piece}} 件 · {{labels[u.status]}}</span></div>
            </details>
            <template v-if="t.status==='approval'||t.status==='approved'">
              <small v-if="!t.current">原授权已失效，请转人工核查。</small>
              <label v-if="t.status==='approval'&&t.current&&!t.target">人工核实后的含运费总价（元）
                <input v-model="prices[t.id]" inputmode="decimal" maxlength="14" placeholder="在授权程序和官网核对后填写" :disabled="blocked">
              </label>
              <div class="row wrap">
                <button type="button" class="btn" :disabled="blocked||loading" @click="decide(t,false)">转人工</button>
                <button v-if="t.status==='approval'" type="button" class="btn primary" data-testid="trade-approve"
                  :disabled="blocked||loading||!!missing||!t.current||dirty" @click="decide(t,true)">核实并批准</button>
              </div>
            </template>
          </article>
        </div>
      </template>
    </div>
  </details>
</template>

<style scoped>
.fulfillment>summary{padding:14px 20px;font-size:15px}
summary{cursor:pointer;color:var(--ink);overflow-wrap:anywhere}
summary .chip{margin-left:8px}
summary small{display:inline;margin-left:12px}
.body{padding:0 20px 18px;overflow-wrap:anywhere;font-size:14px}
.body svg{color:var(--brand)}
.modes{display:grid;gap:12px;grid-template-columns:1fr 1fr auto;align-items:end}
.stop{color:#aa3d25}
.tasks{max-height:390px;overflow:auto}
.tasks p,.entry{padding:14px 0;border-top:1px solid var(--line)}
.tasks summary{font-size:13px;color:var(--brand)}
.tasks details .row{font-size:12px;padding-top:8px}
@media(max-width:620px){
  .fulfillment>summary{padding:14px}
  summary small{display:block;margin:5px 0 0}
  .body{padding:0 14px 14px}
  .modes{grid-template-columns:minmax(0,1fr)}
}
</style>
