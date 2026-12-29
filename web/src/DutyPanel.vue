<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref,shallowRef,watch} from 'vue'
import {Headset,MessageSquareText,PackageCheck,Plus,RefreshCw,RotateCcw,Send,Trash2} from 'lucide-vue-next'
import type {Account,Product} from './assist'
import FulfillmentPanel from './FulfillmentPanel.vue'
import {privateInquiry,templates} from './advice'
import {money} from './model'
import {ask,request,state,success,timestamp} from './store'
import {deliveryInput,deliveryStates,editKeywords,editRule,readKeywords,readPolicy,sharedRevision,
  type DutyStatus,type Session,type Trial} from './duty'

const props=defineProps<{account:Account; products:Product[]; paused:boolean; active:boolean}>()
defineEmits<{edit:[]}>()
const data=shallowRef<DutyStatus>()
const selection=ref(''), loading=ref(false), loadError=ref(''), feedback=ref('')
const operation=ref<'save'|'preview'|'handoff'|'shared'|''>('')
const items=computed(()=>props.products.filter(p=>p.account_id===props.account.id))
const product=computed(()=>items.value.find(p=>p.id===selection.value)??items.value[0])
const rule=computed(()=>data.value?.rules.find(r=>r.product_id===product.value?.id))
const kind=computed(()=>product.value?.delivery)
const deliverable=computed(()=>kind.value==='card'||kind.value==='text')
const form=ref(editRule()),content=ref(''),savedForm=ref(''),loadedSource=ref('')
const source=computed(()=>JSON.stringify([props.account.id,props.account.version,product.value?.id,
  product.value?.version,rule.value?.revision??0,!!rule.value?.stale]))
const dirty=computed(()=>!!content.value||JSON.stringify(form.value)!==savedForm.value)
const stale=computed(()=>!!loadedSource.value&&source.value!==loadedSource.value)
const library=computed(()=>data.value?.shared)
const sharedWords=ref(editKeywords()),sharedError=ref(''),loadedShared=ref(''),savedShared=ref('')
const sharedSource=computed(()=>JSON.stringify([props.account.id,props.account.version,
  library.value?.revision,library.value?.stale]))
const sharedDirty=computed(()=>JSON.stringify(sharedWords.value)!==savedShared.value)
const sharedConflict=computed(()=>!!loadedShared.value&&loadedShared.value!==sharedSource.value)
const blocked=computed(()=>props.paused?'处理已暂停':props.account.blocked?'店铺已暂停':props.account.expired?'档案已到期':'')
const unavailable=computed(()=>!!blocked.value||!!loadError.value||!data.value||!product.value||stale.value)
const skuValid=computed(()=>!form.value.sku.trim()
  ? !(form.value.enabled||form.value.auto_delivery)
  : /^[a-zA-Z0-9_-]{1,48}$/.test(form.value.sku.trim()))
const question=ref(''),qty=ref(1),trialError=ref('')
const history=ref<{question:string;result:Trial}[]>([])
const last=computed(()=>history.value.at(-1)?.result)
const ended=computed(()=>last.value?.action==='handoff'||history.value.length>=20)
const sensitive=computed(()=>privateInquiry(question.value))
const canSend=computed(()=>!unavailable.value&&!operation.value&&!ended.value&&!sensitive.value&&
  !!question.value.trim()&&Number.isInteger(qty.value)&&qty.value>0&&qty.value<=100)
