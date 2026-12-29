import {computed,onScopeDispose,reactive,ref,shallowRef,watch} from 'vue'
import type {Account,Product} from './assist'
import type {DutyStatus,Rule} from './duty'
import {useReception,validReception,type Reception} from './Reception'
import {ask,request} from './store'

export const liveLabels={idle:'未监听',watching:'监听拟稿中',auto:'自动回复中',human:'已转人工',lost:'监听失效'}
export const discoveryLabels={off:'未开启',waiting:'等待官网',scanning:'扫描中',ready:'发现中',retry:'正在重试'}
type Slot=1|2|3
export interface Candidate {
  id:string
  slot:Slot
  position:number
  unread:number
  age_seconds:number
  fresh:boolean
}
interface Discovery {
  enabled:boolean
  status:keyof typeof discoveryLabels
  hint:string
  age_seconds:number|null
  items:Candidate[]
  picked_seconds:number[]
}
interface Health {
  retry_seconds?:number
  cooldown_seconds?:number
}
export interface LiveSlot extends Health {
  slot:Slot
  status:keyof typeof liveLabels
  thread:string
  product_id:string
  qty:number
  busy:boolean
  opened:boolean
  received:number
  sent:number
}
export interface LiveState extends Health {
  slot?:Slot
  slots?:LiveSlot[]
  discovery?:Discovery
  reception?:Reception
  managed?:boolean
  continuous?:boolean
  uptime_seconds?:number
  heartbeat_seconds?:number
  records?:{at:number;event:string;detail:string}[]
  delay_seconds?:number
  wait_seconds?:number
  remaining_seconds?:number
  received?:number
  sent?:number
  status:keyof typeof liveLabels
  hint:string
  token:string
  rev:number
  product_id:string
  qty:number
  thread:string
  messages:{role:'buyer'|'seller'|'other';text:string}[]
  draft:string
  unread:number
  busy:boolean
  can_auto:boolean
  can_send?:boolean
}
interface Context {account:Account;products:Product[];session:string}
type Action='open'|'watch'|'auto'|'takeover'|'takeover_all'|'resume'|'stop'|'send'|'discover'|'undiscover'|'pick'
  |'reception'|'unreception'
type Target=Pick<LiveState,'token'|'rev'>
const isSafetyAction=(action:Action)=>action==='takeover'||action==='takeover_all'||action==='stop'||action==='unreception'
const newForm=()=>({selected:'',qty:'1',delay:'0',continuous:false})
const background='即使工作台登录过期，后台仍会运行。主动退出登录或断开专用窗口可停止。'
function validDiscovery(list:Discovery){
  const natural=(value:number)=>Number.isSafeInteger(value)&&value>=0
  return list&&Object.hasOwn(discoveryLabels,list.status)&&list.enabled===(list.status!=='off')&&
    Array.isArray(list.picked_seconds)&&list.picked_seconds.length===3&&list.picked_seconds.every(natural)&&
    (list.age_seconds===null||natural(list.age_seconds))&&Array.isArray(list.items)&&
    list.items.every(item=>item&&typeof item.id==='string'&&!!item.id&&[1,2,3].includes(item.slot)&&
      natural(item.position)&&item.position>0&&natural(item.unread)&&item.unread>0&&natural(item.age_seconds))&&
    new Set(list.items.map(item=>item.id)).size===list.items.length
}

// Keep only local aliases as reminders across workspace navigation. Never persist chat or credentials.
export const autoReplies=reactive(new Map<string,string>())
export const returnToLive=ref('')

