import {computed,onScopeDispose,reactive,ref,shallowRef,watch} from 'vue'
import type {Account,Product} from './assist'
import type {DutyStatus,Rule} from './duty'
import {ask,request} from './store'

export const liveLabels={idle:'未监听',watching:'监听拟稿中',auto:'自动回复中',human:'已转人工',lost:'监听失效'}
export interface LiveState {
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
}
interface Context {account:Account;products:Product[];session:string}
type Action='watch'|'auto'|'takeover'|'stop'|'send'
type Target=Pick<LiveState,'token'|'rev'>
const isSafetyAction=(action:Action)=>action==='takeover'||action==='stop'

// Keep only local aliases as reminders across workspace navigation. Never persist chat or credentials.
export const autoReplies=reactive(new Map<string,string>())
export const returnToLive=ref('')

export function useLiveInbox(props:Context){
  const state=shallowRef<LiveState>()
  const rules=shallowRef<Rule[]>()
  const ruleError=ref(''), readError=ref(''), feedback=ref(''), updated=ref('')
  const selected=ref(''), qty=ref('1')
  const pending=ref<Action>(), sending=ref<Action>()
  const target=shallowRef<Target>()
  const uncertain=shallowRef<Target>()
  const available=computed(()=>props.account.channel==='local'&&!props.account.blocked&&!props.account.expired&&!!props.session)
  const items=computed(()=>props.products.filter(p=>p.account_id===props.account.id))
  const ruleFor=(id:string)=>rules.value?.find(rule=>rule.product_id===id)
  const setup=computed(()=>state.value?.status==='idle'||state.value?.status==='lost')
  const product=computed(()=>items.value.find(p=>p.id===(setup.value?selected.value:state.value?.product_id)))
  const rule=computed(()=>product.value&&ruleFor(product.value.id))
  const validQty=computed(()=>/^[1-9]\d?$|^100$/.test(qty.value))
  const sessionReady=computed(()=>!uncertain.value&&!!state.value?.thread&&!!target.value&&!!product.value&&
    state.value.can_auto&&!state.value.busy&&!!rule.value&&!rule.value.stale&&!rule.value.enabled)
  const can=computed(()=>{
    const s=state.value
    const free=!pending.value&&!sending.value&&available.value
    return {
      watch:free&&setup.value&&validQty.value&&!!product.value&&!!rule.value&&!rule.value.stale,
      send:free&&sessionReady.value&&s?.status==='watching'&&!!s.draft.trim(),
      auto:free&&sessionReady.value&&(s?.status==='watching'||s?.status==='human'),
      takeover:!!target.value&&(!s||s.status==='watching'||s.status==='auto'||sending.value==='auto'||!!uncertain.value)&&
        sending.value!=='takeover'&&sending.value!=='stop',
      stop:!!target.value&&sending.value!=='stop'
    }
  })
  let current=0, decision=0, ruleRequest=0, failures=0
  let poll:ReturnType<typeof setTimeout>|undefined
  let deadline:ReturnType<typeof setTimeout>|undefined
  let ruleDeadline:ReturnType<typeof setTimeout>|undefined
  function invalidate(){
    clearTimeout(poll)
    clearTimeout(deadline)
    return ++current
  }
  function reset(){
    invalidate()
    decision++
    ruleRequest++
    clearTimeout(ruleDeadline)
    failures=0
    state.value=target.value=uncertain.value=rules.value=undefined
    pending.value=sending.value=undefined
    ruleError.value=readError.value=feedback.value=updated.value=selected.value=''
    qty.value='1'
  }
  onScopeDispose(reset)
  function schedule(){
    poll=setTimeout(refresh,Math.min(1500*2**failures,12000))
  }
  function apply(next:LiveState){
    if(!next||!Object.hasOwn(liveLabels,next.status)||!Array.isArray(next.messages))throw new Error('无法核实会话状态。')
    failures=0
    readError.value=''
    updated.value=new Date().toLocaleTimeString('zh-CN',{hour12:false})
    state.value=next
    target.value=next.token?{token:next.token,rev:next.rev}:undefined
    if(uncertain.value&&(uncertain.value.token!==next.token||uncertain.value.rev!==next.rev))uncertain.value=undefined
    if(next.status==='auto')autoReplies.set(props.account.id,props.account.name)
    else if(!uncertain.value)autoReplies.delete(props.account.id)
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
      if(!items.value.some(p=>p.id===selected.value)){
        selected.value=(items.value.find(p=>{
          const saved=ruleFor(p.id)
          return saved&&!saved.stale
        })??items.value[0])?.id??''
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
      const next=await Promise.race([request<LiveState>('/live/'+props.account.id),timeout])
      if(n===current)apply(next)
    }catch{
      if(n!==current)return
      // No old messages or send controls on stale reads. Retain only the stop/takeover token.
      state.value=undefined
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

  function verify(action:Action,s:LiveState,p:Product){
    const label='「'+props.account.name+'」 · '+p.name+' · '+p.variant+' × '+(action==='watch'?qty.value:s.qty)
    if(action==='watch')return ask(
      label+'\n请确认已获授权，且官网专用窗口正显示目标买家的会话。仅处理开始后的新消息，在本机用值守规则或指定的本地模型拟稿，不会自动发送。',
      '监听官网当前会话？','开始监听','live-confirm')
    const thread='会话短码 '+s.thread+' · '+label
    if(action==='send')return ask(
      thread+'\n请在官网核对当前买家和商品。本次将真实发送以下内容。\n\n'+s.draft,
      '发送这条回复？','确认发送','live-confirm')
    return ask(
      thread+'\n请确认官网当前买家及授权范围。当前草稿会清空。仅自动回复本会话之后收到的新消息，无需逐条确认。切换工作台页面不会停发，请在离开前接管或停止。',
      '允许自动发送真实消息？','开启自动回复','live-confirm')
  }
  async function act(action:Action){
    if(!can.value[action]||!available.value)return
    const d=++decision, safety=isSafetyAction(action)
    const s=state.value,p=product.value
    const draft=s?.draft, ruleRevision=rule.value?.revision
    const body={session:props.session,account_version:props.account.version,
      token:target.value?.token??'',rev:target.value?.rev??0,
      ...(action==='watch'&&p?{product_id:p.id,version:p.version,qty:+qty.value}:{})}
    feedback.value=''
    if(!safety){
      if(!s||!p)return
      pending.value=action
      const ok=await verify(action,s,p)
      if(d!==decision)return
      pending.value=undefined
      if(!ok)return
      const latest=state.value
      if(!can.value[action]||!latest||latest.token!==s.token||latest.rev!==s.rev||latest.thread!==s.thread||
        latest.status!==s.status||latest.draft!==draft||latest.qty!==s.qty||rule.value?.revision!==ruleRevision||
        product.value?.id!==p.id||product.value.version!==p.version||(action==='watch'&&body.qty!==+qty.value)){
        feedback.value='会话或配置已变化，操作已取消。请核对最新内容。'
        return
      }
    }
    // A takeover/stop may preempt a pending confirmation, poll or POST.
    pending.value=undefined
    const n=invalidate()
    sending.value=action
    if(action==='auto')autoReplies.set(props.account.id,props.account.name)
    try{
      const limit=action==='send'?75000:safety?15000:45000
      const timeout=new Promise<never>((_,reject)=>{deadline=setTimeout(reject,limit)})
      const next=await Promise.race([request<LiveState>('/live/'+props.account.id+'/'+action,body),timeout])
      if(current===n)apply(next)
    }catch(e){
      if(n!==current)return
      state.value=undefined
      if(action==='auto'||action==='send')uncertain.value={token:body.token,rev:body.rev}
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
  return {state,items,ruleFor,selected,product,rule,qty,validQty,setup,can,pending,sending,target,
    ruleError,readError,feedback,updated,reload,act}
}
