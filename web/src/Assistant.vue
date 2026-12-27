<script setup lang="ts">
import {computed,onBeforeUnmount,ref,watch} from 'vue'
import {ElDialog} from 'element-plus'
import {ArrowUpRight,Boxes,ClipboardCheck,Copy,FileText,FlaskConical,MessageSquareText,Package,Palette,Pencil,Plus,Ticket,Trash2} from 'lucide-vue-next'
import {ask,error,request,success,useTask} from './store'
import {money} from './model'
import {editProduct,productInput,templates,type ProductForm} from './advice'
import type {Account,Draft,Product,Rehearsal} from './assist'

const props=defineProps<{account:Account;products:Product[];paused:boolean}>()
const emit=defineEmits<{refresh:[]}>()
const icons={parcel:Package,text:FileText,card:Ticket,api:Boxes,service:Palette}
const tones={parcel:'mint',text:'blue',card:'amber',api:'purple',service:'mint'}
const questions=['这款多少钱？','可以优惠吗？','怎么发货？','想申请退款']
const adding=ref(false), editor=ref(false), form=ref<ProductForm>()
const selected=ref(''), qty=ref('1'), inquiry=ref('')
const {busy:saving,run:saveTask}=useTask()
const {busy:drafting,run:draftTask}=useTask()
const {busy:rehearsing,run:rehearsalTask}=useTask()
const example=ref<Rehearsal>(), draft=ref<Draft>(), reply=ref<HTMLElement>()
const items=computed(()=>props.products.filter(p=>p.account_id===props.account.id))
watch(items,list=>{
  if(!list.some(p=>p.id===selected.value)) selected.value=list[0]?.id||''
},{immediate:true})
const product=computed(()=>items.value.find(p=>p.id===selected.value))
const template=computed(()=>templates.find(t=>t.delivery===product.value?.delivery))
const disabledReason=computed(()=>props.paused?'辅助功能已暂停':props.account.blocked?'店铺已暂停':props.account.expired?'授权记录已到期':'')
const count=computed(()=>/^\d+$/.test(qty.value)&&+qty.value>=1&&+qty.value<=100?+qty.value:0)
const available=computed(()=>!!product.value && !disabledReason.value && !!count.value)
const canDraft=computed(()=>available.value && !!inquiry.value.trim() && !drafting.value)

// Invalidate requests on every context change, including switching away and back.
let context=0, revision=0, mounted=true
function resetResults(){
  context++
  draft.value=undefined
  example.value=undefined
}
watch([selected,()=>props.account.id,()=>props.account.version,()=>product.value?.version,disabledReason],()=>{
  resetResults()
  inquiry.value=''
  qty.value='1'
},{flush:'sync'})
watch(qty,resetResults,{flush:'sync'})
watch(inquiry,()=>{ revision++; draft.value=undefined },{flush:'sync'})
onBeforeUnmount(()=>{ mounted=false; resetResults() })

function openEditor(values:ProductForm){
  form.value={...values}
  editor.value=true
}
function save(){
  saveTask(async()=>{
    if(!form.value)return
    const body=productInput(form.value,props.account.id)
    const result=await request<Product>('/assist/products',body)
    if(!mounted)return
    resetResults()
    selected.value=result.id
    adding.value=editor.value=false
    emit('refresh')
    success('规格已保存到本地')
  })
}
function remove(p:Product){
  saveTask(async()=>{
    if(!await ask('将删除本地的「'+p.name+' · '+p.variant+'」及其配置。闲鱼上的商品不会改变。','删除这个规格？','确认删除')||!mounted)return
    await request('/assist/products/'+p.id+'/remove',{account_id:p.account_id,version:p.version})
    if(!mounted)return
    resetResults()
    selected.value=''
    emit('refresh')
    success('已删除本地规格')
  })
}
function input(p:Product){
  return {account_id:p.account_id,product_id:p.id,version:p.version,qty:count.value}
}
function generate(){
  if(!canDraft.value)return
  draftTask(async()=>{
    if(!product.value)return
    const current=context, question=revision
    draft.value=undefined
    const result=await request<Draft>('/assist/draft',{...input(product.value),text:inquiry.value.trim()})
    if(context===current&&revision===question) draft.value=result
  })
}
function rehearse(){
  if(!available.value)return
  rehearsalTask(async()=>{
    if(!product.value)return
    const current=context
    example.value=undefined
    const result=await request<Rehearsal>('/assist/rehearse',input(product.value))
    if(context===current)example.value=result
  })
}
async function copyReply(){
  if(!available.value||!draft.value?.reply||draft.value.handoff)return
  const current=draft.value
  try{
    await navigator.clipboard.writeText(current.reply)
    if(current===draft.value)success('已复制草稿，请核对后手动发送')
  }catch{
    if(current!==draft.value||!reply.value)return
    const selection=window.getSelection()
    selection?.selectAllChildren(reply.value)
    error(new Error('浏览器未允许复制，请手动复制回复草稿'))
  }
}
</script>

