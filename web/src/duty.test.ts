import {describe,expect,it} from 'vitest'
import {deliveryInput,editKeywords,editRule,readKeywords,readPolicy,sharedRevision,type Rule} from './duty'

describe('档案通用关键词',()=>{
  const shared={revision:3,stale:false,keywords:[{word:'尺码',reply:'请看详情。'},{word:'试用',reply:''}]}
  it('独立编辑，不将通用库写入规格策略，留空回复保持静默',()=>{
    const draft=editKeywords(shared.keywords)
    draft[0].word='  尺寸  '
    draft[1].reply='  '
    draft.push({word:' ',reply:''})
    expect(readKeywords(draft)).toEqual([{word:'尺寸',reply:'请看详情。'},{word:'试用',reply:''}])
    expect(shared.keywords[0].word).toBe('尺码')
    expect(readPolicy(editRule()).keywords).toEqual([])
    expect(readKeywords(editKeywords([]))).toEqual([])
    expect(readKeywords([])).toEqual([])
  })
  it('只确认生效的通用库版本，清空后的版本仍参与并发校验',()=>{
    expect(sharedRevision()).toBe(0)
    expect(sharedRevision({...shared,stale:true})).toBe(0)
    expect(sharedRevision(shared)).toBe(3)
    expect(sharedRevision({...shared,keywords:[],revision:4})).toBe(4)
  })
  it('拒绝全角重复、无关键词、过长和超量条目',()=>{
    expect(()=>readKeywords([{word:'a b',reply:''},{word:'ＡＢ',reply:''}])).toThrow('重复')
    expect(()=>readKeywords([{word:'',reply:'示例'}])).toThrow('关键词')
    expect(()=>readKeywords([{word:'长'.repeat(41),reply:''}])).toThrow('40')
    expect(()=>readKeywords([{word:'示例',reply:'长'.repeat(501)}])).toThrow('500')
    expect(()=>readKeywords(Array.from({length:21},(_,i)=>({word:String(i),reply:''})))).toThrow('20')
  })
})

describe('自动值守规则',()=>{
  const source:Rule={
    product_id:'example',revision:8,sku:'local-1',enabled:true,auto_delivery:true,
    policy:{welcome:'你好',keywords:[{word:'尺寸',reply:'请看详情'},{word:'其他尺寸',reply:''}],steps:[1,150,100],model:'qwen3:8b'},
    has_text:true,available:0,stale:false,
  }
  it('首次创建不启用接入、模型或默认话术',()=>{
    const form=editRule()
    expect(form.enabled).toBe(false)
    expect(form.auto_delivery).toBe(false)
    expect(readPolicy(form)).toEqual({keywords:[],steps:[],model:'',welcome:''})
  })
  it('按每轮增量换算为元，保留空白静默回复与本机模型',()=>{
    const form=editRule(source)
    expect(form.steps).toBe('0.01, 1.5, 1')
    expect(readPolicy(form)).toEqual(source.policy)
    form.steps='1，2，0.05'
    expect(readPolicy(form).steps).toEqual([100,200,5])
    form.keywords[0].word='修改'
    expect(source.policy.keywords[0].word).toBe('尺寸')
  })
  it('过期规则和旧配置不会自行启用',()=>{
    const form=editRule({...source,stale:true,policy:{keywords:[],steps:[],welcome:''}})
    expect(form.enabled).toBe(false)
    expect(form.auto_delivery).toBe(false)
    expect(form.model).toBe('')
  })
  it.each(['0','-1','2.001','1,2,3,4,5,6,7','0.9,','1e3','1000000.01'])('拒绝非法让价 %s',steps=>{
    expect(()=>readPolicy({...editRule(),steps})).toThrow()
  })
  it('拒绝缺失或重复的关键词以及非法模型名',()=>{
    const form=editRule()
    form.keywords[0].reply='你好'
    expect(()=>readPolicy(form)).toThrow()
    form.keywords=[{word:'A',reply:''},{word:' ａ ',reply:'你好'}]
    expect(()=>readPolicy(form)).toThrow()
    expect(()=>readPolicy({...editRule(),model:'a#b'})).toThrow()
  })
})
describe('交付资料',()=>{
  it('只提交当前商品类型所需的字段',()=>{
    expect(deliveryInput('card','  ONE\r\n\nTWO ')).toEqual({delivery_text:'',codes:['ONE','TWO']})
    expect(deliveryInput('text',' 资料 ')).toEqual({delivery_text:'资料',codes:[]})
    expect(deliveryInput('parcel','无关')).toEqual({delivery_text:'',codes:[]})
    expect(deliveryInput('text','')).toEqual({delivery_text:'',codes:[]})
  })
  it('拒绝重复和超量输入，错误信息不包含卡密值',()=>{
    expect(()=>deliveryInput('card','EXAMPLE\nEXAMPLE')).toThrow('本次导入中有重复卡密，请检查后重试')
    expect(()=>deliveryInput('card','x'.repeat(121))).toThrow()
    expect(()=>deliveryInput('card',Array.from({length:201},(_,i)=>String(i)).join('\n'))).toThrow()
    expect(()=>deliveryInput('text','x'.repeat(501))).toThrow()
  })
})