const log=ref<HTMLElement>(),input=ref<HTMLTextAreaElement>()
const actionLabel={reply:'回复',silent:'静默',handoff:'转人工'}
let mounted=true,fetchSequence=0,trialSequence=0
function clearHistory(){
  trialSequence++
  history.value=[]
  trialError.value=''
}
function clearPrivate(){
  content.value=question.value=''
  clearHistory()
}
function restore(){
  form.value=editRule(rule.value)
  loadedSource.value=source.value
  savedForm.value=JSON.stringify(form.value)
  clearPrivate()
  qty.value=1
  feedback.value=''
}
function restoreShared(){
  sharedWords.value=editKeywords(library.value?.keywords)
  loadedShared.value=sharedSource.value
  savedShared.value=JSON.stringify(sharedWords.value)
  sharedError.value=''
}
function description(id:string){
  const item=items.value.find(p=>p.id===id)
  return item?item.name+' · '+item.variant:'规格尾号 '+id.slice(-6)
}
function problem(e:unknown){
  return e instanceof Error?e.message:'操作未完成，请稍后重试。'
}
async function load(){
  if(!props.active||!mounted)return
  const sequence=++fetchSequence
  loading.value=true
  try{
    const status=await request<DutyStatus>('/duty/'+props.account.id)
    if(!mounted||sequence!==fetchSequence)return
    data.value=status
    loadError.value=''
    if(!loadedShared.value||(!sharedDirty.value&&sharedConflict.value))restoreShared()
    if(!loadedSource.value||(!dirty.value&&stale.value))restore()
  }catch(e){
    if(mounted&&sequence===fetchSequence)loadError.value=problem(e)
  }finally{
    if(mounted&&sequence===fetchSequence)loading.value=false
  }
}
function refresh(){
  if(!operation.value&&!loading.value)void load()
}
watch([()=>props.active,()=>props.account.version,()=>state.value.serial,()=>Math.floor(timestamp.value/15000)],refresh,{immediate:true})
watch(()=>product.value?.id,restore)
watch([()=>form.value.keywords,()=>form.value.model,()=>form.value.steps,()=>form.value.welcome,qty],clearHistory,{deep:true,flush:'sync'})
watch([blocked,source,sharedSource],()=>{question.value='';clearHistory()},{flush:'sync'})
watch(()=>props.active,active=>{if(!active)content.value=''})
onMounted(()=>window.addEventListener('pagehide',clearPrivate))
onBeforeUnmount(()=>{
  mounted=false
  fetchSequence++
  clearPrivate()
  window.removeEventListener('pagehide',clearPrivate)
})