<template>
  <div class="stack assistant">
    <section class="card padded stack compact">
      <div class="heading">
        <h2>{{items.length?'商品与规格':'选择商品模板'}}</h2>
        <button v-if="items.length" class="text" data-testid="assist-product-add" :aria-expanded="adding" @click="adding=!adding">
          <Plus v-if="!adding"/>{{adding?'收起模板':'新增规格'}}
        </button>
      </div>
      <template v-if="!items.length||adding">
        <p>选择交付方式，修改示例中的价格、库存和说明。每个规格单独保存。</p>
        <div class="presets">
          <button v-for="t in templates" :key="t.delivery" :data-testid="'assist-template-'+t.delivery"
            class="preset" :disabled="saving" @click="openEditor(t)">
            <span class="tile" :class="tones[t.delivery]"><component :is="icons[t.delivery]"/></span>
            <span><b>{{t.title}}</b><small>{{t.name}}</small></span><ArrowUpRight/>
          </button>
        </div>
      </template>
      <div v-if="product" class="row wrap product-bar">
        <label class="selection">当前规格
          <select data-testid="assist-product" v-model="selected">
            <option v-for="p in items" :key="p.id" :value="p.id">{{p.name}} · {{p.variant}}</option>
          </select>
        </label>
        <label class="amount">购买数量
          <input data-testid="assist-qty" v-model="qty" inputmode="numeric" maxlength="3" :aria-invalid="!count">
        </label>
        <div class="row tools">
          <button class="btn" data-testid="assist-product-edit" :disabled="saving" @click="openEditor(editProduct(product))"><Pencil/>编辑</button>
          <button class="icon" aria-label="删除本地规格" title="删除本地规格" data-testid="assist-product-remove" :disabled="saving" @click="remove(product)"><Trash2/></button>
        </div>
      </div>
      <div v-if="product" class="row wrap facts">
        <span class="chip mint">{{template?.title}}</span>
        <span>单价 <b>{{money(product.price)}}</b></span>
        <span>整单运费 <b>{{money(product.shipping)}}</b></span>
        <span>库存 <b>{{product.stock}}</b></span>
        <span>{{product.floor===null?'不让价':'已设置底价'}}</span>
      </div>
      <div v-if="product&&(!count||disabledReason)" role="status" class="warning">
        {{disabledReason?disabledReason+'，暂时无法生成草稿或预演。':'购买数量请填写 1 至 100 之间的整数。'}}
      </div>
    </section>

    <div v-if="product" class="home-grid workspace-tools">
      <section class="card">
        <div class="section-title"><h2 class="row"><MessageSquareText/>回复草稿</h2><span class="chip mint">仅本地生成</span></div>
        <div class="padded stack compact">
          <label>买家咨询
            <textarea v-model="inquiry" data-testid="assist-text" rows="3" maxlength="500" placeholder="先去掉姓名、电话、地址等信息，再输入问题" :disabled="!!disabledReason"/>
          </label>
          <div class="row wrap samples">
            <button v-for="q in questions" :key="q" class="prompt" :disabled="!!disabledReason" @click="inquiry=q">{{q}}</button>
          </div>
          <div class="row wrap spread">
            <small>草稿需本人核对并手动发送</small>
            <button class="btn primary" :disabled="!canDraft" data-testid="assist-generate" @click="generate">{{drafting?'正在生成…':'生成草稿'}}</button>
          </div>
          <div role="status" v-if="draft" class="stack compact result" data-testid="assist-draft">
            <div class="row wrap spread"><b>{{draft.intent}}</b>
              <span v-if="draft.handoff" class="chip amber">需要人工处理</span>
              <button v-else-if="draft.reply" class="text" data-testid="assist-copy" @click="copyReply"><Copy/>复制草稿</button>
            </div>
            <p v-if="!draft.handoff&&draft.reply" class="hint" ref="reply">{{draft.reply}}</p>
            <p v-if="draft.reason" :class="{warning:draft.handoff}"><small>卖家提示 · 不随草稿复制</small>{{draft.reason}}</p>
          </div>
        </div>
      </section>
      <section class="card">
        <div class="section-title"><h2 class="row"><FlaskConical/>预演一单</h2><span class="chip muted">不扣库存</span></div>
        <div class="padded stack compact">
          <div class="row wrap spread">
            <div><small>按标价合计 · 含运费</small><strong>{{count?money(product.price*count+product.shipping):'—'}}</strong></div>
            <button class="btn" :disabled="!available||rehearsing" data-testid="assist-rehearse" @click="rehearse">
              <ClipboardCheck/>{{rehearsing?'正在预演…':example?'重新预演':'开始预演'}}
            </button>
          </div>
          <p v-if="!example">查看示例报价、付款核对及{{template?.title}}流程。不会创建订单、收款或发货。</p>
          <div v-else class="stack compact result" role="status" data-testid="assist-rehearsal">
            <b>{{example.blocked?'预演已暂停':'模拟报价 · '+money(example.total)}}</b>
            <p v-if="example.reason" :class="{warning:example.blocked}">{{example.reason}}</p>
            <p v-if="!example.blocked&&example.reply" class="hint">{{example.reply}}</p>
            <ol v-if="example.steps.length" class="step-list">
              <li v-for="(step,i) in example.steps" :key="i">{{step}}</li>
            </ol>
          </div>
        </div>
      </section>
    </div>
    <ElDialog v-model="editor" :title="form?.id?'编辑商品规格':'新增商品规格'" append-to-body width="min(94vw,560px)"
      :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" destroy-on-close>
      <form v-if="form" class="stack compact" @submit.prevent="save">
        <small>只保存本地配置，不会发布到闲鱼。请勿填写卡密、密钥或买家资料。</small>
        <label>交付方式
          <select v-model="form.delivery"><option v-for="t in templates" :key="t.delivery" :value="t.delivery">{{t.title}}</option></select>
        </label>
        <div class="two">
          <label>商品名称<input v-model="form.name" data-testid="assist-name" maxlength="80" required></label>
          <label>规格名称<input v-model="form.variant" data-testid="assist-variant" maxlength="40" required></label>
          <label>单价（元）<input v-model="form.price" data-testid="assist-price" inputmode="decimal" required></label>
          <label>底价（元，可选）<input v-model="form.floor" data-testid="assist-floor" inputmode="decimal" placeholder="留空不让价"></label>
          <label>整单运费（元）<input v-model="form.shipping" data-testid="assist-shipping" inputmode="decimal" required></label>
          <label>可用库存<input v-model="form.stock" data-testid="assist-stock" inputmode="numeric" required></label>
        </div>
        <label>公开说明（可选）
          <textarea v-model="form.faq" data-testid="assist-faq" maxlength="500" placeholder="输入可直接回复买家的商品介绍"/>
          <small>此段可能原样出现在草稿中，请勿填写底价或内部备注。</small>
        </label>
        <div class="row push">
          <button type="button" class="btn" :disabled="saving" @click="editor=false">取消</button>
          <button type="submit" class="btn primary" :disabled="saving" data-testid="assist-save">保存规格</button>
        </div>
      </form>
    </ElDialog>
  </div>
