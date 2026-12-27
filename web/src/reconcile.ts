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
}
export function blankManual():Manual {
  return {qty:'1',expected:'',paid:'',refunded:'',payment:'unknown',refund:'unknown'}
}
export function exampleFor(product:Product):Manual {
  const unit=((product.price+product.shipping)/100).toFixed(2)
  return {qty:'1',expected:unit,paid:unit,refunded:'0',payment:'paid',refund:'none'}
}
export function blankLookup(){
  return {order_no:'',provider_product:'',provider_item:'',provider_sku:''}
}
export type Lookup=ReturnType<typeof blankLookup>
export const numbers:Record<keyof Lookup,string>={
  order_no:'订单号',provider_product:'闲管家商品 ID',provider_item:'闲鱼商品 ID',provider_sku:'闲管家 SKU ID'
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
export function compareInput(a:Account,p:Product,fields:Manual) {
  const {qty,expected,paid,payment,refund,refunded}=fields
  if(!/^\d+$/.test(qty)||+qty<1||+qty>100)throw new Error('数量应为 1 至 100 之间的整数')
  return {...target(a,p),qty:+qty,expected:cents(expected),paid:cents(paid),payment,refund,refunded:cents(refunded)}
}
export function lookupInput(a:Account,p:Product,fields:Lookup) {
  const {order_no,provider_product,provider_item,provider_sku}=fields
  if(!/^\d{10,32}$/.test(order_no))throw new Error('订单号应为 10 至 32 位数字')
  if(![provider_product,provider_item,provider_sku].every(v=>/^[1-9][0-9]{0,19}$/.test(v)))
    throw new Error('三个 ID 须为 1 至 20 位正整数，不能以 0 开头。没有独立 SKU ID 请改用手动核对')
  // Keep identifiers as strings, including values beyond JS safe integers.
  return {...target(a,p),order_no,provider_product,provider_item,provider_sku}
}
