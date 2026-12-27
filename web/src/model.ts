export type Flag = boolean | number
export type Shop = {id:string;name:string;enabled:Flag}
export type Sku = {id:string;shop_id:string;product:string;name:string;price:number;floor:number;strategy:string;steps:string;rounds:number;ttl:number;discount:number;bulk_qty:number;bulk_off:number;free_shipping:Flag;approval:string;delivery:string;content:string;pool_id:string;script:string;version:number}
export type Pool = {id:string;name:string;available:number;reserved:number;used:number}
export type Order = {id:string;shop_id:string;sku_id:string;buyer:string;qty:number;amount:number;proposed:number;hold?:string;payment:string;delivery:string;status:string;reason:string;version:number;created_at:string;tracking?:string;carrier?:string;requirements?:string}
export type Unit = {id:string;status:string;content:string}
export type Dialog = {id:string;shop_id:string;sku_id:string;buyer:string;version:number;human:Flag;created_at:string}
export type Message = {id:string;conversation_id:string;role:string;content:string;experts:string;created_at:string;source?:string}
export type Quote = {id:string;conversation_id:string;sku_id:string;sku_version:number;used?:Flag;qty:number;price:number;expires_at:string;created_at:string}
export type Profile = {id:string;shop_id:string;name:string;model:string;base_url:string;expert:string;key_env:string;enabled:Flag}
export type Usage = {id:string;shop_id:string;model:string;expert:string;input_tokens:number|null;output_tokens:number|null;created_at:string;ok:Flag;error:string}
export type Notice = {id:string;shop_id:string;order_id:string;level:string;detail:string;count:number;resolved:Flag;created_at:string}
export type Channel = {id:string;shop_id:string;kind:string;target_env:string;events:string;enabled:Flag}
export type Audit = {id:string;shop_id:string;kind:string;detail:string;order_id:string;level:string;created_at:string}
export interface Snapshot {
  paused?:boolean;serial?:number
  shops:Shop[];skus:Sku[];pools:Pool[];orders:Order[];conversations:Dialog[];messages:Message[]
  models:Profile[];usage:Usage[];quotes:Quote[];notices:Notice[];channels:Channel[];audit:Audit[];frozen:boolean
}
export const deliveries:Record<string,string> = {card:'独立卡密',text:'虚拟资料',api:'接口发货',parcel:'实物快递',service:'定制服务'}
export const strategies:Record<string,string> = {fixed:'固定价格',steps:'阶梯议价',ai:'智能议价'}
export const payments:Record<string,string> = {unpaid:'待付款',paid:'已付款',refunding:'退款中',refunded:'已退款',closed:'已关闭'}
export const statuses:Record<string,string> = {pending:'待处理',approval:'待改价',held:'已暂停',fulfilled:'已交付',uncertain:'待核实',service:'服务中',shipped:'已发货',completed:'已完成'}
export const unitNames:Record<string,string>={...statuses,reserved:'已预留',sent:'已发送',delivered:'已送达',cancelled:'已取消',released:'已释放'}
export const levels:Record<string,string>={info:'普通',warn:'提醒',critical:'紧急'}
export const channels:Record<string,string>={email:'电子邮件',wecom:'企业微信',dingtalk:'钉钉',feishu:'飞书',webhook:'自定义 Webhook'}
export const experts:Record<string,string>={all:'全部专家',service:'客服',product:'商品',price:'议价',delivery:'发货',after:'售后',risk:'风控'}
export function money(cents:number) {
  return '¥'+ (cents/100).toLocaleString('zh-CN',{minimumFractionDigits:2, maximumFractionDigits:2})
}
export function toCents(yuan:number|string) {
  const raw=String(yuan).trim()
  if(!/^\d+(?:\.\d{1,2})?$/.test(raw)) throw new Error('金额需为非负数，最多保留两位小数')
  const [int,fraction='']=raw.split('.')
  const value=Number(int+fraction.padEnd(2,'0'))
  if(!Number.isSafeInteger(value)) throw new Error('金额过大')
  return value
}
export function date(value:string,full=false) {
  if (!value) return '—'
  const time=new Date(value)
  if (isNaN(+time)) return '—'
  return time.toLocaleString('zh-CN',{ year:full?'numeric':undefined,month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:full?'2-digit':undefined,hour12:false })
}
export function summary(item:Order) {
  if(['closed','refunded','refunding'].includes(item.payment)) return payments[item.payment]
  if(item.status==='pending' && item.payment==='unpaid')return '待付款'
  if(item.status==='pending' && item.payment==='paid')return '待发货'
  return statuses[item.status]||item.status
}
export function latestQuote(quotes:Quote[],dialog?:Dialog,sku?:Sku,qty=1,ts=Date.now()) {
  if(!sku||!dialog||sku.id!==dialog.sku_id||sku.shop_id!==dialog.shop_id)return
  const latest=quotes.find(q=>q.conversation_id===dialog.id)
  if(latest && !latest.used && latest.sku_id===sku.id && latest.sku_version===sku.version && latest.qty===qty && Date.parse(latest.expires_at)>ts) return latest
}
export function routeShop<T extends {shop_id:string}>(list:T[],shop:string) {
  return list.filter(row=>!shop||!row.shop_id||row.shop_id===shop)
}
export function matches(input:string,...values:(string|undefined)[]){
  const q=input.trim().toLowerCase()
  return !q||values.some(k=>k?.toLowerCase().includes(q))
}

export function previewBackup(raw:string){
  let data
  try{data=JSON.parse(raw)}catch{throw new Error('不是有效的 JSON 备份')}
  if(typeof data?.format!=='string'||!/^fish\/\d+$/.test(data.format)||
    typeof data?.created!=='string'||!Number.isFinite(Date.parse(data.created))||
    !Array.isArray(data.tables?.orders)||!Array.isArray(data.tables?.shops)){
    throw new Error('备份缺少版本、时间或业务数据')
  }
  return {format:data.format,created:data.created,orders:data.tables.orders.length,shops:data.tables.shops.length}
}
