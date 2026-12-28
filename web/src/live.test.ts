import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest'
import {createSSRApp,effectScope,reactive} from 'vue'
import {renderToString} from 'vue/server-renderer'
import type {Account,Product} from './assist'
import {autoReplies,useLiveInbox,type LiveState} from './live'
import LiveInbox from './LiveInbox.vue'

const api=vi.hoisted(()=>({ask:vi.fn(),request:vi.fn()}))
vi.mock('./store',()=>api)

const account:Account={id:'a',version:2,name:'演练小铺',channel:'local',scope:'',edition:'',reference:'',
  checks:{},expires:'',renew_soon:false,blocked:false,expired:false}
const product:Product={account_id:'a',id:'bag',name:'收纳袋',variant:'蓝色大号',version:3,
  delivery:'parcel',price:9900,floor:null,shipping:600,stock:3,faq:''}
const rule={product_id:product.id,revision:1,stale:false,enabled:false,policy:{model:''}}
const idle:LiveState={status:'idle',token:'',rev:0,hint:'',thread:'',messages:[],draft:'',qty:1,
  product_id:'',unread:0,busy:false,can_auto:false}
const watching:LiveState={...idle,status:'watching',token:'watch',rev:4,thread:'demo',product_id:'bag',can_auto:true}
const proposal:LiveState={...watching,draft:'这款还有蓝色大号。',messages:[{role:'buyer',text:'还有蓝色吗？'}]}
const active:LiveState={...watching,status:'auto',rev:5}
const human:LiveState={...watching,status:'human',rev:6}
const lost:LiveState={...idle,status:'lost',token:'watch',rev:7}
const target={account_version:2,session:'login',token:'watch',rev:4}
type Slot=1|2|3
function multi(slot:Slot,selected:LiveState,background:Partial<Record<Slot,LiveState>>={},opened=true):LiveState{
  const slots=([1,2,3] as const).map(id=>{
    const current=id===slot?selected:background[id]??idle
    const {status,thread,product_id,qty,busy}=current
    return {slot:id,status,thread,product_id,qty,busy,opened:id===slot?opened:!!background[id],
      received:current.received??0,sent:current.sent??0}
  })
  return {records:[],received:0,sent:0,delay_seconds:0,wait_seconds:0,remaining_seconds:0,...selected,slot,slots}
}
const scopes:ReturnType<typeof effectScope>[]=[]
function deferred<T>(){
  let resolve!:(value:T)=>void
  const promise=new Promise<T>(done=>{resolve=done})
  return {promise,resolve}
}
function setup(){
  const scope=effectScope()
  scopes.push(scope)
  const props=reactive({account:{...account},products:[{...product}],session:'login'})
  return {scope,props,...scope.run(()=>useLiveInbox(props))!}
}
async function load(state:LiveState,rules=[rule]){
  const panel=setup()
  api.request.mockResolvedValueOnce({rules}).mockResolvedValueOnce(state)
  panel.reload()
  await vi.advanceTimersByTimeAsync(0)
  return panel
}
beforeEach(()=>{
  vi.useFakeTimers()
  vi.resetAllMocks()
  api.ask.mockResolvedValue(true)
})
afterEach(()=>{
  for(const scope of scopes.splice(0))scope.stop()
  autoReplies.clear()
  vi.useRealTimers()
})