async function changeProduct(e:Event){
  const select=e.target as HTMLSelectElement
  const id=select.value
  select.value=product.value?.id??''
  await chooseProduct(id)
}
async function chooseProduct(id:string){
  if(id===product.value?.id)return
  if(operation.value||!items.value.some(p=>p.id===id))return
  if(dirty.value&&!await ask('切换规格会清空尚未保存的规则与交付资料。','切换规格？','放弃并切换'))return
  if(mounted&&props.active)selection.value=id
}
defineExpose({chooseProduct})
function identity(p:Product){
  return {account_id:props.account.id,account_version:props.account.version,product_id:p.id,version:p.version}
}
async function saveShared(){
  const saved=library.value
  if(!saved||operation.value||loading.value||blocked.value||loadError.value||sharedConflict.value)return
  operation.value='shared'
  sharedError.value=''
  const base=sharedSource.value
  try{
    const keywords=readKeywords(sharedWords.value)
    if(!saved.stale&&JSON.stringify(keywords)===JSON.stringify(saved.keywords)){
      restoreShared()
      return
    }
    const body={account_id:props.account.id,account_version:props.account.version,revision:saved.revision,keywords}
    const title=keywords.length?'保存 '+keywords.length+' 条通用关键词？':'清空本档案的通用关键词？'
    if(!await ask('将应用到「'+props.account.name+'」的全部规格。本档案的实时监听会停止，外部自动回复需逐个规格重新启用。自动交付设置保持不变。',
      title,keywords.length?'确认保存':'确认清空'))return
    if(!mounted||!props.active||blocked.value||base!==sharedSource.value)return
    await request('/duty/shared',body)
    if(!mounted)return
    loadedShared.value=''
    clearHistory()
    success(keywords.length?'已保存通用关键词':'已清空通用关键词')
    await load()
  }catch(e){
    if(mounted&&base===sharedSource.value)sharedError.value=problem(e)
  }finally{operation.value=''}
}
async function save(){
  const p=product.value, status=data.value
  if(!p||!status||operation.value||unavailable.value)return
  operation.value='save'
  feedback.value=''
  const revision=source.value
  try{
    const {enabled,auto_delivery}=form.value
    if(!skuValid.value)throw new Error('启用任一开关都要填写有效的接入规格代号')
    if(enabled&&!status.ready||auto_delivery&&(!status.delivery_ready||!deliverable.value)){
      throw new Error('当前接入条件不满足，请关闭对应开关后保存')
    }
    const body={
      ...identity(p),revision:rule.value?.revision??0,sku:form.value.sku.trim(),shared_revision:sharedRevision(library.value),
      enabled,auto_delivery,policy:readPolicy(form.value),...deliveryInput(p.delivery,content.value),
    }
    if(enabled||auto_delivery){
      const actions=[enabled?'回复买家':'',auto_delivery?'交付商品':''].filter(Boolean).join('、')
      const shared=enabled&&library.value&&!library.value.stale&&library.value.keywords.length
        ?'回复还会使用已保存的 '+library.value.keywords.length+' 条通用关键词。':''
      if(!await ask('保存后，同机接入程序可按此规则'+actions+'。'+shared+'请核对档案、规格代号和规则。',description(p.id)+' · 确认启用？','确认保存'))return
    }
    if(!mounted||!props.active||unavailable.value||revision!==source.value)return
    await request('/duty/rules',body)
    if(!mounted)return
    content.value=''
    loadedSource.value=''
    data.value=undefined
    success('已保存值守规则')
    await load()
  }catch(e){
    if(mounted&&revision===source.value)feedback.value=problem(e)
  }finally{operation.value=''}
}
async function send(){
  const p=product.value, text=question.value.trim()
  if(!p||!canSend.value)return
  operation.value='preview'
  const n=++trialSequence
  trialError.value=''
  try{
    const result=await request<Trial>('/duty/preview',{
      ...identity(p),qty:qty.value,policy:readPolicy(form.value),shared_revision:sharedRevision(library.value),
      messages:[...history.value.map(turn=>turn.question),text],
      prior:last.value?.history??null,
    })
    if(n!==trialSequence||!mounted)return
    history.value.push({question:text,result})
    question.value=''
    await nextTick()
    if(log.value)log.value.scrollTop=log.value.scrollHeight
  }catch(e){
    if(n===trialSequence&&mounted)trialError.value=problem(e)
  }finally{
    operation.value=''
    await nextTick()
    if(mounted&&n===trialSequence&&props.active&&!ended.value)input.value?.focus({preventScroll:true})
  }
}
async function handoff(session:Session){
  if(operation.value||loadError.value||blocked.value||session.human&&session.pending)return
  operation.value='handoff'
  feedback.value=''
  const human=!session.human
  const body={account_id:props.account.id,account_version:props.account.version,id:session.id,updated_at:session.updated_at,human}
  try{
    if(!human&&!await ask('请确认风险已解除。接入程序将按当前规则处理后续消息。','恢复此会话？','恢复值守'))return
    if(!mounted||!props.active||blocked.value||props.account.version!==body.account_version)return
    await request('/duty/handoff',body)
    if(!mounted)return
    success(human?'已接管会话':'已恢复会话')
    await load()
  }catch(e){if(mounted)feedback.value=problem(e)}
  finally{operation.value=''}
}
</script>

