import {describe,expect,it,vi} from 'vitest'
import {createSSRApp} from 'vue'
import {renderToString} from 'vue/server-renderer'
import ReadonlyPanel from './ReadonlyPanel.vue'
import {blankLookup,blankManual,compareInput,exampleFor,lookupInput} from './reconcile'
import type {Account,Product} from './assist'

vi.mock('./store',()=>({useTask:()=>({busy:false,run:vi.fn()})}))

const account:Account={id:'a',version:2,name:'示例',channel:'local',checks:{},scope:'',edition:'',reference:'',
  expires:'',expired:false,renew_soon:false,blocked:false}
const product:Product={account_id:'a',id:'sku',version:3,name:'收纳袋',delivery:'parcel',variant:'蓝色大号',
  price:9901,floor:9000,shipping:600,stock:3,faq:''}
const target={account_id:'a',account_version:2,product_id:'sku',version:3}
const lookup={...blankLookup(),order_no:'8'.repeat(32),provider_product:'2'.repeat(20),provider_item:'3',provider_sku:'4'}

describe('手动核对',()=>{
  it('默认付款与售后待核实，留空的金额不能当作 0',()=>{
    expect(blankManual()).toMatchObject({payment:'unknown',refund:'unknown'})
    expect(()=>compareInput(account,product,blankManual())).toThrow()
  })
  it('手工示例按一件标价加一次运费，不发送编号、底价或买家资料',()=>{
    const fields={...exampleFor(product),...lookup}
    expect(compareInput(account,product,fields)).toEqual({...target,qty:1,expected:10501,paid:10501,
      payment:'paid',refund:'none',refunded:0})
  })
  it('保留分、零金额及边界数量，拒绝无效输入',()=>{
    const fields={...blankManual(),qty:'100',expected:'200000000',paid:'0.29',refunded:'0'}
    expect(compareInput(account,product,fields)).toMatchObject({expected:20_000_000_000,paid:29,refunded:0,qty:100})
    for(const change of [{qty:'0'},{qty:'101'},{qty:'1.2'},{expected:'200000000.01'},{paid:'-1'},
      {paid:' '},{refunded:'0.001'},{expected:'1e2'}]){
      expect(()=>compareInput(account,product,{...fields,...change})).toThrow()
    }
  })
})

describe('授权查询',()=>{
  it('保留长编号的精度与版本，排除手工输入及其他档案字段',()=>{
    const fields={...lookup,...exampleFor(product)}
    expect(lookupInput(account,product,fields)).toEqual({...target,...lookup})
  })
  it('只接受规定长度的半角数字，拒绝空白、缺失 SKU 和带前导零的商品 ID',()=>{
    for(const order_no of ['','2'.repeat(9),'2'.repeat(33),'２'.repeat(10),'3'.repeat(10)+' ','1'.repeat(10)+'-1']){
      expect(()=>lookupInput(account,product,{...lookup,order_no})).toThrow()
    }
    for(const name of ['provider_product','provider_item','provider_sku']){
      for(const value of ['','0','01','-1','1e9','1'.repeat(21)]){
        expect(()=>lookupInput(account,product,{...lookup,[name]:value})).toThrow()
      }
    }
  })
  it('本地核对与授权查询都拒绝来自其他档案的商品',()=>{
    const other={...product,account_id:'b'}
    expect(()=>lookupInput(account,other,lookup)).toThrow()
    expect(()=>compareInput(account,other,exampleFor(other))).toThrow()
  })
})

describe('只读核对面板',()=>{
  function render(products:Product[],a=account,paused=false){
    return renderToString(createSSRApp(ReadonlyPanel,{products,account:a,paused}))
  }
  it('默认手工核对，不显示订单号输入或触发授权',async()=>{
    const html=await render([product])
    expect(html).toContain('readonly-example')
    expect(html).toContain('readonly-compare')
    expect(html).not.toContain('readonly-order_no')
    expect(html).not.toContain('readonly-connect')
  })
  it('无商品时引导建立规格，不能看见其他店的商品',async()=>{
    const html=await render([{...product,account_id:'b'}])
    expect(html).toContain('readonly-add-product')
    expect(html).not.toContain(product.name)
    expect(html).not.toContain('readonly-compare')
  })
  it.each(['paused','blocked','expired'])('不可核对时禁止演练与提交 %s',async key=>{
    const html=await render([product],{...account,expired:key==='expired',blocked:key==='blocked'},key==='paused')
    expect(html).toContain('暂时无法核对')
    for(const id of ['readonly-example','readonly-compare']){
      expect(html.match(new RegExp('<[^>]*data-testid="'+id+'"[^>]*>'))?.[0]).toContain('disabled')
    }
  })
})
