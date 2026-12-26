import {describe,it,expect} from 'vitest'
import {matches,routeShop,toCents,money,summary,latestQuote,date,previewBackup,type Dialog,type Sku,type Order,type Quote} from './model'

describe('报价与展示',()=>{
  it('金额转换保留分，不受二进制浮点舍入影响',()=>{
    expect(toCents(0.29)).toBe(29)
    expect(toCents('87.4')).toBe(8740)
    expect(toCents('0.00')).toBe(0)
    expect(money(102405)).toBe('¥1,024.05')
  })
  it.each(['-3','1.001','1.','',Infinity,'NaN','1e6','90071992547410'])('拒绝无效金额 %s',value=>{
    expect(()=>toCents(value)).toThrow()
  })
  const dialog={id:'d',sku_id:'s',shop_id:'shop'} as Dialog
  const sku={id:'s',version:4,shop_id:'shop'} as Sku
  const quote={id:'q',conversation_id:'d',sku_id:'s',sku_version:4,qty:2,price:5000,expires_at:'2026-05-01T00:00:00Z'} as Quote
  const now=Date.parse(quote.expires_at)-1
  it('仅提供与当前店铺、会话、规格、数量匹配的可用报价',()=>{
    const list=[{...quote,conversation_id:'x'},quote]
    expect(latestQuote(list,dialog,sku,2,now)).toBe(quote)
    expect(latestQuote(list,dialog,sku,2,now+1)).toBeUndefined()
    expect(latestQuote(list,dialog,sku,1,now)).toBeUndefined()
    expect(latestQuote(list,dialog,{...sku,shop_id:'other'},2,now)).toBeUndefined()
    expect(latestQuote(list,dialog,{...sku,version:5},2,now)).toBeUndefined()
    expect(latestQuote(list,dialog,{...sku,id:'other'},2,now)).toBeUndefined()
    expect(latestQuote(list,undefined,sku,2,now)).toBeUndefined()
  })
  it('最新报价已用、过期或失效时不回退更早报价',()=>{
    for(const changes of [{used:1},{qty:4},{expires_at:'invalid'},{sku_version:1}]){
      expect(latestQuote([{...quote,...changes},quote],dialog,sku,2,now)).toBeUndefined()
    }
  })
  it('先呈现退款状态，再呈现履约状态',()=>{
    expect(summary({payment:'refunding',status:'shipped'} as Order)).toBe('退款中')
    expect(summary({payment:'paid',status:'pending'} as Order)).toBe('待发货')
    expect(summary({payment:'paid',status:'uncertain'} as Order)).toBe('待核实')
  })
})
describe('店铺与搜索',()=>{
  it('指定店铺时保留全局配置',()=>{
    const list=[{shop_id:'a'},{shop_id:'b'},{shop_id:''}]
    expect(routeShop(list,'a')).toEqual([list[0],list[2]])
    expect(routeShop(list,'')).toEqual(list)
  })
  it('支持中英文模糊搜索以及空筛选',()=>{
    expect(matches(' sim-1 ','买家','SIM-123')).toBe(true)
    expect(matches('','买家')).toBe(true)
    expect(matches('小林',undefined,'小李')).toBe(false)
  })
})
describe('显示备份摘要',()=>{
  it('仅读取时间版本及数量',()=>{
    const created='2026-03-02T04:03:01Z'
    const raw=JSON.stringify({format:'fish/1',created,tables:{orders:[['private']],shops:[[],[]]}})
    expect(previewBackup(raw)).toEqual({format:'fish/1',created,orders:1,shops:2})
    expect(date(created,true)).toContain('2026')
  })
  it('忽略无效或其他应用的文件',()=>{
    for(const raw of ['[]','invalid','{}','{"format":"fish/1"}','null']){
      expect(()=>previewBackup(raw)).toThrow()
    }
  })
})
