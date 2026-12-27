import {toCents} from './model'
import type {Account,Draft,Product,SentContext} from './assist'

// Stop common identifiers before they leave the input field. The server checks again.
export function privateInquiry(text:string):boolean {
  const normalized=text.normalize('NFKC')
  const value=normalized.replace(/\s/gu,'')
  return /[\w-]{28,}/u.test(normalized) ||
    /[\p{Cf}\p{Cc}]|(?:\d[-_.]?){11}|[\w.+-]+@[\w.-]+\.[\w-]+|https?:\/\/|www\./iu.test(value) ||
    /验证码|动态码|口令|密码|收件人|收货地址|手机号|身份证|银行卡|卡密|卡号|微信|加微|加v|二维码/iu.test(value) ||
    /cookie|sessionid|_m_h5_tk|token|authorization|secret|api[_-]?key|bearer|password|(?:sk-|ghp_|github_pat_)[\w-]+|[\w-]+=[^;]+;[\w-]+=/iu.test(value)
}

// Never infer a sale or delivery. Only a seller-confirmed draft changes this summary.
export function rememberSent(account:Account,product:Product,qty:number,draft:Draft,previous?:SentContext):SentContext {
  if(draft.handoff || !draft.reply)throw new Error('人工核对期间请勿继续拟稿')
  const same=previous?.account_id===account.id && previous.account_version===account.version &&
    previous.product_id===product.id && previous.version===product.version && previous.qty===qty
  return {
    account_id:account.id, account_version:account.version, product_id:product.id, version:product.version, qty,
    total:draft.total ?? (same?previous.total:null),
    topic:draft.total!==null?'price':draft.intent==='交付咨询'?'delivery':'product'
  }
}

export const templates = [
  {delivery:'parcel',title:'实物快递',name:'收纳袋',variant:'蓝色大号',price:'99',floor:'90',shipping:'6',stock:'3',
    faq:'蓝色大号收纳袋，内侧有两个分隔口袋。'},
  {delivery:'text',title:'数字资料',name:'原创摄影讲义',variant:'入门篇',price:'19',floor:'',shipping:'0',stock:'20',
    faq:'入门篇包含构图、光线和色彩练习，适合初学者。'},
  {delivery:'card',title:'卡密券码',name:'练习题库兑换券',variant:'单次兑换',price:'29',floor:'26',shipping:'0',stock:'5',
    faq:'每份兑换券可使用一次，请先确认适用范围。'},
  {delivery:'api',title:'供应商接口',name:'云端渲染',variant:'单张标准版',price:'15',floor:'',shipping:'0',stock:'10',
    faq:'标准版包含一张图片的渲染服务，具体规格请先确认。'},
  {delivery:'service',title:'定制服务',name:'头像定制',variant:'单人半身',price:'128',floor:'118',shipping:'0',stock:'2',
    faq:'此规格为单人半身头像，风格、交期和修改次数需双方先确认。'}
] as const

export type ProductForm = {
  id?:string; version?:number; delivery:Product['delivery']; name:string; variant:string
  price:string; floor:string; shipping:string; stock:string; faq:string
}

export function editProduct(p:Product):ProductForm {
  return {
    id:p.id,version:p.version,delivery:p.delivery,name:p.name,variant:p.variant,
    price:String(p.price/100),floor:p.floor===null?'':String(p.floor/100),
    shipping:String(p.shipping/100),stock:String(p.stock),faq:p.faq
  }
}

// Strip display-only template fields. Blank floor disables discounts, never implies zero.
export function productInput(f:ProductForm, account_id:string) {
  const name=f.name.trim(), variant=f.variant.trim(), faq=f.faq.trim()
  if(!name || !variant) throw new Error('请填写商品和规格名称')
  const price=toCents(f.price), shipping=toCents(f.shipping)
  const floor=f.floor.trim()?toCents(f.floor):null
  if(price<1 || price>100000000 || shipping>100000000) throw new Error('单价至少为 0.01 元，单价和运费均不能超过 100 万元')
  if(floor!==null && (floor<1 || floor>price)) throw new Error('底价应大于零且不超过单价。留空则不让价')
  const stock=Number(f.stock)
  if(!/^\d+$/.test(f.stock.trim()) || stock>1000000) throw new Error('库存请填写 0 至 100 万之间的整数')
  return {
    ...(f.id?{id:f.id,version:f.version}:{}),
    account_id,delivery:f.delivery,name,variant,price,floor,shipping,stock,faq
  }
}
