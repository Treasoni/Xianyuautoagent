<script setup lang="ts">
import {computed,ref,onBeforeUnmount,watch} from 'vue'
import {ArrowUpRight, MessagesSquare, Link2, PanelRightOpen} from 'lucide-vue-next'
import {itemId,type Mapping} from './reconcile'
import type {Account,Product} from './assist'
import {privateInquiry} from './advice'
import {request} from './store'

const props=defineProps<{account:Account;products:Product[];disabled:boolean;selected:string}>()
const emit=defineEmits<{pick:[id:string];question:[text:string]}>()
const open=ref(false), text=ref(''), notice=ref(''), matches=ref<Product[]>([])
const selected=computed(()=>props.products.find(p=>p.id===props.selected))
let sequence=0
function clear(){
  sequence++
  text.value=notice.value=''
  matches.value=[]
}
watch([()=>props.account.id,()=>props.account.version,()=>props.selected,()=>selected.value?.version,()=>props.disabled],clear,{flush:'sync'})
onBeforeUnmount(clear)
function edit(){
  sequence++
  notice.value=''
  matches.value=[]
}
function drop(e:DragEvent){
  if(props.disabled)return
  const message=e.dataTransfer?.getData('text/plain')||''
  edit()
  if(!message||message.length>4096){text.value=''; notice.value='只接收单条文字或商品链接。'; return}
  text.value=message
}
function choose(p:Product){
  if(props.disabled||!props.products.some(current=>current.id===p.id&&current.version===p.version))return
  emit('pick',p.id)
  clear()
  open.value=false
}
async function apply(){
  if(props.disabled||!selected.value)return
  const raw=text.value.trim()
  if(!raw)return
  edit()
  if(/^https?:/i.test(raw)){
    const n=sequence
    try{
      const id=itemId(raw)
      text.value=''
      const links=await request<Mapping[]>('/readonly/'+props.account.id+'/mappings')
      if(n!==sequence)return
      matches.value=props.products.filter(p=>p.account_id===props.account.id&&links.some(link=>
        link.provider_item===id&&link.product_id===p.id&&link.version===p.version))
      notice.value=matches.value.length?'请选择对应规格。切换规格会清空当前会话。':'未找到有效关联。请先到「只读核对」保存或更新商品关联。'
    }catch(e){if(n===sequence){text.value='';notice.value=e instanceof Error?e.message:'暂时无法匹配，请重试。'}}
    return
  }
  if(raw.length>500||privateInquiry(raw)||/^\d+$/.test(raw)){
    notice.value='只带入 500 字内的咨询。请去掉号码、姓名、地址、凭据与链接。'
    return
  }
  emit('question',raw)
  clear()
  open.value=false
}
function smallWindow(){
  window.open(location.origin+'/#assist','_blank','popup,width=480,height=840,noopener,noreferrer')
}
</script>
<template>
  <div class="bridge card" data-testid="personal-bridge">
    <div class="row wrap spread">
      <div class="row">
        <span class="tile mint"><MessagesSquare/></span>
        <div><h2>个人闲鱼</h2><small>在已登录的浏览器里查看消息，自己确认发送</small></div>
      </div>
      <div class="row wrap">
        <a class="btn" href="https://www.goofish.com/im" data-testid="personal-inbox" target="_blank" rel="noopener noreferrer">打开闲鱼消息<ArrowUpRight/></a>
        <button class="btn primary" v-if="selected" data-testid="personal-open" :disabled="disabled" :aria-expanded="open" @click="open=!open;clear()">{{open?'收起':'带入咨询或商品'}}</button>
        <button class="text mini" @click="smallWindow"><PanelRightOpen/>开小窗</button>
      </div>
    </div>
    <form v-if="open&&selected" class="stack compact" @submit.prevent="apply">
      <label>粘贴或拖入一条已脱敏的买家咨询，也可以用商品链接查找规格
        <textarea rows="2" autocomplete="off" spellcheck="false" :disabled="disabled" @drop.prevent="drop" @input="edit"
          v-model="text" maxlength="4096" data-testid="personal-text" placeholder="例如 92 包邮行吗？"/>
      </label>
      <div class="row wrap spread">
        <small>仅用于当前档案。换买家前先结束上次会话。</small>
        <button class="btn" :disabled="disabled||!text.trim()" data-testid="personal-use">{{/^https?:/i.test(text.trim())?'查找规格':'带入回复草稿'}}</button>
      </div>
      <p v-if="notice" role="status" class="hint" data-testid="personal-notice">{{notice}}</p>
      <div v-if="matches.length" class="row wrap">
        <button type="button" v-for="p in matches" :key="p.id" class="btn match" data-testid="personal-pick" @click="choose(p)"><Link2/>{{p.name}} · {{p.variant}}</button>
      </div>
    </form>
    <small v-if="!selected">先在下方添加一个商品规格，再带入咨询。鱼伴不会读取你的浏览器账号。</small>
  </div>
</template>
<style scoped>
.bridge{padding:16px 20px;background:linear-gradient(100deg,#effaf5,#fff 82%);border-color:#c9e9dc}
.bridge h2{font-size:16px}
.bridge form{margin-top:14px;border-top:1px solid #d9e9e3;padding-top:14px;gap:10px}
.bridge>.row{gap:14px}
.bridge>.row>div:first-child{min-width:0}
.bridge>.row>div:last-child{gap:8px}
.bridge>small{display:block;margin-top:12px}
.match{white-space:normal;overflow-wrap:anywhere;max-width:100%}
@media(max-width:780px){.bridge{padding:14px}.mini{display:none}.bridge .btn{padding:8px 10px}}
</style>
