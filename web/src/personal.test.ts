import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest'
import {createSSRApp,effectScope,reactive} from 'vue'
import {renderToString} from 'vue/server-renderer'
import type {Account} from './assist'
import {controls,usePersonalLogin,type PersonalState} from './personal'
import PersonalLogin from './PersonalLogin.vue'

const api=vi.hoisted(()=>({ask:vi.fn(),request:vi.fn()}))
vi.mock('./store',()=>api)

const account:Account={id:'a',version:3,name:'演练档案',channel:'local',checks:{},scope:'',edition:'',reference:'',
  expires:'',expired:false,renew_soon:false,blocked:false}
const idle:PersonalState={status:'idle',session:'',identity:'',bound:false,hint:''}
const waiting:PersonalState={...idle,status:'waiting',session:'a'.repeat(32)}
const confirm:PersonalState={...waiting,status:'confirm',identity:'甲***乙'}
const connected:PersonalState={...confirm,status:'connected',bound:true}
const closed:PersonalState={...idle,status:'closed',bound:true}
const scopes:ReturnType<typeof effectScope>[]=[]
function setup(){
  const scope=effectScope()
  scopes.push(scope)
  const props=reactive({account:{...account},paused:false})
  return {scope,props,...scope.run(()=>usePersonalLogin(props))!}
}
beforeEach(()=>{vi.useFakeTimers();vi.resetAllMocks()})
afterEach(()=>{
  for(const scope of scopes.splice(0))scope.stop()
  vi.useRealTimers()
})

