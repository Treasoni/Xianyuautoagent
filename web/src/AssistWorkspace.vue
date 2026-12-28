<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref,shallowRef,watch} from 'vue'
import {ArrowRight,ArrowUpRight,BookOpenCheck,LockKeyhole,MessageSquareText,PauseCircle,PlayCircle,Plus,Store,Trash2} from 'lucide-vue-next'
import Assistant from './Assistant.vue'
import PersonalLogin from './PersonalLogin.vue'
import {autoReplies,returnToLive} from './live'
import DutyPanel from './DutyPanel.vue'
import ShopWizard from './ShopWizard.vue'
import ReadonlyPanel from './ReadonlyPanel.vue'
import type {Account,Channel,Review,Workspace} from './assist'
import {activeAccount,ask,error,go,request,state,success,timestamp,useTask} from './store'

const props=defineProps<{access:boolean;review:boolean}>()
const channels:Record<Channel,string>={local:'仅在本地使用',official:'闲鱼开放平台',partner:'授权服务商'}
const labels:Record<Review,string>={pending:'待核实',requested:'已申请',unavailable:'暂不支持',documented:'已取得材料'}
const data=shallowRef<Workspace>(), failed=ref(false)
const account=computed(()=>data.value?.accounts.find(a=>a.id===activeAccount.value?.id))
const adding=ref(false), alias=ref('我的小店'), route=ref<Channel>('local')
const edit=ref<Account>(), {busy,run}=useTask()
const stale=computed(()=>edit.value?.version!==account.value?.version)
const paused=computed(()=>!!(data.value?.paused||state.value.paused||state.value.frozen))
const products=computed(()=>data.value?.products.filter(p=>p.account_id===account.value?.id)||[])
const duty=ref(false), visitedDuty=ref(false)
const dutyPanel=ref<InstanceType<typeof DutyPanel>>()
async function settings(id:string){
  duty.value=visitedDuty.value=true
  await nextTick()
  await dutyPanel.value?.chooseProduct(id)
}
watch([()=>account.value?.id,()=>props.access,()=>props.review],()=>{
  duty.value=visitedDuty.value=false
})
let seq=0
let mounted=true
function reset(){edit.value=account.value?{...account.value,checks:{...account.value.checks}}:undefined}
function select(item?:Account){
  activeAccount.value=item
  adding.value=false
  reset()
}
watch([returnToLive,data,()=>props.access,()=>props.review],()=>{
  if(!returnToLive.value||!data.value||props.access||props.review)return
  const item=data.value.accounts.find(a=>a.id===returnToLive.value)
  returnToLive.value=''
  if(!item)return
  select(item)
  duty.value=false
  nextTick(()=>document.getElementById('personal-login')?.scrollIntoView({block:'start'}))
})
async function load(){
  const n=++seq
  try{
    const result=await request<Workspace>('/assist')
    if(!mounted||n!==seq)return
    failed.value=false
    data.value=result
    for(const id of autoReplies.keys()){
      const account=result.accounts.find(a=>a.id===id)
      if(!account||account.channel!=='local'||account.blocked||account.expired)autoReplies.delete(id)
    }
    const item=result.accounts.find(a=>a.id===activeAccount.value?.id)
    if(!item||!edit.value)select(item??result.accounts[0])
    else activeAccount.value=item
  }catch(e){
    if(mounted&&n===seq){failed.value=true;error(e)}
  }
}
onMounted(load)
onBeforeUnmount(()=>{mounted=false})
watch([()=>state.value.serial,()=>state.value.paused,()=>Math.floor((timestamp.value+8*3600000)/86400000)],load)
watch([()=>props.access,()=>props.review],()=>{
  adding.value=false
  route.value='local'
  reset()
})
function add(){
  alias.value=''
  route.value='local'
  adding.value=true
}
function create(){
  run(async()=>{
    const item=await request<Account>('/assist/accounts',{name:alias.value,channel:route.value})
    if(!mounted)return
    activeAccount.value=item
    await load()
    select(data.value?.accounts.find(a=>a.id===item.id)??item)
    success('已创建本地档案')
  })
}
function save(){
  run(async()=>{
    if(!edit.value||!account.value||stale.value)return
    const {id,version,name,expires,channel,checks,scope,edition,reference}=edit.value
    const item=await request<Account>('/assist/accounts',{id,version,name,expires,channel,checks,scope,edition,reference})
    if(!mounted)return
    edit.value={...item,checks:{...item.checks}}
    await load()
    success('已保存本地记录，查询授权需另行核验')
  })
}
function changeChannel(event:Event){
  const record=edit.value
  if(!record)return
  const select=event.target as HTMLSelectElement
  const value=select.value as Channel
  select.value=record.channel
  run(async()=>{
    if((record.expires||record.scope||record.edition||record.reference||Object.values(record.checks).some(v=>v!=='pending'))&&
       !await ask('切换后会清空当前表单的核验记录、材料信息和有效期，保存后生效。','切换接入渠道','继续切换'))return
    record.channel=value
    record.scope=record.edition=record.reference=''
    record.expires=''
    for(const key in record.checks)record.checks[key]='pending'
  })
}
function manage(remove=false){
  run(async()=>{
    const item=account.value
    if(!item)return
    const {id,version,blocked,name}=item
    if(remove&&!await ask('将解除「'+name+'」的账号关联，并删除本地核验记录、'+products.value.length+' 个商品规格及值守规则和未用卡密。无法恢复。保留已分配卡密和订单的防重摘要。','删除本地档案','删除档案'))return
    if(!remove&&blocked&&!await ask('请先确认「'+name+'」的异常已经处理。恢复后如需登录闲鱼网页，请重新扫码。','恢复店铺','确认恢复'))return
    await request('/assist/accounts/'+id+(remove?'/remove':'/risk'),remove?{version}:{version,blocked:!blocked})
    await load()
    reset()
    success(remove?'档案已删除':blocked?'已解除店铺暂停':'已暂停该店铺')
  })
}
</script>

