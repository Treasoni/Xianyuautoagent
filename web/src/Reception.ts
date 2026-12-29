import {computed,reactive,ref,watch,type Ref} from 'vue'
import type {Product} from './assist'
import type {DutyStatus} from './duty'
import type {LiveState} from './live'
import type {Mapping} from './reconcile'
import {request} from './store'

export const receptionModes={manual:'人工处理',draft:'仅拟稿',auto:'自动回复'}
type Mode=keyof typeof receptionModes
interface Entry {
  product_id:string
  version:number
  mode:Mode
  clarify:boolean
}
interface Settings {revision:number; delay_seconds:number; entries:Entry[]}
export interface Reception extends Settings {
  enabled:boolean
  waiting:number
  oldest_seconds:number
  opened:number
  review:number
  hint:string
}
interface Row extends Entry {
  label:string
  item:string
  needsLink:boolean
  needsRule:boolean
  external:boolean
}

export function validReception(value:Reception){
  const natural=(n:number)=>Number.isSafeInteger(n)&&n>=0
  return value&&typeof value.enabled==='boolean'&&typeof value.hint==='string'&&
    [value.revision,value.waiting,value.oldest_seconds,value.opened,value.review,value.delay_seconds].every(natural)&&
    value.delay_seconds<=30&&Array.isArray(value.entries)&&value.entries.every(row=>row&&
      typeof row.product_id==='string'&&!!row.product_id&&natural(row.version)&&Object.hasOwn(receptionModes,row.mode)&&
      typeof row.clarify==='boolean')&&new Set(value.entries.map(row=>row.product_id)).size===value.entries.length&&
    (!value.enabled||value.entries.some(row=>row.mode!=='manual'))
}

// The editor belongs to the login window, independently of the selected conversation.
export function useReception(account:()=>string,items:Ref<Product[]>,state:Ref<LiveState|undefined>){
  const status=computed(()=>state.value?.reception)
  const editing=ref(false),loading=ref(false),error=ref(''),delay=ref('8')
  const rows=ref<Row[]>([])
  let version=-1,source='',generation=0
  let timer:ReturnType<typeof setTimeout>|undefined
  const hasSlot=computed(()=>!!state.value?.slots?.some(s=>s.opened&&s.status==='idle'&&
    !state.value?.discovery?.picked_seconds[s.slot-1]))
  const validDelay=computed(()=>/^(?:[0-9]|[12][0-9]|30)$/.test(delay.value))
  const selected=computed(()=>rows.value.filter(row=>row.mode!=='manual'))
  const payload=computed<Settings|undefined>(()=>{
    if(!editing.value||loading.value||error.value||!validDelay.value||version!==status.value?.revision||
      !selected.value.length||selected.value.length>500||
      selected.value.some(row=>row.needsLink||row.needsRule||row.external&&row.mode==='auto'))return
    return {revision:version,delay_seconds:+delay.value,entries:selected.value.map(row=>({
      product_id:row.product_id,version:row.version,mode:row.mode,clarify:row.mode==='auto'&&row.clarify
    }))}
  })
  const incomplete=computed(()=>rows.value.some(row=>row.mode==='auto'&&row.clarify&&
    rows.value.some(other=>other.item===row.item&&(other.mode!=='auto'||!other.clarify))))

  function close(){
    generation++
    clearTimeout(timer)
    source=''
    version=-1
    editing.value=loading.value=false
    rows.value=[]
    error.value=''
    delay.value='8'
  }
  watch(()=>status.value?.revision,n=>{
    if(editing.value&&n!==undefined&&n!==version)close()
  },{flush:'sync'})
  watch(()=>items.value.map(p=>p.id+':'+p.version).join(','),close,{flush:'sync'})

  async function read(){
    const key=account()
    const timeout=new Promise<never>((_,reject)=>{timer=setTimeout(reject,8000)})
    const [links,duty]=await Promise.race([Promise.all([
      request<Mapping[]>('/readonly/'+key+'/mappings'),request<DutyStatus>('/duty/'+key)
    ]),timeout])
    // A changed listing or rule invalidates the whole confirmation, including sibling variants.
    const stamp=JSON.stringify([links,duty.rules.map(r=>[r.product_id,r.revision,r.stale,r.enabled]),
      duty.shared?.revision,duty.shared?.stale])
    return {links,duty,stamp}
  }
  async function open(){
    const saved=status.value
    if(!saved)return
    close()
    const n=generation
    version=saved.revision
    editing.value=loading.value=true
    delay.value=saved.enabled?String(saved.delay_seconds):'8'
    try{
      const {links,duty,stamp}=await read()
      if(n!==generation)return
      source=stamp
      rows.value=items.value.map(p=>{
        const link=links.find(l=>l.product_id===p.id)
        const rule=duty.rules.find(r=>r.product_id===p.id)
        const needsLink=!link?.provider_item||link.version!==p.version
        const needsRule=!rule||rule.stale
        const active=saved.enabled&&!needsLink&&!needsRule
          ?saved.entries.find(e=>e.product_id===p.id&&e.version===p.version):undefined
        const mode=active?.mode==='auto'&&rule?.enabled?'manual':active?.mode??'manual'
        return {product_id:p.id,version:p.version,label:p.name+' · '+p.variant,item:link?.provider_item??'',
          needsLink,needsRule,external:!!rule?.enabled,mode,clarify:mode==='auto'&&!!active?.clarify}
      })
    }catch{
      if(n===generation)error.value='商品关联或值守规则读取失败，请重新读取。'
    }finally{
      if(n===generation){clearTimeout(timer);loading.value=false}
    }
  }
  async function recheck(){
    const n=generation
    try{
      const {stamp}=await read()
      if(n!==generation)return false
      if(stamp===source)return true
      error.value='商品关联或规则已变化，请重新读取后确认。'
    }catch{
      if(n===generation)error.value='无法确认商品关联和规则，请重新读取。'
    }finally{if(n===generation)clearTimeout(timer)}
    return false
  }
  function confirmation(){
    const labels=selected.value.map(row=>row.label+' · '+receptionModes[row.mode]+
      (row.mode==='auto'&&row.clarify?' · 允许追问':''))
    const send=selected.value.some(row=>row.mode==='auto')
      ?'自动回复会向真实买家发送消息，无需逐条确认。发送延迟 '+delay.value+' 秒。'
      :'此次接待只生成建议，发送需另行确认。'
    const clarify=selected.value.some(r=>r.mode==='auto'&&r.clarify)
      ?'同一商品所有规格都允许自动回复并勾选追问时，规格不明才会自动追问一次。':''
    return [(status.value?.enabled?'更新后，已有接待会话转人工。':'')+
      '会自动打开近期新收到且未读标记明确的咨询，消息可能变为已读。默认按 1 件核对，未配置的规格交给人工。',
      send+clarify, ...labels].join('\n')
  }
  return reactive({status,editing,loading,error,delay,validDelay,rows,selected,payload,hasSlot,incomplete,
    open,close,recheck,confirmation})
}

export type ReceptionForm=ReturnType<typeof useReception>