describe('实时客服',()=>{
  it('未连接、其他渠道或已暂停时不发起请求',async()=>{
    const panel=setup()
    panel.props.session=''
    panel.reload()
    panel.props.account.channel='partner'
    panel.props.session='login'
    panel.props.account.blocked=true
    panel.props.account.channel='local'
    panel.reload()
    await panel.act('watch')
    expect(api.request).not.toHaveBeenCalled()
    const html=await renderToString(createSSRApp(LiveInbox,panel.props))
    expect(html).toContain('live-inbox')
    expect(html).not.toContain('live-send')
  })
  it('未保存、过期或不属于本店的规格不可监听',async()=>{
    const panel=await load(idle,[{...rule,stale:true}])
    expect(panel.can.value.watch).toBe(false)
    panel.props.products[0].account_id='other'
    expect(panel.items.value).toEqual([])
    expect(panel.can.value.watch).toBe(false)
    await panel.act('watch')
    expect(api.ask).not.toHaveBeenCalled()
  })
  it('监听前核对规格数量及授权，仅提交所选规格和版本',async()=>{
    const panel=await load(idle)
    for(const qty of ['','0','1e2','1.2','101']){
      panel.qty.value=qty
      expect(panel.can.value.watch).toBe(false)
    }
    panel.qty.value='2'
    api.ask.mockResolvedValueOnce(false)
    await panel.act('watch')
    expect(api.request).toHaveBeenCalledTimes(2)
    api.request.mockResolvedValueOnce({...watching,qty:2})
    await panel.act('watch')
    expect(api.ask.mock.calls[0][0]).toContain('蓝色大号 × 2')
    expect(api.ask.mock.calls[0][0]).toContain('已获授权')
    expect(api.request).toHaveBeenLastCalledWith('/live/a/watch',{...target,token:'',rev:0,
      product_id:'bag',version:3,qty:2})
    expect(panel.can.value.send).toBe(false)
    expect(panel.can.value.watch).toBe(false)
  })
  it('仅允许确认过的会话和同一份建议，不把文本当作发送指令提交',async()=>{
    const panel=await load(proposal)
    api.request.mockResolvedValueOnce({...watching,rev:5})
    await panel.act('send')
    const prompt=api.ask.mock.calls[0][0]
    for(const text of [account.name,product.variant,proposal.thread,proposal.draft])expect(prompt).toContain(text)
    expect(api.request).toHaveBeenLastCalledWith('/live/a/send',target)
    expect(panel.can.value.send).toBe(false)
  })
  it('确认期间买家发来新消息时不发送旧建议',async()=>{
    const panel=await load(proposal)
    const answer=deferred<boolean>()
    api.ask.mockReturnValueOnce(answer.promise)
    const action=panel.act('send')
    api.request.mockResolvedValueOnce({...proposal,rev:5,draft:'新建议'})
    await vi.advanceTimersByTimeAsync(1500)
    answer.resolve(true)
    await action
    expect(api.request).toHaveBeenCalledTimes(3)
    expect(api.request).toHaveBeenLastCalledWith('/live/a')
    expect(panel.feedback.value).toContain('已取消')
  })
  it('官网忙碌、服务端禁止或已启用外部回复时，仍可接管但不能发送',async()=>{
    for(const [s,r] of [[{...proposal,busy:true},rule],[{...proposal,can_auto:false},rule],
      [proposal,{...rule,enabled:true}]] as const){
      const panel=await load(s,[r])
      expect(panel.can.value).toMatchObject({send:false,auto:false,takeover:true,stop:true})
      panel.scope.stop()
    }
  })
  it('单独确认开启自动回复，跨页面提醒持续到核实接管或停止',async()=>{
    const panel=await load(watching)
    api.request.mockResolvedValueOnce(active)
    await panel.act('auto')
    expect(api.request).toHaveBeenLastCalledWith('/live/a/auto',target)
    expect(api.ask.mock.calls[0][0]).toContain('新消息')
    panel.scope.stop()
    expect(autoReplies.get('a')).toBe(account.name)
    const other=await load(active)
    api.request.mockResolvedValueOnce(human)
    await other.act('takeover')
    expect(autoReplies.size).toBe(0)
    expect(other.can.value).toMatchObject({send:false,auto:true,stop:true})
  })
  it('人工接管可抢在发送回执之前完成，迟到回执不恢复自动状态',async()=>{
    const panel=await load(proposal)
    const response=deferred<LiveState>()
    api.request.mockReturnValueOnce(response.promise).mockResolvedValueOnce(human)
    const sending=panel.act('send')
    await vi.advanceTimersByTimeAsync(0)
    expect(panel.sending.value).toBe('send')
    await panel.act('takeover')
    expect(api.request).toHaveBeenLastCalledWith('/live/a/takeover',target)
    response.resolve(active)
    await sending
    expect(panel.state.value).toEqual(human)
    expect(autoReplies.size).toBe(0)
  })
  it('读取超时后隐藏旧消息和发送建议，保留紧急停止能力',async()=>{
    const panel=await load(proposal)
    const late=deferred<LiveState>()
    api.request.mockReturnValueOnce(late.promise).mockResolvedValueOnce(idle)
    await vi.advanceTimersByTimeAsync(9500)
    expect(panel.state.value).toBeUndefined()
    expect(panel.can.value).toMatchObject({send:false,auto:false,stop:true})
    await panel.act('stop')
    late.resolve(active)
    await vi.advanceTimersByTimeAsync(0)
    expect(api.request).toHaveBeenLastCalledWith('/live/a/stop',target)
    expect(panel.state.value).toEqual(idle)
  })
  it('发送结果不明只查状态，旧版本建议不能再次提交',async()=>{
    const panel=await load(proposal)
    const delayed=deferred<LiveState>()
    api.request.mockReturnValueOnce(delayed.promise).mockResolvedValue(proposal)
    const action=panel.act('send')
    await vi.advanceTimersByTimeAsync(80000)
    await action
    await panel.act('send')
    expect(api.request.mock.calls.filter(([path])=>path.endsWith('/send'))).toHaveLength(1)
    expect(panel.can.value.send).toBe(false)
    expect(panel.can.value.takeover).toBe(true)
    expect(panel.feedback.value).toContain('不会自动重试')
  })
  it('监听失效后重选会话沿用当前令牌，重启不会开启自动回复',async()=>{
    const panel=await load(lost)
    api.request.mockResolvedValueOnce(watching)
    await panel.act('watch')
    expect(api.request).toHaveBeenLastCalledWith('/live/a/watch',{...target,rev:7,
      product_id:'bag',version:3,qty:1})
    expect(panel.state.value?.status).toBe('watching')
  })
  it('切换登录会话后不能确认旧弹窗，卸载移除全部计时器',async()=>{
    const panel=await load(proposal)
    const answer=deferred<boolean>()
    api.ask.mockReturnValueOnce(answer.promise)
    const action=panel.act('auto')
    api.request.mockResolvedValueOnce({rules:[]}).mockResolvedValueOnce(idle)
    panel.props.session='new'
    answer.resolve(true)
    await action
    await vi.advanceTimersByTimeAsync(0)
    expect(panel.state.value).toEqual(idle)
    expect(api.request.mock.calls.some(([path])=>path.endsWith('/auto'))).toBe(false)
    panel.scope.stop()
    expect(vi.getTimerCount()).toBe(0)
  })
})