<template>
  <div class="stack">
    <div class="heading">
      <h1>{{review?'只读核对':access?'店铺接入':'辅助客服'}}</h1>
      <div class="row wrap">
      <button class="text" v-if="!review" data-testid="assist-review" @click="go('readonly')">只读核对<ArrowRight/></button>
      <button class="text" data-testid="assist-switch" @click="go(access?'assist':'access')">
        <MessageSquareText v-if="access"/><BookOpenCheck v-else/>{{access?'去生成建议':'管理接入'}}<ArrowRight/>
      </button>
      </div>
    </div>
    <div v-if="failed" class="warning">加载档案失败，操作已暂停。<button class="text" @click="load">重新加载</button></div>
    <p v-else-if="!data">正在读取本地档案…</p>
    <template v-else>
      <section v-if="!account||adding" class="card welcome">
        <div class="intro stack">
          <span class="tile"><Store/></span>
          <div>
            <h2>{{account?'添加另一家店铺':'先给店铺起个别名'}}</h2>
            <p>{{review?'先创建本地档案并添加一个商品规格，再对照闲鱼 App 的订单金额和售后状态。':access?'按店铺记录申请进度，逐项核实渠道能做什么。':'个人卖家建档后可以扫码登录闲鱼官网。也可以直接用商品模板试算报价、生成回复和预演发货。'}}</p>
          </div>
          <a href="https://www.goofish.com/im" target="_blank" rel="noopener noreferrer">打开闲鱼消息 <ArrowUpRight/></a>
        </div>
        <form class="stack compact" @submit.prevent="create">
          <label>店铺别名<input data-testid="profile-name" v-model.trim="alias" required maxlength="40" autocomplete="off" placeholder="例如 书房小铺"></label>
          <label>计划使用的渠道<select v-model="route" data-testid="profile-channel"><option v-for="(label,key) in channels" :key="key" :value="key">{{label}}</option></select></label>
          <small>个人账号保留「仅在本地使用」，建档后可在个人卖家助手选择扫码登录。请勿填写手机号、密码、Cookie 或密钥。</small>
          <div class="row wrap">
            <button class="btn primary" :disabled="busy||!alias" data-testid="profile-create">创建本地档案<ArrowRight/></button>
            <button type="button" class="text" v-if="account" @click="adding=false">取消</button>
          </div>
        </form>
      </section>
      <template v-else>
        <section class="row wrap spread card padded">
          <div class="row wrap shop-row">
            <Store/>
            <select :value="account.id" :disabled="busy" data-testid="profile-select" aria-label="当前本地档案"
              @change="select(data.accounts.find(a=>a.id===($event.target as HTMLSelectElement).value))">
              <option v-for="a in data.accounts" :key="a.id" :value="a.id">{{a.name}}</option>
            </select>
            <button class="text" :disabled="busy" @click="add" data-testid="profile-add"><Plus/>新建档案</button>
          </div>
          <div class="row wrap">
            <span class="chip" :class="account.blocked||account.expired?'red':'muted'">{{account.blocked?'店铺已暂停':account.expired?'记录已到期':account.channel==='local'?'本地档案':channels[account.channel]}}</span>
            <button class="btn" :disabled="busy" @click="manage()" data-testid="profile-risk">
              <PlayCircle v-if="account.blocked"/><PauseCircle v-else/>{{account.blocked?'恢复店铺':'暂停店铺'}}
            </button>
          </div>
        </section>
        <p v-if="account.expired" class="warning">有效期已过，建议和预演已停用。请重新核实授权材料并更新接入记录。</p>
        <p v-else-if="account.renew_soon" class="warning">当前记录将于 {{account.expires}} 到期，请及时确认续期情况。</p>
        <ReadonlyPanel v-if="review" :key="'review-'+account.id" :account="account" :products="products" :paused="paused"/>
        <template v-else-if="!access">
          <div class="tabs" role="group" aria-label="辅助客服模式">
            <button :class="{chosen:!duty}" :aria-pressed="!duty" data-testid="duty-back" @click="duty=false">个人卖家助手</button>
            <button :class="{chosen:duty}" :aria-pressed="duty" data-testid="duty-open" @click="duty=visitedDuty=true">自动值守</button>
          </div>
          <PersonalLogin v-if="!duty&&account.channel==='local'" :key="'login-'+account.id" :account="account" :paused="paused"
            :products="products" @settings="settings"/>
          <Assistant v-show="!duty" :key="account.id" :account="account" :products="products" :paused="paused" @refresh="load"/>
          <DutyPanel ref="dutyPanel" v-if="visitedDuty" v-show="duty" :key="'duty-'+account.id" :active="duty" :account="account"
            :products="products" :paused="paused" @edit="duty=false"/>
        </template>
        <div class="access" v-else-if="edit">
          <form class="stack compact card padded" @submit.prevent="save">
            <div class="heading"><h2>核验记录</h2><span class="chip muted"><LockKeyhole/>平台写入关闭</span></div>
            <div class="fields">
              <label>店铺别名<input v-model.trim="edit.name" required maxlength="40" autocomplete="off"></label>
              <label>计划使用的渠道<select :value="edit.channel" :disabled="busy" data-testid="access-channel" @change="changeChannel"><option v-for="(label,key) in channels" :key="key" :value="key">{{label}}</option></select></label>
              <label>有效期至（可留空）<input type="date" v-model="edit.expires" max="9999-12-31" data-testid="access-date"></label>
            </div>
            <details class="materials">
              <summary>补充材料信息（选填）</summary>
              <div class="fields">
                <label>适用类目与范围<input v-model.trim="edit.scope" maxlength="80" placeholder="例如 家居收纳"></label>
                <label>文档版本<input v-model.trim="edit.edition" maxlength="24" placeholder="例如 v1.2"></label>
                <label>自编材料代号<input v-model.trim="edit.reference" maxlength="24" placeholder="例如 记录-A1"></label>
              </div>
              <small>只填脱敏摘要和自编代号。请勿填写文件路径、链接、密钥或个人信息。</small>
            </details>
            <p class="hint">以下为手动记录。服务商授权需在「只读核对」单独核验。保存记录不会授权自动收发消息、改价或发货。</p>
            <div class="checks">
              <label v-for="c in data.capabilities" :key="c.key">
                <span class="fill"><b>{{c.label}}</b><small>{{c.reason}}</small></span>
                <select v-model="edit.checks[c.key]" :data-testid="'check-'+c.key" :aria-label="c.label+'核验进度'">
                  <option v-for="(label,key) in labels" :key="key" :value="key">{{label}}</option>
                </select>
              </label>
            </div>
            <div v-if="stale" class="warning">记录已有变更。<button type="button" class="text" @click="reset">载入最新记录</button></div>
            <div class="row wrap spread">
              <button class="btn primary" :disabled="busy||stale||!edit.name" data-testid="access-save">保存核验记录</button>
              <button type="button" class="text remove" :disabled="busy" @click="manage(true)" data-testid="profile-remove"><Trash2/>删除档案</button>
            </div>
          </form>
          <ShopWizard :key="account.id" :account="account" :paused="paused"/>
        </div>
      </template>
    </template>
  </div>