</template>

<style scoped>
.presets{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px}
.preset{position:relative;display:grid;gap:12px;padding:15px;border:1px solid var(--line);border-radius:11px;text-align:left}
.preset:hover{border-color:#84bbb3;background:#f5fbf9}
.preset>svg{position:absolute;top:15px;right:12px;width:15px;color:var(--sub)}
.preset small{margin-top:4px}
.product-bar{align-items:flex-end}
.selection{flex:1 1 210px}
.amount{width:90px}
.tools{gap:5px}
.facts{gap:8px 18px;font-size:13px;color:var(--sub)}
.facts b,.result b{color:var(--ink)}
.workspace-tools{align-items:start}
.section-title h2{gap:8px}
.section-title h2 svg,.step-list li::marker{color:var(--brand)}
.samples{gap:6px}
.result{padding-top:14px;border-top:1px solid var(--line)}
.result p{white-space:pre-wrap;font-size:13px}
.result .hint{font-size:14px;user-select:text}
.step-list{padding-left:22px;margin:0;line-height:1.65;overflow-wrap:anywhere}
.step-list li+li{margin-top:6px}
@media(max-width:760px){
  .presets{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
  .preset{padding:12px;gap:9px}
  .preset:last-child{grid-column:1/-1;grid-template-columns:auto 1fr;align-items:center}
  .product-bar{gap:10px}
  .selection{flex-basis:100%}
  .tools{margin-left:auto}
  .amount{flex:1}
  .samples .prompt{min-height:36px}
}
</style>