describe('个人网页登录',()=>{
  it('首屏提示在官网选会话、分别开启监听和自动回复，不自动启动',async()=>{
    const html=await renderToString(createSSRApp(PersonalLogin,{account,paused:false}))
    expect(html).toContain('personal-login')
    expect(html).toContain('在官网选择一个会话')
    expect(html).toContain('监听和自动回复需分别开启')
    expect(html).not.toContain('live-inbox')
    expect(html).toContain('重新扫码')
    expect(html).toContain('昵称和头像')
    expect(html).toContain('无法唯一识别平台账号')
    expect(html).toContain('重新关联')
    expect(api.request).not.toHaveBeenCalled()
  })
  it('只有本地档案才会请求状态，取消登录不打开窗口',async()=>{
    const panel=setup()
    panel.props.account.channel='partner'
    await panel.refresh()
    expect(api.request).not.toHaveBeenCalled()
    api.request.mockResolvedValue(idle)
    panel.props.account.channel='local'
    await vi.advanceTimersByTimeAsync(0)
    api.ask.mockResolvedValue(false)
    await panel.act('start')
    expect(api.ask.mock.calls[0][0]).toContain(account.name)
    expect(api.ask.mock.calls[0][0]).toContain('闲鱼官网')
    expect(api.request.mock.calls).toEqual([['/personal/a']])
  })
  it('扫码及确认沿用最新会话，只有连接后才可打开消息，断开后保留档案关联',async()=>{
    const panel=setup()
    api.ask.mockResolvedValue(true)
    api.request.mockResolvedValueOnce(idle).mockResolvedValueOnce(waiting).mockResolvedValueOnce(confirm)
      .mockResolvedValueOnce(connected).mockResolvedValueOnce(connected).mockResolvedValueOnce(closed)
    await panel.refresh()
    await panel.act('start')
    expect(api.request).toHaveBeenLastCalledWith('/personal/a/start',{account_version:3,session:''})
    await panel.act('messages')
    await panel.act('confirm')
    expect(api.request).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(2000)
    expect(panel.state.value?.identity).toBe(confirm.identity)
    const body={account_version:3,session:waiting.session}
    await panel.act('confirm')
    expect(api.request).toHaveBeenLastCalledWith('/personal/a/confirm',body)
    await panel.act('messages')
    expect(api.request).toHaveBeenLastCalledWith('/personal/a/messages',body)
    await panel.act('disconnect')
    expect(api.request).toHaveBeenLastCalledWith('/personal/a/disconnect',body)
    expect(panel.actions.value).toMatchObject({start:true,messages:false,forget:true,poll:0})
    expect(vi.getTimerCount()).toBe(0)
  })
  it.each(['paused','blocked','expired'] as const)('暂停或过期仍可断开和确认解除关联 %s',async key=>{
    const panel=setup()
    api.request.mockResolvedValueOnce(connected).mockResolvedValueOnce(closed).mockResolvedValueOnce(idle)
    if(key==='paused')panel.props.paused=true
    else panel.props.account[key]=true
    await vi.advanceTimersByTimeAsync(0)
    await panel.act('messages')
    expect(api.request).toHaveBeenCalledTimes(1)
    await panel.act('disconnect')
    expect(api.request).toHaveBeenLastCalledWith('/personal/a/disconnect',{account_version:3,session:connected.session})
    api.ask.mockResolvedValueOnce(false).mockResolvedValueOnce(true)
    await panel.act('forget')
    await panel.act('start')
    expect(api.request).toHaveBeenCalledTimes(2)
    await panel.act('forget')
    expect(api.request).toHaveBeenLastCalledWith('/personal/a/forget',{account_version:3,session:''})
    expect(panel.state.value?.bound).toBe(false)
  })
  it('切换档案后确认旧弹窗不会执行操作，旧轮询也不能覆盖新档案',async()=>{
    const panel=setup()
    let approve!:(value:boolean)=>void, deliver!:(value:PersonalState)=>void
    api.request.mockResolvedValueOnce(idle).mockResolvedValueOnce(waiting)
      .mockReturnValueOnce(new Promise<PersonalState>(resolve=>{deliver=resolve})).mockResolvedValueOnce(idle)
    await panel.refresh()
    api.ask.mockReturnValueOnce(new Promise<boolean>(resolve=>{approve=resolve}))
    const start=panel.act('start')
    panel.props.account.id='b'
    approve(true)
    await start
    await vi.advanceTimersByTimeAsync(2000)
    panel.props.account.id='a'
    deliver(connected)
    await vi.advanceTimersByTimeAsync(0)
    expect(api.request.mock.calls).toEqual([['/personal/a'],['/personal/b'],['/personal/b'],['/personal/a']])
    expect(panel.state.value).toEqual(idle)
    expect(vi.getTimerCount()).toBe(0)
  })
  it('错误时只刷新状态，不重复发送，切换页后停止轮询',async()=>{
    const panel=setup()
    api.request.mockResolvedValueOnce(connected).mockRejectedValueOnce(new Error('会话已更换')).mockResolvedValueOnce(waiting)
    await panel.refresh()
    await panel.act('messages')
    expect(panel.issue.value).toBe('会话已更换')
    expect(panel.state.value).toEqual(waiting)
    panel.scope.stop()
    await vi.advanceTimersByTimeAsync(12000)
    expect(api.request).toHaveBeenCalledTimes(3)
    expect(api.request).toHaveBeenLastCalledWith('/personal/a')
  })
  it('断开连接优先于正在返回的状态，迟到结果不会重新显示账号',async()=>{
    const panel=setup()
    let deliver!:(value:PersonalState)=>void
    api.request.mockResolvedValueOnce(connected)
      .mockReturnValueOnce(new Promise<PersonalState>(resolve=>{deliver=resolve})).mockResolvedValueOnce(closed)
    await panel.refresh()
    await vi.advanceTimersByTimeAsync(5000)
    await panel.act('disconnect')
    deliver(connected)
    await vi.advanceTimersByTimeAsync(0)
    expect(panel.state.value).toEqual(closed)
    expect(vi.getTimerCount()).toBe(0)
  })
  it('读取失败立即隐藏旧身份及动作，按 1、2、4 秒退避，三次后仅手动刷新',async()=>{
    const panel=setup()
    api.request.mockResolvedValueOnce(connected).mockRejectedValue(new Error('登录窗口已变化。'))
    await panel.refresh()
    await vi.advanceTimersByTimeAsync(5000)
    expect(panel.state.value).toBeUndefined()
    expect(panel.actions.value).toBeUndefined()
    expect(panel.issue.value).toContain('可手动关闭专用窗口')
    await panel.act('messages')
    for(const [i,delay] of [1000,2000,4000].entries()){
      await vi.advanceTimersByTimeAsync(delay-1)
      expect(api.request).toHaveBeenCalledTimes(2+i)
      await vi.advanceTimersByTimeAsync(1)
      expect(api.request).toHaveBeenCalledTimes(3+i)
    }
    await vi.advanceTimersByTimeAsync(30000)
    expect(api.request).toHaveBeenCalledTimes(5)
    expect(panel.issue.value).toContain('请手动刷新')
    expect(vi.getTimerCount()).toBe(0)
    api.request.mockResolvedValueOnce(waiting)
    await panel.refresh()
    expect(panel.issue.value).toBe('')
    expect(panel.actions.value?.disconnect).toBe(true)
  })
  it('状态请求超时后恢复正常轮询，忽略旧账号的迟到结果',async()=>{
    const panel=setup()
    let deliver!:(value:PersonalState)=>void
    api.request.mockResolvedValueOnce(connected)
      .mockReturnValueOnce(new Promise<PersonalState>(resolve=>{deliver=resolve}))
      .mockResolvedValueOnce(waiting).mockResolvedValueOnce(confirm)
    await panel.refresh()
    await vi.advanceTimersByTimeAsync(5000+8000)
    expect(panel.issue.value).toContain('超时')
    expect(panel.actions.value).toBeUndefined()
    await vi.advanceTimersByTimeAsync(1000)
    expect(panel.issue.value).toBe('')
    expect(panel.state.value).toEqual(waiting)
    deliver(connected)
    await vi.advanceTimersByTimeAsync(2000)
    expect(panel.state.value).toEqual(confirm)
    expect(panel.actions.value?.messages).toBe(false)
  })
  it('断开请求和随后的读取都失败时，只重试读取',async()=>{
    const panel=setup()
    api.request.mockResolvedValueOnce(connected).mockRejectedValueOnce(new Error('状态已变化。'))
      .mockRejectedValueOnce(new Error('状态未知。')).mockResolvedValueOnce(closed)
    await panel.refresh()
    await panel.act('disconnect')
    await vi.advanceTimersByTimeAsync(5000)
    expect(api.request.mock.calls).toEqual([['/personal/a'],
      ['/personal/a/disconnect',{session:connected.session,account_version:3}],['/personal/a'],['/personal/a']])
    expect(panel.state.value).toEqual(closed)
  })
  it('切换档案或离开页面会清除重试任务',async()=>{
    const panel=setup()
    api.request.mockRejectedValue(new Error('状态未知。'))
    await panel.refresh()
    panel.props.account.id='b'
    await vi.advanceTimersByTimeAsync(1000)
    expect(api.request.mock.calls).toEqual([['/personal/a'],['/personal/b'],['/personal/b']])
    panel.scope.stop()
    await vi.advanceTimersByTimeAsync(30000)
    expect(api.request).toHaveBeenCalledTimes(3)
    expect(vi.getTimerCount()).toBe(0)
  })
  it('异常状态可重扫，缺少账号或会话时不允许误确认',()=>{
    for(const status of ['closed','expired','failed','mismatch','conflict'] as const)
      expect(controls({...idle,status})).toMatchObject({start:true,messages:false,confirm:false,poll:0})
    for(const status of ['opening','checking','verify'] as const)
      expect(controls({...waiting,status})).toMatchObject({start:false,disconnect:true,messages:false,poll:2000})
    expect(controls({...confirm,identity:''}).confirm).toBe(false)
    expect(controls({...connected,session:''}).messages).toBe(false)
    expect(controls({...closed,status:'unavailable'})).toMatchObject({start:false,forget:true})
  })
})
