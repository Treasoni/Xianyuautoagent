import {toCents} from './model'
import type {Account,Product} from './assist'

export interface Status {
  configured:boolean
  ready:boolean
  connected:boolean
  reasons:string[]
  expires:number
  checked_at:number
}

export interface Result {
  source:'manual'|'xgj'
  matched:boolean
  qty:number
  baseline:number
  expected:number
  paid:number
  refunded:number
  payment:string
  refund:string
  issues:string[]
  checked_at:number
  pricing?:{unit:number;freight:number;discount:number;calculated:number}|null
}

export const payments={unknown:'待核实',unpaid:'未付款',paid:'已付款',closed:'交易关闭'}
export const refunds={unknown:'待核实',none:'无售后退款',pending:'退款处理中',done:'已退款'}

export interface Manual {
  qty:string
  expected:string
  paid:string
  refunded:string
  payment:keyof typeof payments
  refund:keyof typeof refunds
  adjusted:boolean
  agreed:string
  freight:string
  discount:string
  confirmed:boolean
}
export function blankManual():Manual {
  return {qty:'1',expected:'',paid:'',refunded:'',payment:'unknown',refund:'unknown',
    adjusted:false,agreed:'',freight:'',discount:'',confirmed:false}
}
export function exampleFor(product:Product):Manual {
  const unit=((product.price+product.shipping)/100).toFixed(2)
  return {...blankManual(),expected:unit,paid:unit,refunded:'0',payment:'paid',refund:'none'}
}
export function blankLookup(){
  return {order_no:'',provider_product:'',provider_item:'',provider_sku:''}
}
export type Lookup=ReturnType<typeof blankLookup>
export const numbers:Record<keyof Lookup,string>={
  order_no:'订单号',provider_product:'闲管家商品 ID',provider_item:'闲鱼商品 ID',provider_sku:'闲管家 SKU ID'
}

export interface Mapping {
  product_id:string
  version:number
  mapping_version:number
  provider_item:string
  provider_product:string|null
  provider_sku:string|null
}
const identifier=/^[1-9][0-9]{0,19}$/
export function itemId(text:string):string {
  const raw=text.trim()
  if(identifier.test(raw))return raw
  // A pasted URL stays in this function. Only pass its single decimal id to the server.
  if(raw.length<=4096&&/^https:\/\/www\.goofish\.com\/item\?[^\s\\\u0000-\u001f]+$/.test(raw)){
    const values=new URL(raw).searchParams.getAll('id')
    if(values.length===1&&identifier.test(values[0]))return values[0]
  }
  throw new Error('请输入闲鱼商品 ID 或 https://www.goofish.com/item?id=数字 的商品链接')
}
export function itemUrl(id:string):string {
  if(!identifier.test(id))throw new Error('闲鱼商品编号格式不正确')
  return 'https://www.goofish.com/item?id='+id
}
export function linkedFields(link?:Mapping) {
  return {provider_item:link?.provider_item??'',provider_product:link?.provider_product??'',provider_sku:link?.provider_sku??''}
}
export function linkTarget(a:Account,p:Product,link?:Mapping) {
  if(link&&link.product_id!==p.id)throw new Error('请刷新当前规格的商品关联')
  return {...target(a,p),mapping_version:link?.mapping_version??0}
}
export function mappingInput(a:Account,p:Product,fields:ReturnType<typeof linkedFields>,link?:Mapping){
  const {provider_product,provider_sku}=fields
  if((provider_product||provider_sku)&&(!identifier.test(provider_product)||!identifier.test(provider_sku)))
    throw new Error('两个闲管家编号须同时填写 1 至 20 位正整数，或同时留空')
  return {...linkTarget(a,p,link),provider_item:itemId(fields.provider_item),
    provider_product:provider_product||null,provider_sku:provider_sku||null}
}

function target(a:Account,p:Product) {
  if(a.id!==p.account_id)throw new Error('商品不属于当前店铺，请重新选择')
  return {account_id:a.id,account_version:a.version,product_id:p.id,version:p.version}
}
function cents(value:string) {
  if(!value.trim())throw new Error('请填写所有金额，确认没有收款或退款时填 0')
  const amount=toCents(value)
  if(amount>20_000_000_000)throw new Error('单项金额不能超过 2 亿元')
  return amount
}
export function pastedAmounts(text:string):Manual {
  // All lines must be recognized. Never retain a raw clipboard string in UI state.
  const invalid=()=>new Error('请仅粘贴应付、实付各一行，已退金额可选。不要粘贴整单、订单号或个人信息。')
  if(!text||text.length>160)throw invalid()
  const lines=text.replace(/\r\n/g,'\n').replace(/\n$/,'').split('\n')
  if(lines.length<2||lines.length>3)throw invalid()
  const result=blankManual()
  for(const line of lines){
    const match=/^[ \t]*(订单应付|应付金额|应付|实付金额|实付|已付金额|已退金额)[ \t]*[:：]?[ \t]*[¥￥]?[ \t]*((?:0|[1-9]\d{0,8})(?:\.\d{1,2})?)[ \t]*元?[ \t]*$/.exec(line)
    if(!match)throw invalid()
    const key=match[1].includes('应付')?'expected':match[1]==='已退金额'?'refunded':'paid'
    if(result[key]||toCents(match[2])>20_000_000_000)throw invalid()
    result[key]=match[2]
  }
  if(!result.expected||!result.paid)throw invalid()
  return result
}
export function compareInput(a:Account,p:Product,fields:Manual) {
  const {qty,expected,paid,payment,refund,refunded}=fields
  if(!/^\d+$/.test(qty)||+qty<1||+qty>100)throw new Error('数量应为 1 至 100 之间的整数')
  const body={...target(a,p),qty:+qty,expected:cents(expected),paid:cents(paid),payment,refund,refunded:cents(refunded)}
  if(!fields.adjusted)return body
  if(!fields.confirmed)throw new Error('请先确认双方约定的成交单价、优惠和运费')
  const agreed_price=cents(fields.agreed),discount=cents(fields.discount),freight=cents(fields.freight)
  if(!agreed_price||agreed_price>100_000_000)throw new Error('成交单价应大于 0，不超过 100 万元')
  if(discount>agreed_price*body.qty)throw new Error('整单优惠不能超过商品金额')
  return {...body,agreed_price,discount,freight,confirmed:true}
}
export function lookupInput(a:Account,p:Product,fields:Lookup,link?:Mapping) {
  const {order_no,provider_product,provider_item,provider_sku}=fields
  if(!/^\d{10,32}$/.test(order_no))throw new Error('订单号应为 10 至 32 位数字')
  if(![provider_product,provider_item,provider_sku].every(v=>identifier.test(v)))
    throw new Error('三个 ID 须为 1 至 20 位正整数，不能以 0 开头。没有独立 SKU ID 请改用手动核对')
  // Keep identifiers as strings, including values beyond JS safe integers.
  const body={...target(a,p),order_no,provider_product,provider_item,provider_sku}
  if(!link)return body
  if(link.version!==p.version||link.provider_item!==provider_item||
    (link.provider_product&&link.provider_product!==provider_product)||(link.provider_sku&&link.provider_sku!==provider_sku))
    throw new Error('所填编号或商品版本与关联不符，请重新核对关联')
  return {...body,...linkTarget(a,p,link)}
}
