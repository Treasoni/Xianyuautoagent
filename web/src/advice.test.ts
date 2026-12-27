import {describe,expect,it,vi} from 'vitest'
import {createSSRApp} from 'vue'
import {renderToString} from 'vue/server-renderer'
import Assistant from './Assistant.vue'
import {editProduct,productInput,templates} from './advice'
import type {Account,Product} from './assist'

vi.mock('./store',()=>({useTask:()=>({busy:false,run:vi.fn()})}))
vi.mock('element-plus',()=>({ElDialog:{render:()=>null}}))

describe('本地辅助商品',()=>{
  it('五类模板各自可用且不携带其他店铺的标识或展示字段',()=>{
    expect(templates.map(t=>t.delivery).sort()).toEqual(['api','card','parcel','service','text'])
    for(const sample of templates){
      const value=productInput(sample,'shop')
      expect(value.account_id).toBe('shop')
      expect(value).not.toHaveProperty('title')
      expect(value).not.toHaveProperty('id')
      expect(value).not.toHaveProperty('version')
      expect(value.floor===null || value.floor<=value.price).toBe(true)
    }
  })
  it('可往返编辑分、空底价和零库存，不丢失版本',()=>{
    const p:Product={...productInput(templates[0],'shop'),id:'sku',version:2,price:29,floor:null,shipping:10,stock:0}
    const form=editProduct(p)
    expect(form.floor).toBe('')
    expect(productInput(form,'shop')).toEqual(p)
  })
  it('拒绝留白、无效金额、超范围库存、底价高于标价',()=>{
    for(const changes of [{name:' '},{variant:''},{price:'0'},{price:'0.011'},{floor:'100'},{floor:'0'},
      {stock:''},{stock:'1.5'},{stock:'1000001'},{shipping:'-1'},{shipping:'1000000.01'}]){
      expect(()=>productInput({...templates[0],...changes},'shop')).toThrow()
    }
  })
})

describe('辅助客服首次呈现',()=>{
  const base:Account={id:'a',version:1,name:'示例',channel:'local',checks:{},scope:'',edition:'',reference:'',
    expires:'',expired:false,renew_soon:false,blocked:false}
  const p:Product={...productInput(templates[0],'a'),id:'a1',version:1}
  function render(products:Product[],account=base,paused=false){
    return renderToString(createSSRApp(Assistant,{products,account,paused}))
  }
  it('不会把其他档案的商品带入当前档案',async()=>{
    const markup=await render([{...p,name:'另一个档案的规格',account_id:'b'}])
    expect(markup).not.toContain('另一个档案的规格')
    expect(markup.match(/data-testid="assist-template-/g)).toHaveLength(5)
    expect(markup).not.toContain('assist-rehearse')
  })
  it.each(['paused','expired','blocked'])('暂停或到期后不可输入咨询和预演 %s',async key=>{
    const markup=await render([p],{...base,expired:key==='expired',blocked:key==='blocked'},key==='paused')
    expect(markup).toContain('暂时无法生成草稿或预演')
    for(const id of ['assist-text','assist-generate','assist-rehearse']){
      expect(markup.match(new RegExp('<[^>]*data-testid="'+id+'"[^>]*>'))?.[0]).toContain('disabled')
    }
  })
})