describe('同档案多个官网会话',()=>{
  it('打开对应的官网标签后才可监听，延迟只随监听请求发送',async()=>{
    const panel=await load(multi(1,idle,{},false))
    expect(api.request).toHaveBeenLastCalledWith('/live/a?slot=1')
    expect(panel.can.value).toMatchObject({open:true,watch:false})
    api.request.mockResolvedValueOnce(multi(1,idle))
    await panel.act('open')
    expect(api.request).toHaveBeenLastCalledWith('/live/a/open',{...target,slot:1,token:'',rev:0})
    expect(panel.delay.value).toBe('0')
    for(const value of ['','-1','31','3.5','1e1']){
      panel.delay.value=value
      expect(panel.can.value.watch).toBe(false)
    }
    panel.delay.value='30'
    api.request.mockResolvedValueOnce(multi(1,{...watching,delay_seconds:30}))
    await panel.act('watch')
    expect(api.request).toHaveBeenLastCalledWith('/live/a/watch',{
      ...target,slot:1,token:'',rev:0,product_id:'bag',version:3,qty:1,delay_seconds:30})
    expect(api.ask.mock.calls[0][0]).toContain('30 秒')
    api.request.mockResolvedValueOnce(multi(1,{...active,delay_seconds:30}))
    await panel.act('auto')
    expect(api.request).toHaveBeenLastCalledWith('/live/a/auto',{...target,slot:1})
    expect(api.ask.mock.calls[1][0]).toContain('重新拟稿和计时')
  })
  it('三个会话的规格、数量和延迟相互独立，不把上个会话的令牌发给新会话',async()=>{
    const panel=await load(multi(1,idle))
    api.request.mockResolvedValueOnce({rules:[rule,{...rule,product_id:'blue'}]})
    panel.props.products.push({...product,id:'blue',variant:'另一规格'})
    await vi.advanceTimersByTimeAsync(0)
    panel.selected.value='blue'
    panel.qty.value='8'
    panel.delay.value='9'
    api.request.mockResolvedValueOnce(multi(2,proposal))
    panel.switchSlot(2)
    await vi.advanceTimersByTimeAsync(0)
    expect(api.request).toHaveBeenLastCalledWith('/live/a?slot=2')
    expect(panel.selected.value).toBe('bag')
    expect(panel.qty.value).toBe('1')
    expect(panel.delay.value).toBe('0')
    api.request.mockResolvedValueOnce(multi(3,idle))
    panel.switchSlot(3)
    expect(panel.state.value).toBeUndefined()
    expect(panel.target.value).toBeUndefined()
    await vi.advanceTimersByTimeAsync(0)
    api.request.mockResolvedValueOnce(multi(3,watching))
    await panel.act('watch')
    expect(api.request).toHaveBeenLastCalledWith('/live/a/watch',{
      ...target,slot:3,token:'',rev:0,product_id:'bag',version:3,qty:1,delay_seconds:0})
    api.request.mockResolvedValueOnce(multi(1,idle))
    panel.switchSlot(1)
    await vi.advanceTimersByTimeAsync(0)
    expect(panel.selected.value).toBe('blue')
    expect(panel.qty.value).toBe('8')
    expect(panel.delay.value).toBe('9')
  })
  it('切换标签立即丢弃未确认草稿和迟到回包，不会自动发送',async()=>{
    const panel=await load(multi(1,proposal))
    const answer=deferred<boolean>(), late=deferred<LiveState>()
    api.ask.mockReturnValueOnce(answer.promise)
    const send=panel.act('send')
    api.request.mockReturnValueOnce(late.promise).mockResolvedValueOnce(multi(3,human))
    panel.switchSlot(2)
    panel.switchSlot(3)
    late.resolve(multi(2,active))
    answer.resolve(true)
    await send
    await vi.advanceTimersByTimeAsync(0)
    expect(panel.state.value).toMatchObject({slot:3,status:'human'})
    expect(autoReplies.size).toBe(0)
    expect(api.request.mock.calls.some(([path])=>path.endsWith('/send'))).toBe(false)
  })
  it('切到空标签仍提示其他会话自动回复，退回错误标签内容时保持提醒和全部接管入口',async()=>{
    const panel=await load(multi(1,active))
    api.request.mockResolvedValueOnce(multi(2,idle,{1:active}))
    panel.switchSlot(2)
    await vi.advanceTimersByTimeAsync(0)
    expect(autoReplies.has('a')).toBe(true)
    expect(panel.can.value.takeover_all).toBe(true)
    api.request.mockResolvedValueOnce(multi(3,proposal))
    await vi.advanceTimersByTimeAsync(1500)
    expect(panel.readError.value).toBeTruthy()
    expect(panel.state.value).toBeUndefined()
    expect(autoReplies.has('a')).toBe(true)
    api.request.mockResolvedValueOnce(multi(2,idle,{1:human}))
    await panel.act('takeover_all')
    expect(api.request).toHaveBeenLastCalledWith('/live/a/takeover_all',{...target,slot:2,rev:0,token:''})
    expect(autoReplies.size).toBe(0)
  })
  it('全部接管可优先取消尚未完成的监听，迟到响应不会再启用',async()=>{
    const panel=await load(multi(1,idle))
    const reply=deferred<LiveState>()
    api.request.mockReturnValueOnce(reply.promise).mockResolvedValueOnce(multi(1,idle))
    const action=panel.act('watch')
    await vi.advanceTimersByTimeAsync(0)
    await panel.act('takeover_all')
    reply.resolve(multi(1,watching))
    await action
    expect(api.request).toHaveBeenLastCalledWith('/live/a/takeover_all',{...target,slot:1,rev:0,token:''})
    expect(panel.state.value?.status).toBe('idle')
  })
  it('人工接管后可回到仅拟稿，不重新启用发送，也不影响其他会话',async()=>{
    const panel=await load(multi(1,{...human,can_auto:false,busy:true},{2:active}))
    expect(panel.can.value.resume).toBe(false)
    api.request.mockResolvedValueOnce(multi(1,{...human,can_auto:false},{2:active}))
    await vi.advanceTimersByTimeAsync(1500)
    expect(panel.can.value.resume).toBe(true)
    api.request.mockResolvedValueOnce(multi(1,{...watching,can_auto:false},{2:active}))
    await panel.act('resume')
    expect(api.request).toHaveBeenLastCalledWith('/live/a/resume',{...target,rev:6,slot:1})
    expect(panel.state.value?.status).toBe('watching')
    expect(autoReplies.has('a')).toBe(true)
    expect(api.ask).not.toHaveBeenCalled()
  })
  it('倒计时仅展示，服务端新建议重置等待，接管后清除倒计时和轮询外的时钟',async()=>{
    const delayed={...active,received:4,sent:2,remaining_seconds:80,delay_seconds:5,wait_seconds:3}
    const panel=await load(multi(1,delayed))
    await vi.advanceTimersByTimeAsync(1000)
    expect(panel.countdown.value).toBe(2)
    expect(panel.remaining.value).toBe(79)
    expect(panel.slots.value[0]).toMatchObject({sent:2,received:4})
    api.request.mockResolvedValueOnce(multi(1,{...delayed,wait_seconds:5,received:5,rev:6}))
    await vi.advanceTimersByTimeAsync(500)
    expect(panel.countdown.value).toBe(5)
    expect(api.request.mock.calls.every(([path])=>!path.endsWith('/send'))).toBe(true)
    api.request.mockResolvedValueOnce(multi(1,{...human,rev:7}))
    await panel.act('takeover')
    expect(panel.countdown.value).toBe(0)
    expect(vi.getTimerCount()).toBe(1)
    panel.scope.stop()
    expect(vi.getTimerCount()).toBe(0)
  })
})
