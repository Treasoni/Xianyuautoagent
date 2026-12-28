import type {Product} from './assist'
import {toCents} from './model'

export type Keyword = {word:string; reply:string}
type Policy = {keywords:Keyword[]; welcome:string; steps:number[]; model?:string}
export type Shared = {revision:number; stale:boolean; keywords:Keyword[]}
export interface Rule {
  product_id:string
  revision:number
  sku:string
  enabled:boolean
  auto_delivery:boolean
  policy:Policy
  has_text:boolean
  available:number
  stale:boolean
}
export interface Session {
  id:string
  updated_at:string
  product_id:string
  human:boolean
  turns:number
  pending:boolean
  reason:string
}
export const deliveryStates = {pending:'待回执',sent:'已发送',failed:'发送失败',review:'待核实'}
export interface DutyStatus {
  ready:boolean
  env:string
  delivery_ready:boolean
  delivery_env:string
  shared:Shared
  rules:Rule[]
  sessions:Session[]
  deliveries:{id:string; product_id:string; status:keyof typeof deliveryStates; qty:number; reason:string}[]
}
export interface Trial {
  action:'reply'|'silent'|'handoff'
  reply:string
  reason:string
  intent:string
  total:number|null
  history:{rounds:number; total:number|null; welcome_sent:boolean}
}

export function editKeywords(words:Keyword[]=[]) {
  return words.length?words.map(({word,reply})=>({word,reply})):[{word:'',reply:''}]
}

export function sharedRevision(library?:Shared) {
  return library&&!library.stale?library.revision:0
}

export function editRule(rule?:Rule) {
  return {
    sku:rule?.sku??'',
    enabled:!!rule?.enabled&&!rule.stale,
    auto_delivery:!!rule?.auto_delivery&&!rule.stale,
    keywords:editKeywords(rule?.policy.keywords),
    welcome:rule?.policy.welcome??'',
    model:rule?.policy.model??'',
    steps:rule?.policy.steps.map(step=>step/100).join(', ')??'',
  }
}
type Form=ReturnType<typeof editRule>

export function readKeywords(words:Keyword[]) {
  const keywords=words
    .map(({word,reply})=>({word:word.trim(),reply:reply.trim()}))
    .filter(({word,reply})=>word||reply)
  if(keywords.length>20)throw new Error('每组最多设置 20 个关键词')
  if(keywords.some(k=>!k.word||k.word.length>40))throw new Error('请为每条回复填写 1 到 40 字的关键词')
  const normalized=keywords.map(k=>k.word.normalize('NFKC').toLowerCase().replace(/\s+/gu,''))
  if(new Set(normalized).size!==keywords.length)throw new Error('同一组的关键词不能重复')
  if(keywords.some(k=>k.reply.length>500))throw new Error('每条回复最多 500 字')
  return keywords
}

export function readPolicy(form:Form):Policy {
  const keywords=readKeywords(form.keywords)
  if(form.welcome.trim().length>500)throw new Error('每条回复最多 500 字')
  const input=form.steps.trim()
  const parts=input?input.split(/[,，]/):[]
  if(parts.length>6)throw new Error('每个规格最多设置 6 轮让价')
  const steps=parts.map(value=>{
    if(!/^\d+(?:\.\d{1,2})?$/.test(value.trim()))throw new Error('每轮填一个金额，最多两位小数，用逗号分隔')
    const amount=toCents(value)
    if(amount<1||amount>100_000_000)throw new Error('每轮让价金额需在 0.01 到 1,000,000 元之间')
    return amount
  })
  const model=form.model.trim()
  if(!/^[A-Za-z0-9._:/-]{0,80}$/.test(model))throw new Error('模型名最多 80 位，仅支持英文字母、数字和 . _ : / -')
  return {keywords,welcome:form.welcome.trim(),steps,model}
}

// The response never contains stored delivery text or codes. Empty input keeps existing stock.
export function deliveryInput(kind:Product['delivery'],content:string) {
  const delivery_text=kind==='text'?content.trim():''
  const codes=kind==='card'?content.split(/\r?\n/).map(x=>x.trim()).filter(Boolean):[]
  if(delivery_text.length>500)throw new Error('交付文字最多 500 字')
  if(codes.length>200||codes.some(s=>s.length>120))throw new Error('一次最多导入 200 条卡密，每条不超过 120 字')
  if(new Set(codes).size!==codes.length)throw new Error('本次导入中有重复卡密，请检查后重试')
  return {delivery_text,codes}
}