</template>

<style scoped>
.welcome{display:grid;grid-template-columns:1fr 1fr;max-width:940px;overflow:hidden}
.welcome>*,.intro{min-width:0;padding:clamp(22px,4vw,48px);justify-content:center}
.intro{background:var(--deep);color:white}
.intro .tile{color:var(--deep);background:var(--lime);width:46px;height:46px}
.intro h2{font-size:23px}.intro p{margin-top:12px;color:#d3eee6}
.intro a{display:flex;align-items:center;color:var(--lime);gap:6px}
.shop-row select{width:clamp(140px,25vw,300px);max-width:100%}
.access{display:grid;grid-template-columns:minmax(0,1fr) minmax(235px,29%);align-items:start;gap:18px}
.fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(155px,100%),1fr));gap:12px}
.checks label{flex-direction:row;align-items:center;gap:14px;padding:12px 0;border-bottom:1px solid var(--line)}
.checks select{flex:none}.checks small{margin-top:3px}
summary{cursor:pointer;color:var(--brand)}
details p{margin-top:10px}
.materials[open]>*+*{margin-top:12px}
.remove{color:#ac3536}
@media(max-width:880px){.welcome,.access{grid-template-columns:minmax(0,1fr)}}
@media(max-width:480px){.shop-row{gap:8px}.shop-row select{flex:1}.checks label{align-items:flex-start;flex-direction:column}.checks select{width:100%}}
</style>
