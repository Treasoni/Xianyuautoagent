import {computed,onScopeDispose,ref,shallowRef,watch} from 'vue'
import type {Account} from './assist'
import {ask,request} from './store'

export const labels={
  unavailable:'暂不可用',idle:'未登录',opening:'正在打开',waiting:'等待扫码',checking:'正在核对',
  verify:'等待验证',confirm:'待确认账号',connected:'网页已连接',expired:'登录已过期',
  closed:'窗口已关闭',failed:'登录失败',mismatch:'账号不符',conflict:'关联冲突'
}
export interface PersonalState {
  status:keyof typeof labels
  bound:boolean
  session:string
  hint:string
  identity:string
}
type Action='start'|'confirm'|'messages'|'disconnect'|'forget'
interface Context {account:Account;paused:boolean}
const retryDelays=[1000,2000,4000]

export function controls(state:PersonalState){
  const {status,session,bound,identity}=state
  const active=['opening','waiting','checking','verify','confirm','connected'].includes(status)
  return {
    start:!session&&['idle','expired','closed','failed','mismatch','conflict'].includes(status),
    confirm:!!session&&status==='confirm'&&!!identity,
    messages:!!session&&status==='connected',
    disconnect:!!session,
    forget:bound,
    poll:active?(status==='connected'?5000:2000):0
  }
}

export function usePersonalLogin(props:Context){
  const state=shallowRef<PersonalState>()
  const actions=computed(()=>state.value&&controls(state.value))
  const busy=ref<Action>()
  const issue=ref('')
  const blocked=computed(()=>props.paused||props.account.blocked||props.account.expired)
  let revision=0, failures=0
  let timer:ReturnType<typeof setTimeout>|undefined, deadline:ReturnType<typeof setTimeout>|undefined

  // A user action supersedes any poll, even if the old result arrives later.
  function invalidate(){
    clearTimeout(timer)
    clearTimeout(deadline)
    return ++revision
  }
  function schedule(){
    const interval=failures?retryDelays[failures-1]:actions.value?.poll
    if(interval)timer=setTimeout(poll,interval)
  }
  async function read(current:number){
    try{
      const timeout=new Promise<never>((_,reject)=>{
        deadline=setTimeout(()=>reject(new Error('读取登录状态超时。')),8000)
      })
      const result=await Promise.race([request<PersonalState>('/personal/'+props.account.id),timeout])
      if(current!==revision)return
      if(!result||!Object.hasOwn(labels,result.status))throw new Error('无法确认登录状态。')
      if(failures)issue.value=''
      failures=0
      state.value=result
    }catch(e){
      if(current!==revision)return
      state.value=undefined
      failures++
      const message=e instanceof Error&&!(e instanceof TypeError)?e.message:'无法读取登录状态。'
      const retry=failures<=retryDelays.length?'将自动重试（'+failures+'/3）。':'请手动刷新。'
      issue.value=message+' '+retry+'如需断开，可手动关闭专用窗口。'
    }finally{
      if(current===revision)clearTimeout(deadline)
    }
  }
  async function poll(){
    if(busy.value||props.account.channel!=='local')return
    const current=invalidate()
    if(!failures)issue.value=''
    await read(current)
    if(current===revision)schedule()
  }
  function refresh(){
    failures=0
    return poll()
  }
  watch([()=>props.account.id,()=>props.account.version,()=>props.account.channel,()=>props.account.blocked,
    ()=>props.account.expired,()=>props.paused],()=>{
    invalidate()
    state.value=busy.value=undefined
    issue.value=''
    void refresh()
  },{flush:'sync'})
  onScopeDispose(()=>{
    invalidate()
    state.value=busy.value=undefined
  })

  async function act(action:Action){
    if(busy.value||props.account.channel!=='local'||!state.value||!actions.value?.[action])return
    if(blocked.value&&action!=='disconnect'&&action!=='forget')return
    const {id,name,version}=props.account
    const body={account_version:version,session:state.value.session}
    const current=invalidate()
    busy.value=action
    issue.value=''
    try{
      if(action==='start'&&!await ask(
        '请核对本地档案「'+name+'」。将在本机打开专用的 Chrome 或 Edge 临时窗口。请在闲鱼官网（www.goofish.com）用闲鱼 App 扫码，仅登录网页，消息仍需手动发送。',
        '打开闲鱼官网扫码登录？','打开官网'))return
      if(action==='forget'&&!await ask(
        '这会断开当前连接，并解除「'+name+'」与闲鱼账号的关联。下次需重新扫码并核对账号。',
        '解除账号关联？','解除关联'))return
      if(current!==revision)return
      const result=await request<PersonalState>('/personal/'+id+'/'+action,body)
      if(current===revision)state.value=result
    }catch(e){
      if(current!==revision)return
      state.value=undefined
      issue.value=e instanceof Error?e.message:'操作未完成，请核对当前状态。'
      // A different window may have changed the binding. Never retry a POST.
      await read(current)
    }finally{
      if(current===revision){
        busy.value=undefined
        schedule()
      }
    }
  }
  return {state,actions,busy,issue,blocked,refresh,act}
}
