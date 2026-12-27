import {describe,expect,it,vi} from 'vitest'
import {createSSRApp} from 'vue'
import {renderToString} from 'vue/server-renderer'
import ReadonlyPanel from './ReadonlyPanel.vue'
import {blankLookup,blankManual,compareInput,exampleFor,itemId,itemUrl,linkedFields,lookupInput,mappingInput,pastedAmounts} from './reconcile'
import type {Account,Product} from './assist'

vi.mock('./store',()=>({useTask:()=>({busy:false,run:vi.fn()})}))

const account:Account={id:'a',version:2,name:'示例',channel:'local',checks:{},scope:'',edition:'',reference:'',
  expires:'',expired:false,renew_soon:false,blocked:false}
const product:Product={account_id:'a',id:'sku',version:3,name:'收纳袋',delivery:'parcel',variant:'蓝色大号',
  price:9901,floor:9000,shipping:600,stock:3,faq:''}
const target={account_id:'a',account_version:2,product_id:'sku',version:3}
const lookup={...blankLookup(),order_no:'8'.repeat(32),provider_product:'2'.repeat(20),provider_item:'3',provider_sku:'4'}

describe('手动核对',()=>{
  it('仅识别明确金额，付款与售后始终待核实，不保留或提交片段',()=>{
    expect(pastedAmounts('应付 ¥105.00\n实付 ¥104.99')).toEqual({...blankManual(),expected:'105.00',paid:'104.99'})
    const form=pastedAmounts('已付金额：0元\r\n订单应付\t￥100\r\n已退金额: 0.00\r\n')
    expect(compareInput(account,product,form)).toEqual({...target,qty:1,expected:10000,paid:0,
      refunded:0,payment:'unknown',refund:'unknown'})
  })
  it('缺行、重复标签、私密内容、歧义或超额时整段拒绝',()=>{
    const base='应付 105\n实付 104.99'
    for(const input of ['', '应付 1', '实付 2\n已退金额 0', '应付 1\n应付金额 2',
      base+'\n实付金额 104.99', base+'\n订单号 100', base+'\n联系我',base+'\n\n',
      base+'\n卡密 abc',base+'\n已退金额 -1',base+'元 8',base+'\n收货地址：示例',
      '应付 99999999999\n实付 1','应付 200000000.01\n实付 0','应付 0.001\n实付 0',
      '成交 99.99\n实付 98.00','应付 001\n实付 +12','实付 1e2\n应付 20',
      '应付 1\n\u200b实付 1','应付 1 实付 2','应付 1\n\n实付 2','应付 1\n实付 '+ ' '.repeat(160)+'2']){
      expect(()=>pastedAmounts(input)).toThrow('仅粘贴')
    }
  })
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
  it('议价需明确确认，关闭调整后丢弃历史价格',()=>{
    const fields={...exampleFor(product),adjusted:true,agreed:'95.01',freight:'0',discount:'1.02'}
    expect(()=>compareInput(account,product,fields)).toThrow('确认')
    fields.confirmed=true
    expect(compareInput(account,product,fields)).toMatchObject({agreed_price:9501,freight:0,discount:102,confirmed:true})
    for(const change of [{agreed:'0'},{agreed:'-1'},{agreed:'1.111'},{discount:'95.02'},{freight:''}]){
      expect(()=>compareInput(account,product,{...fields,...change})).toThrow()
    }
    expect(compareInput(account,product,{...fields,adjusted:false})).toEqual(compareInput(account,product,exampleFor(product)))
  })
})

describe('个人商品关联',()=>{
  const long='9'.repeat(20)
  const url='https://www.goofish.com/item?id='+long
  const idField={...linkedFields(),provider_item:url+'&spm=demo#tab'}
  it('本地解析长商品编号，只生成规定域名的链接，原链接与订单号不提交',()=>{
    expect(itemId(long)).toBe(long)
    expect(itemId(idField.provider_item)).toBe(long)
    expect(itemUrl(long)).toBe(url)
    const body=mappingInput(account,product,{...lookup,...idField})
    expect(body).toEqual({...target,mapping_version:0,provider_item:long,provider_product:null,provider_sku:null})
  })
  it('拒绝重名参数、仿冒主机、账号凭据与含糊编号',()=>{
    for(const value of ['0','001','９',long+'8','123?','http://www.goofish.com/item?id=1',
      'https://www.goofish.com.example/item?id=1','https://www.goofish.com@host/item?id=1',
      'https://example@www.goofish.com/item?id=1',url+'&id=1',url+'&%69d=2',url+'\n3',
      'https://www.goofish.com/item?id=2abc','https://www.goofish.com/user?id=2']){
      expect(()=>itemId(value)).toThrow()
      expect(()=>itemUrl(value)).toThrow()
    }
  })
  it('服务商编号成对录入，已保存的关联与当前规格不一致时阻止查询',()=>{
    expect(()=>mappingInput(account,product,{...idField,provider_sku:'2'})).toThrow()
    const saved={...mappingInput(account,product,lookup),mapping_version:7}
    expect(lookupInput(account,product,lookup,saved)).toEqual({...target,...lookup,mapping_version:7})
    for(const change of [{version:5},{product_id:'other'},{provider_item:'99'},{provider_product:'99'},{provider_sku:'99'}]){
      expect(()=>lookupInput(account,product,lookup,{...saved,...change})).toThrow()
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