export function useLiveInbox(props:Context){
  const state=shallowRef<LiveState>()
  const slot=ref<Slot>(1), slots=shallowRef<LiveSlot[]>([])
  const multi=computed(()=>slots.value.length===3)
  const opened=computed(()=>!multi.value||slots.value.some(row=>row.slot===slot.value&&row.opened))
  const forms=reactive({1:newForm(),2:newForm(),3:newForm()})
  const input=<K extends keyof ReturnType<typeof newForm>>(key:K)=>computed({
    get:()=>forms[slot.value][key],set:(value:ReturnType<typeof newForm>[K])=>{forms[slot.value][key]=value}
  })
  const selected=input('selected'),qty=input('qty'),delay=input('delay'),continuous=input('continuous')
  const rules=shallowRef<Rule[]>()
  const ruleError=ref(''), readError=ref(''), feedback=ref(''), updated=ref('')
  const pending=ref<Action>(), sending=ref<Action>()
  const target=shallowRef<Target>()
  const unresolved=reactive(new Map<Slot,Target&{automatic:boolean}>())
  const uncertain=computed(()=>unresolved.get(slot.value))
  const elapsed=ref(0)
  const countdown=computed(()=>Math.max(0,(state.value?.wait_seconds??0)-elapsed.value))
  const remaining=computed(()=>Math.max(0,(state.value?.remaining_seconds??0)-elapsed.value))
  const discovery=computed(()=>state.value?.discovery)
  const picked=computed(()=>Math.max(0,(discovery.value?.picked_seconds?.[slot.value-1]??0)-elapsed.value))
  const retrying=computed(()=>!!state.value?.retry_seconds)
  const cooling=computed(()=>!!state.value?.cooldown_seconds)
  const available=computed(()=>props.account.channel==='local'&&!props.account.blocked&&!props.account.expired&&!!props.session)
  const items=computed(()=>props.products.filter(p=>p.account_id===props.account.id))
  const reception=useReception(()=>props.account.id,items,state)
  const ruleFor=(id:string)=>rules.value?.find(rule=>rule.product_id===id)
  const setup=computed(()=>state.value?.status==='idle'||state.value?.status==='lost')
  const product=computed(()=>items.value.find(p=>p.id===(setup.value?selected.value:state.value?.product_id)))
  const rule=computed(()=>product.value&&ruleFor(product.value.id))
  const validQty=computed(()=>/^[1-9]\d?$|^100$/.test(qty.value))
  const validDelay=computed(()=>/^(?:[0-9]|[12][0-9]|30)$/.test(delay.value))
  const sessionReady=computed(()=>!retrying.value&&!cooling.value&&!uncertain.value&&!!state.value?.thread&&!!target.value&&!!product.value&&
    !state.value.busy&&!!rule.value&&!rule.value.stale&&!rule.value.enabled)
  const can=computed(()=>{
    const s=state.value
    const free=!pending.value&&!sending.value&&available.value
    const all=sending.value==='takeover_all'
    const list=discovery.value
    const receiving=!!s?.reception?.enabled
    return {
      open:free&&multi.value&&!!s,
      reception:free&&multi.value&&!!reception.payload&&(receiving||reception.hasSlot),
      unreception:receiving&&available.value&&!all&&sending.value!=='unreception',
      discover:free&&multi.value&&!receiving&&!!list&&!list.enabled&&slots.value.some(row=>row.opened),
      undiscover:free&&multi.value&&!receiving&&!!list?.enabled,
      pick:free&&multi.value&&!receiving&&s?.status==='idle'&&!!list?.enabled&&list.status==='ready'&&list.items.length>0,
      watch:free&&opened.value&&setup.value&&(!continuous.value||s?.continuous!==undefined)&&
        validQty.value&&validDelay.value&&!!product.value&&!!rule.value&&!rule.value.stale,
      send:free&&sessionReady.value&&s?.status==='watching'&&(s.can_send??s.can_auto)&&!!s.draft.trim(),
      auto:free&&sessionReady.value&&!s?.managed&&!!s?.can_auto&&(s.status==='watching'||s.status==='human'),
      resume:free&&multi.value&&!!target.value&&!uncertain.value&&!retrying.value&&s?.status==='human'&&!s.managed&&!s.busy,
      takeover_all:multi.value&&!all&&available.value&&(receiving||sending.value==='reception'||pending.value==='reception'||
        slots.value.some(row=>row.status==='watching'||row.status==='auto')||
        sending.value==='watch'||sending.value==='auto'||sending.value==='resume'||sending.value==='pick'||!!unresolved.size||
        autoReplies.has(props.account.id)||!!readError.value),
      takeover:!!target.value&&(!s||s.status==='watching'||s.status==='auto'||sending.value==='auto'||!!uncertain.value)&&
        sending.value!=='takeover'&&sending.value!=='stop'&&!all,
      stop:!!target.value&&sending.value!=='stop'&&!all
    }
  })
  let current=0, decision=0, ruleRequest=0, failures=0, legacy=false
  let poll:ReturnType<typeof setTimeout>|undefined
  let deadline:ReturnType<typeof setTimeout>|undefined
  let ruleDeadline:ReturnType<typeof setTimeout>|undefined
  let tick:ReturnType<typeof setInterval>|undefined
  function resetClock(next?:LiveState){
    clearInterval(tick)
    elapsed.value=0
    if(!next?.wait_seconds&&!next?.remaining_seconds&&!next?.continuous&&!next?.discovery?.enabled)return
    const start=Date.now()
    // Presentation only. Only the server decides if/when to send.
    tick=setInterval(()=>{elapsed.value=Math.max(0,Math.floor((Date.now()-start)/1000))},1000)
  }
  function invalidate(){
    clearTimeout(poll)
    clearTimeout(deadline)
    return ++current
  }
  function clearDetail(){
    invalidate()
    decision++
    resetClock()
    failures=0
    state.value=target.value=undefined
    pending.value=sending.value=undefined
    readError.value=feedback.value=updated.value=''
  }
  function reset(){
    clearDetail()
    reception.close()
    ruleRequest++
    clearTimeout(ruleDeadline)
    rules.value=undefined
    ruleError.value=''
    legacy=false
    slots.value=[]
    slot.value=1
    unresolved.clear()
    for(const id of [1,2,3] as const)forms[id]=newForm()
  }
  function switchSlot(id:Slot){
    if(id===slot.value||sending.value||!slots.value.some(row=>row.slot===id))return
    clearDetail()
    slot.value=id
    void refresh()
  }
  onScopeDispose(reset)
  function schedule(){
    poll=setTimeout(refresh,Math.min(1500*2**failures,12000))
  }
  function apply(next:LiveState){
    if(!next||!Object.hasOwn(liveLabels,next.status)||!Array.isArray(next.messages)||
      (next.slot??1)!==slot.value)throw new Error('无法核实会话状态。')
    if(next.discovery!==undefined&&!validDiscovery(next.discovery))throw new Error('未读会话列表异常。')
    if(next.reception!==undefined&&!validReception(next.reception))throw new Error('无法核对新客接待配置。')
    const rows=next.slots
    if(rows!==undefined){
      if(next.slot!==slot.value||!Array.isArray(rows)||rows.length!==3||
        ![1,2,3].every(id=>rows.some(row=>row.slot===id&&Object.hasOwn(liveLabels,row.status))))
        throw new Error('会话列表不完整。')
      slots.value=[...rows].sort((a,b)=>a.slot-b.slot)
      legacy=false
    }else if(multi.value)throw new Error('会话列表暂不可用。')
    else legacy=true
    failures=0
    readError.value=''
    updated.value=new Date().toLocaleTimeString('zh-CN',{hour12:false})
    state.value=next
    resetClock(next)
    target.value=next.token?{token:next.token,rev:next.rev}:undefined
    if(!setup.value){
      selected.value=next.product_id
      qty.value=String(next.qty)
      delay.value=String(next.delay_seconds??0)
      continuous.value=!!next.continuous
    }
    if(uncertain.value&&(uncertain.value.token!==next.token||uncertain.value.rev!==next.rev))unresolved.delete(slot.value)
    if(next.status==='auto'||rows?.some(row=>row.status==='auto')||
       next.reception?.enabled&&next.reception.entries.some(row=>row.mode==='auto'))autoReplies.set(props.account.id,props.account.name)
    else if(![...unresolved.values()].some(item=>item.automatic))autoReplies.delete(props.account.id)
  }
  async function loadRules(){
    if(!available.value)return
    const n=++ruleRequest
    clearTimeout(ruleDeadline)
    ruleError.value=''
    try{
      const timeout=new Promise<never>((_,reject)=>{ruleDeadline=setTimeout(reject,8000)})
      const value=await Promise.race([request<DutyStatus>('/duty/'+props.account.id),timeout])
      if(n!==ruleRequest)return
      rules.value=value.rules
      const fallback=(items.value.find(p=>{
        const saved=ruleFor(p.id)
        return saved&&!saved.stale
      })??items.value[0])?.id??''
      for(const form of Object.values(forms)){
        if(!items.value.some(p=>p.id===form.selected))form.selected=fallback
      }
    }catch{
      if(n!==ruleRequest)return
      rules.value=undefined
      ruleError.value='值守规则读取失败，请刷新后重试。'
    }finally{if(n===ruleRequest)clearTimeout(ruleDeadline)}
  }
  async function refresh(){
    if(!available.value||sending.value)return
    const n=invalidate()
    try{
      const timeout=new Promise<never>((_,reject)=>{deadline=setTimeout(reject,8000)})
      const path='/live/'+props.account.id+(legacy?'':'?slot='+slot.value)
      const next=await Promise.race([request<LiveState>(path),timeout])
      if(n===current)apply(next)
    }catch{
      if(n!==current)return
      // No old messages or send controls on stale reads. Retain only the stop/takeover token.
      state.value=undefined
      resetClock()
      if(pending.value){decision++;pending.value=undefined}
      readError.value='无法核实会话状态，正在重试。请检查官网，如需立即停发可关闭专用窗口。'
      failures++
    }finally{
      if(n===current){clearTimeout(deadline);schedule()}
    }
  }
  function reload(){
    if(sending.value)return
    void loadRules()
    void refresh()
  }
  watch([()=>props.account.id,()=>props.account.version,()=>props.session,available],()=>{reset();reload()},{flush:'sync'})
  watch(()=>items.value.map(p=>p.id+':'+p.version).join(','),()=>{
    rules.value=undefined
    void loadRules()
  })

  function verify(action:Action,s:LiveState,p:Product|undefined,candidate?:Candidate){
    if(action==='reception')return ask(
      '本次登录窗口 · 档案「'+props.account.name+'」\n'+reception.confirmation()+'\n'+background+'退出后不保留接待配置。',
      s.reception?.enabled?'更新本账号的接待范围？':'开启本账号的新客接待？',
      s.reception?.enabled?'确认更新':'确认开启接待','live-confirm')
    if(action==='discover')return ask(
      '「'+props.account.name+'」将持续检查官网已打开标签中的可见未读标记。仅显示会话位置和未读数量，不会自动打开聊天或发送消息。'+background,
      '开启新会话发现？','开启发现','live-confirm')
    if(action==='pick'&&candidate)return ask(
      '「'+props.account.name+'」 · 官网标签 '+candidate.slot+' 左侧第 '+candidate.position+' 行 · '+candidate.unread+' 条未读\n'
      +'将在会话 '+slot.value+' 的官网标签中打开，原有页面选择可能改变，消息可能变成已读。请核对买家和商品后再监听。不会自动监听或发送。',
      '打开这个未读会话？','确认打开','live-confirm')
    if(!p)return false
    const label='「'+props.account.name+'」 · 会话 '+slot.value+' · '+p.name+' · '+p.variant+' × '+(action==='watch'?qty.value:s.qty)
    const wait=action==='watch'?+delay.value:s.delay_seconds??0
    const timing=wait?'建议生成后等待 '+wait+' 秒。新消息会取消原建议，重新拟稿和计时。':'生成建议后不额外等待。'
    if(action==='watch'){
      const scope=picked.value?'在有效期内，同一买家的最后一条文字咨询也可能带入拟稿。':'仅处理开始后的新消息。'
      const mode=continuous.value?'持续监听，不设 30 分钟时限。'+background:'本轮最多监听 30 分钟。'
      return ask(label+'\n请确认已获授权，且对应官网标签正显示目标买家的会话。'+scope+
        '在本机用值守规则或指定的本地模型拟稿，不会自动发送。'+(wait?'另行开启自动回复后，'+timing:'')+'\n'+mode,
        '监听官网当前会话？','开始监听','live-confirm')
    }
    const thread='会话短码 '+s.thread+' · '+label
    if(action==='send')return ask(
      thread+'\n请在官网核对当前买家和商品。本次将真实发送以下内容。\n\n'+s.draft,
      '发送这条回复？','确认发送','live-confirm')
    return ask(
      thread+'\n请确认官网当前买家及授权范围。当前草稿会清空。仅自动回复本会话之后收到的新消息，无需逐条确认。'+timing+
        '切换工作台页面不会停发，请在离开前接管或停止。'+(s.continuous?'\n'+background:''),
      '允许自动发送真实消息？','开启自动回复','live-confirm')
  }
  async function act(action:Action,candidateId?:string){
    if(!can.value[action]||!available.value)return
    const candidate=action==='pick'&&candidateId?discovery.value?.items.find(row=>row.id===candidateId):undefined
    if(action==='pick'&&!candidate)return
    const d=++decision, safety=isSafetyAction(action), id=slot.value
    const s=state.value,p=product.value
    const setting=action==='reception'?reception.payload:action==='unreception'&&s?.reception?
      {revision:s.reception.revision,delay_seconds:0,entries:[]}:undefined
    const draft=s?.draft, ruleRevision=rule.value?.revision, includeLast=!!picked.value
    const body={session:props.session,account_version:props.account.version,
      ...(multi.value?{slot:id}:{}),
      token:target.value?.token??'',rev:target.value?.rev??0,
      ...(setting?{reception:setting}:{}),
      ...(candidate?{candidate:candidate.id}:{}),
      ...(action==='watch'&&p?{product_id:p.id,version:p.version,qty:+qty.value,
        ...(continuous.value?{continuous:true}:{}),
        ...(multi.value?{delay_seconds:+delay.value}:{})}:{})}
    feedback.value=''
    const usesRule=action==='watch'||action==='send'||action==='auto'
    if(usesRule||action==='discover'||action==='pick'||action==='reception'){
      if(!s||(usesRule&&!p))return
      pending.value=action
      const ok=await verify(action,s,p,candidate)
      if(d!==decision)return
      if(ok&&action==='reception'){
        if(setting?.revision!==reception.status?.revision||!reception.editing){
          pending.value=undefined
          feedback.value='接待配置已变化，操作已取消。请核对最新内容。'
          return
        }
        const valid=await reception.recheck()
        if(d!==decision)return
        if(!valid){
          pending.value=undefined
          feedback.value='接待配置未提交，请核对最新商品关联和规则。'
          return
        }
      }
      pending.value=undefined
      if(!ok)return
      const latest=state.value
      const item=candidate&&discovery.value?.items.find(row=>row.id===candidate.id)
      if(slot.value!==id||!can.value[action]||!latest||latest.token!==s.token||latest.rev!==s.rev||latest.thread!==s.thread||
        latest.status!==s.status||latest.draft!==draft||latest.qty!==s.qty||latest.continuous!==s.continuous||
        latest.managed!==s.managed||latest.reception?.revision!==s.reception?.revision||
        (action==='reception'&&JSON.stringify(setting)!==JSON.stringify(reception.payload))||
        (candidate&&(!item||item.slot!==candidate.slot||item.position!==candidate.position||item.unread!==candidate.unread))||
        (usesRule&&(rule.value?.revision!==ruleRevision||product.value?.id!==p?.id||
          product.value?.version!==p?.version||latest.delay_seconds!==s.delay_seconds))||
        (action==='watch'&&(body.qty!==+qty.value||(body.delay_seconds??0)!==+delay.value||
          !!body.continuous!==continuous.value||includeLast!==!!picked.value))){
        feedback.value='会话或配置已变化，操作已取消。请核对最新内容。'
        return
      }
    }
    // A takeover/stop may preempt a pending confirmation, poll or POST.
    pending.value=undefined
    const n=invalidate()
    sending.value=action
    if(action==='auto'||setting?.entries.some(row=>row.mode==='auto'))autoReplies.set(props.account.id,props.account.name)
    try{
      const limit=action==='send'?75000:safety?15000:45000
      const timeout=new Promise<never>((_,reject)=>{deadline=setTimeout(reject,limit)})
      const next=await Promise.race([request<LiveState>('/live/'+props.account.id+'/'+action,body),timeout])
      if(current===n){
        if(action==='takeover_all')unresolved.clear()
        apply(next)
        if(setting||action==='takeover_all')reception.close()
      }
    }catch(e){
      if(n!==current)return
      state.value=undefined
      resetClock()
      if(action==='auto'||action==='send')unresolved.set(id,{token:body.token,rev:body.rev,automatic:action==='auto'})
      const message=e instanceof Error&&!(e instanceof TypeError)?e.message:'操作结果未知。'
      feedback.value=message+' 请先核实官网状态，操作不会自动重试。'+(uncertain.value?'如需重新操作，请先接管或停止。':'')
    }finally{
      if(n===current){
        clearTimeout(deadline)
        sending.value=undefined
        if(state.value)schedule()
        else void refresh()
      }
    }
  }
  return {state,slot,slots,multi,opened,switchSlot,items,ruleFor,selected,product,rule,qty,validQty,delay,reception,
    continuous,discovery,picked,retrying,cooling,elapsed,
    validDelay,countdown,remaining,setup,can,pending,sending,target,ruleError,readError,feedback,updated,reload,act}
}