<template>
  <div class="duty stack compact" data-testid="duty-panel">
    <section class="card top">
      <div class="row wrap spread">
        <div>
          <h2>自动值守</h2>
          <p>官网实时客服只需保存对应规格的规则，再回个人卖家助手开启监听。外部接入开关仅供同机授权程序使用。</p>
        </div>
        <button class="btn" data-testid="duty-refresh" :disabled="loading||!!operation" @click="refresh">
          <RefreshCw :class="{spin:loading}"/>刷新状态
        </button>
      </div>
      <details v-if="data" data-testid="duty-ready">
        <summary>接入配置 · 回复{{data.ready?'已配置':'未配置'}} · 交付{{data.delivery_ready?'已配置':'未配置'}}</summary>
      <div class="links">
        <div v-for="link in [{name:'自动回复',ok:data.ready,env:data.env},{name:'自动交付',ok:data.delivery_ready,env:data.delivery_env}]" :key="link.name">
          <span class="chip" :class="link.ok?'mint':'muted'">{{link.name}} · {{link.ok?'变量已配置':'变量未配置'}}</span>
          <code>{{link.env}}</code>
        </div>
      </div>
      <small>这里只显示变量名。已配置仅表示本机密钥可用。请勿将密钥或登录凭据填入表单。</small>
      </details>
    </section>
    <div v-if="loadError" role="alert" class="warning">{{loadError}} 请刷新状态后重试。</div>
    <div v-else-if="!data" role="status" class="hint">正在读取值守配置…</div>
    <div v-if="blocked" class="warning" role="status">{{blocked}}，暂时不能试聊或更改值守配置。</div>
    <details v-if="library" class="card shared">
      <summary data-testid="duty-shared-toggle">
        <strong>档案通用关键词</strong>
        <span class="chip" :class="library.stale||sharedDirty||sharedConflict?'amber':'muted'">
          {{sharedConflict?'版本已变化':library.stale?'待重新确认':sharedDirty?'未保存':library.keywords.length+' 条'}}
        </span>
        <small>适用于「{{account.name}}」的全部规格</small>
      </summary>
      <form class="stack compact" autocomplete="off" @submit.prevent="saveShared">
        <div v-if="sharedConflict" class="warning" role="alert">
          档案或通用关键词已变更。请先核对最新版本。
          <button type="button" class="text" :disabled="!!operation||loading" @click="restoreShared">放弃草稿并载入</button>
        </div>
        <div v-else-if="library.stale" class="warning" role="status">
          档案信息已变化，以下通用关键词已停用。请核对后重新保存。
        </div>
        <fieldset class="stack compact" :disabled="!!operation||!!blocked||!!loadError||sharedConflict">
          <div class="row spread wrap">
            <small class="fill">普通咨询先查规格关键词，再查通用关键词。每组优先匹配最长词，回复留空则静默。最多 20 条。</small>
            <button type="button" class="text" data-testid="duty-shared-add" :disabled="sharedWords.length>=20"
              @click="sharedWords.push({word:'',reply:''})"><Plus/>添加通用关键词</button>
          </div>
          <div class="keywords">
            <div v-for="(k,i) in sharedWords" :key="i" class="keyword">
              <input v-model="k.word" :data-testid="'duty-shared-word-'+i" :aria-label="'通用关键词 '+(i+1)"
                maxlength="40" placeholder="例如 说明书">
              <textarea v-model="k.reply" :data-testid="'duty-shared-reply-'+i" :aria-label="'通用回复 '+(i+1)"
                maxlength="500" rows="1" placeholder="公开说明，留空则静默"/>
              <button type="button" class="icon" :data-testid="'duty-shared-remove-'+i" :aria-label="'删除通用关键词 '+(i+1)"
                @click="sharedWords.splice(i,1)"><Trash2/></button>
            </div>
          </div>
          <small>只按关键词直接匹配。请勿填写联系方式、价格、交易或交付承诺。</small>
          <div class="row wrap spread">
            <small class="fill">保存改动会停止本档案的实时监听和外部自动回复，自动交付设置保持不变。</small>
            <button v-if="sharedDirty" class="text" type="button" @click="restoreShared">撤销修改</button>
            <button class="btn primary" data-testid="duty-shared-save" :disabled="loading||(!sharedDirty&&!library.stale)">
              {{operation==='shared'?'保存中…':library.stale?'核对并重新保存':'保存通用关键词'}}
            </button>
          </div>
        </fieldset>
        <div v-if="sharedError" role="alert" class="warning" data-testid="duty-shared-error">{{sharedError}}</div>
      </form>
    </details>
    <div v-if="data&&!product" class="card empty">
      <PackageCheck/>先在个人卖家助手中添加并保存一个商品规格。
      <button class="text" @click="$emit('edit')">去添加规格</button>
    </div>
    <template v-if="data&&product">
      <div class="pick row wrap">
        <label class="fill">值守规格
          <select :value="product.id" data-testid="duty-product" :disabled="!!operation" @change="changeProduct">
            <option v-for="p in items" :key="p.id" :value="p.id">{{description(p.id)}}</option>
          </select>
        </label>
        <div class="facts">
          <b>{{templates.find(t=>t.delivery===kind)?.title}} · {{money(product.price)}} / 件</b>
          <small>{{product.floor===null?'未设底价，不让价':'底价 '+money(product.floor)}} · 整单运费 {{money(product.shipping)}}</small>
        </div>
        <button class="text" @click="$emit('edit')">管理规格</button>
        <button class="text shortcut" @click="log?.scrollIntoView({block:'center'})">去试聊</button>
      </div>
      <div v-if="stale" class="warning" role="alert">档案、商品或规则已变更，请重新载入后编辑。
        <button class="text" :disabled="!!operation" @click="restore">放弃草稿并载入</button>
      </div>
      <div v-else-if="rule?.stale" class="warning" role="status">原规则已失效，请核对商品和交付设置后重新保存。</div>
      <FulfillmentPanel :key="source" :product="product" :account="account" :rule="rule"
        :ready="data.delivery_ready" :active="active" :unavailable="unavailable||!!operation" :edited="dirty"/>
      <div class="columns">
        <form class="card padded stack compact" autocomplete="off" @submit.prevent="save">
          <fieldset :disabled="!!operation||unavailable" class="stack compact">
            <div>
              <div class="row spread wrap">
                <h2>回复与议价</h2>
                <button type="button" class="text" data-testid="duty-add-keyword" :disabled="form.keywords.length>=20"
                  @click="form.keywords.push({word:'',reply:''})"><Plus/>添加关键词</button>
              </div>
              <small>规格关键词优先于通用关键词。每个规格最多 20 条，回复留空则静默。</small>
              <small>回复和兜底仅填公开说明，请勿填写联系方式、价格、交易或交付承诺。</small>
            </div>
            <div class="keywords">
              <div v-for="(k,i) in form.keywords" :key="i" class="keyword">
                <input v-model="k.word" :data-testid="'duty-word-'+i" maxlength="40" :aria-label="'关键词 '+(i+1)" placeholder="关键词，最多 40 字">
                <textarea rows="1" v-model="k.reply" :data-testid="'duty-reply-'+i" maxlength="500" :aria-label="'关键词回复 '+(i+1)" placeholder="回复，最多 500 字"/>
                <button class="icon" type="button" :aria-label="'删除关键词 '+(i+1)" @click="form.keywords.splice(i,1)"><Trash2/></button>
              </div>
            </div>
            <label>本机 AI 语义匹配
              <input data-testid="duty-model" v-model="form.model" maxlength="80" spellcheck="false" placeholder="填写模型名启用，例如 qwen3:8b，留空关闭">
              <small>仅当普通咨询未命中时，将问题和关键词发送给本机 127.0.0.1:11434 的兼容模型。只从已有话术中选择，失败时沿用原规则。</small>
            </label>
            <label>首次兜底回复
              <textarea rows="2" v-model="form.welcome" data-testid="duty-welcome" maxlength="500" placeholder="未匹配时只回复一次，最多 500 字，留空转人工"/>
            </label>
            <label>每轮每件再减（元）
              <input v-model="form.steps" data-testid="duty-steps" placeholder="例如 1, 0.5, 0.5">
              <small>最多 6 轮，逗号分隔。填 1,2 表示第一轮减 1 元，第二轮再减 2 元。</small>
            </label>
            <h3>接入与交付</h3>
            <label>接入规格代号
              <input data-testid="duty-sku" maxlength="48" v-model="form.sku" :aria-invalid="!skuValid" spellcheck="false" placeholder="仅试聊可留空">
              <small>同一档案内不能重复，启用任一开关前填写。限 1–48 位英文、数字、短横线或下划线。</small>
            </label>
            <div class="row wrap toggles">
              <label class="check"><input type="checkbox" data-testid="duty-enabled" v-model="form.enabled" :disabled="!data.ready&&!form.enabled">自动回复</label>
              <label class="check"><input type="checkbox" data-testid="duty-auto-delivery" v-model="form.auto_delivery" :disabled="(!data.delivery_ready||!deliverable)&&!form.auto_delivery">自动交付</label>
            </div>
            <small v-if="!deliverable">旧版自动交付只支持数字资料和卡密券码。其他交付方式请使用上方「订单改价与分件交付」。</small>
            <template v-else>
              <label v-if="kind==='text'">交付文字 · {{rule?.has_text?'已保存':'未设置'}}
                <textarea v-model="content" data-testid="duty-delivery-text" rows="2" spellcheck="false" maxlength="500" placeholder="最多 500 字，留空保留原文"/>
              </label>
              <label v-else>追加卡密 · 当前可用 {{rule?.available??0}} 条
                <textarea v-model="content" data-testid="duty-codes" rows="3" spellcheck="false" placeholder="每行一条，每条最多 120 字，一次最多 200 条"/>
              </label>
              <small>交付资料明文保存在本机数据目录，保存后不回显。请勿填写个人信息。已有资料时更换商品、规格或代号请另建规格。</small>
              <small v-if="content">切换到个人卖家助手时，未保存的交付资料将清空。</small>
            </template>
            <div class="row wrap spread">
              <small>{{dirty?'有未保存的更改':rule?'已保存 · 第 '+rule.revision+' 版':'尚未保存规则'}}</small>
              <button class="btn primary" data-testid="duty-save">{{operation==='save'?'保存中…':'保存值守规则'}}</button>
            </div>
          </fieldset>
          <div v-if="feedback" role="alert" class="warning" data-testid="duty-error">{{feedback}}</div>
        </form>

        <div class="stack compact">
          <section class="card trial">
            <div class="section-title">
              <div><h2 class="row"><MessageSquareText/>本地试聊</h2><small>使用当前规格表单和已生效的通用关键词，不会外发。</small></div>
              <button class="text" :disabled="!!operation" data-testid="duty-reset" @click="clearHistory();question=''"><RotateCcw/>重置</button>
            </div>
            <div ref="log" class="transcript" role="log" aria-label="试聊记录" data-testid="duty-history">
              <div class="empty" v-if="!history.length">
                <MessageSquareText/>试试问「可以优惠吗？」
                <small>可连续试聊 20 轮，调整回复、让价或数量会重置。</small>
              </div>
              <div v-for="({question:text,result},index) in history" :key="index" class="turn" :data-testid="index===history.length-1?'duty-result':undefined">
                <p class="buyer">{{text}}</p>
                <small>{{actionLabel[result.action]}} · {{result.intent}}<template v-if="result.total!=null"> · {{money(result.total)}}</template></small>
                <p class="answer" :class="{alert:result.action==='handoff'}">{{result.reply||result.reason||actionLabel[result.action]}}</p>
                <small v-if="result.reply&&result.reason">{{result.reason}}</small>
              </div>
            </div>
            <form class="stack compact compose" autocomplete="off" @submit.prevent="send">
              <div class="row wrap spread">
                <label class="check">数量<input type="number" min="1" max="100" data-testid="duty-qty" v-model.number="qty" :disabled="!!operation||unavailable"></label>
                <small v-if="last" data-testid="duty-summary">已议价 {{last.history.rounds}} 轮<template v-if="last.history.total!=null"> · 最近报价 {{money(last.history.total)}}</template>{{last.history.welcome_sent?' · 已兜底':''}}</small>
              </div>
              <textarea ref="input" aria-label="试聊消息" rows="2" v-model="question" maxlength="500" spellcheck="false" data-testid="duty-input"
                placeholder="输入脱敏的买家问题，最多 500 字" :disabled="!!operation||unavailable||ended"
                @keydown.enter.exact="e=>{if(!e.isComposing){e.preventDefault();send()}}"/>
              <small role="alert" class="warning" v-if="ended">{{last?.action==='handoff'?'本轮已转人工':'已达 20 轮'}}，请重置后试聊。</small>
              <small role="alert" class="warning" v-else-if="sensitive">请去掉凭据、联系方式或链接后再试聊。</small>
              <small role="alert" class="warning" v-else-if="trialError">{{trialError}}</small>
              <div class="row spread">
                <small>{{history.length}} / 20 轮</small>
                <button class="btn primary" :disabled="!canSend" data-testid="duty-send"><Send/>{{operation==='preview'?'试聊中…':'发送试聊'}}</button>
              </div>
            </form>
          </section>
          <section class="card" data-testid="duty-sessions">
            <div class="section-title"><h2 class="row"><Headset/>接入会话</h2><small>当前档案</small></div>
            <div class="events">
              <div class="list-item wrap" v-for="session in data.sessions" :key="session.id">
                <div class="fill">
                  <b>{{description(session.product_id)}}</b>
                  <small>尾号 {{session.id.slice(-6)}} · {{session.turns}} 轮 · {{session.human?'人工接管':'自动'}}{{session.pending?' · 待回执':''}}</small>
                  <small v-if="session.reason">{{session.reason}}</small>
                </div>
                <button :data-testid="session.human?'duty-resume':'duty-handoff'" class="btn"
                  :disabled="!!operation||!!blocked||!!loadError||session.human&&session.pending" @click="handoff(session)">{{session.human?'恢复值守':'接管'}}</button>
              </div>
              <p v-if="!data.sessions.length">暂无接入会话，本地试聊不会记入。</p>
            </div>
          </section>
          <section class="card" data-testid="duty-deliveries">
            <div class="section-title"><h2 class="row"><PackageCheck/>最近交付</h2><small>当前档案</small></div>
            <div class="events">
              <div class="list-item wrap" v-for="delivery in data.deliveries" :key="delivery.id">
                <div class="fill"><b>{{description(delivery.product_id)}}</b>
                  <small>尾号 {{delivery.id.slice(-6)}} · 数量 {{delivery.qty}}</small>
                  <small v-if="delivery.reason">{{delivery.reason}}</small>
                </div>
                <span class="chip" :class="delivery.status==='sent'?'mint':delivery.status==='failed'?'red':'amber'">{{deliveryStates[delivery.status]}}</span>
              </div>
              <p v-if="!data.deliveries.length">暂无交付记录。</p>
            </div>
          </section>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.top{padding:16px 20px;background:linear-gradient(110deg,#effaf5,#fff);border-color:#c9e9dc}
.top p,.trial small,.facts small{margin-top:3px}
.top details{margin-top:10px;font-size:13px}
.top summary{cursor:pointer;color:var(--brand)}
.top details small{margin-top:8px}
.links{display:flex;align-items:center;flex-wrap:wrap;gap:10px 26px;margin-top:12px}
.links>div{display:flex;flex-wrap:wrap;align-items:center;gap:6px;min-width:0}
.links code{font-size:12px;color:#486765}
.shared summary{padding:14px 20px;cursor:pointer;color:var(--ink);font-size:15px;overflow-wrap:anywhere}
.shared summary .chip{margin-left:8px;vertical-align:middle}
.shared summary small{display:inline;margin-left:12px}
.shared form{padding:0 20px 18px}
.shared small.fill{flex-basis:220px}
.pick{align-items:end;gap:12px 20px}
.pick .fill{max-width:475px;flex-basis:220px}
.facts,.pick button{padding-bottom:5px}
.shortcut{display:none}
.columns{display:grid;grid-template-columns:minmax(0,1.12fr) minmax(0,1fr);gap:16px;align-items:start}
.duty h2{font-size:16px;gap:8px}
.duty h2 svg{color:var(--brand)}
.duty textarea{min-height:62px}
.keywords{display:grid;gap:8px}
.keywords:empty{display:none}
.keyword{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.7fr) 34px;gap:7px;align-items:start}
.keyword textarea{min-height:39px}
.toggles{gap:15px 26px}
.toggles label:has(:disabled){color:var(--sub)}
.trial .section-title,.compose{padding:15px 18px}
.transcript{background:#f5f9fa;padding:15px;max-height:340px;min-height:175px;overflow:auto}
.transcript .empty{min-height:146px;padding:12px}
.turn{display:flex;align-items:flex-start;flex-direction:column;gap:4px}
.turn+.turn{margin-top:16px}
.turn p{padding:9px 13px;white-space:pre-wrap;line-height:1.6;max-width:94%}
.buyer{align-self:flex-end;background:var(--brand);color:white;border-radius:12px 3px 12px 12px}
.answer{background:white;color:var(--ink);border-radius:3px 12px 12px 12px;border:1px solid var(--line)}
.answer.alert{background:#fff4dc;color:#8f5409}
.compose input{width:74px}
.events{max-height:320px;overflow:auto}
.events>p{padding:16px 20px;font-size:13px}
.events .fill{flex-basis:150px}
@media(max-width:940px){
  .columns{grid-template-columns:minmax(0,1fr)}
  .shortcut{display:inline-flex}
  .pick .fill{max-width:100%}
}
@media(max-width:540px){
  .pick .fill{flex-basis:100%}
  .shared summary{padding:14px}
  .shared summary small{display:block;margin:5px 0 0}
  .shared form{padding:0 14px 14px}
  .top,.trial .section-title,.compose{padding:14px}
  .keyword{grid-template-columns:minmax(0,1fr) 34px}
  .keyword textarea{grid-column:1/-1;grid-row:2;min-height:56px}
  .keyword+.keyword{border-top:1px solid var(--line);padding-top:11px;margin-top:4px}
}
</style>
