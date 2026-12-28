import { computed, ref, shallowRef } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { routeShop, type Snapshot, type Order } from './model'
import type { Account } from './assist'

const empty:Snapshot = {shops:[],skus:[],pools:[],orders:[],conversations:[],messages:[],models:[],usage:[],quotes:[],notices:[],channels:[],audit:[],frozen:false}
export const state=shallowRef<Snapshot>(empty)
export const shop=ref('')
export const activeAccount=shallowRef<Account>()
export const ready=ref(false)
export const signedIn=ref(false)
export const setup=ref(false)
export const connection=ref<'loading'|'live'|'reconnecting'>('loading')
export const modalOrder=ref('')
export const route=ref(location.hash.slice(1)||'home')
export const revision=ref(0)
export const timestamp=ref(Date.now())
export const targetDialog=ref('')
export const targetSKU=ref('')
export const auditTarget=ref('')
export const orders=computed(()=>routeShop(state.value.orders,shop.value))
export const skus=computed(()=>routeShop(state.value.skus,shop.value))
export const notices=computed(()=>routeShop(state.value.notices,shop.value))
export const todos=computed(()=>notices.value.filter(n=>!n.resolved))
export const dialogs=computed(()=>routeShop(state.value.conversations,shop.value))
export const activeOrder=computed(()=>state.value.orders.find(o=>o.id===modalOrder.value))
export const shopName=(id:string)=>state.value.shops.find(x=>x.id===id)?.name || id || '全部店铺'
export const skuName=(id:string)=> {
  const s=state.value.skus.find(x=>x.id===id)
  return s?[s.product,s.name].filter(Boolean).join(' · '):id
}
export function id() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('')
}
export function go(page:string) {location.hash=page}
export function openOrder(row:Order|string){ modalOrder.value=typeof row==='string'?row:row.id }
export function trace(id:string){modalOrder.value='';auditTarget.value=id;go('audit')}
export function error(e:unknown){ElMessage.error(e instanceof Error?e.message:'操作失败，请稍后重试')}
let toast:ReturnType<typeof ElMessage>|undefined
export function success(s:string){
  toast?.close()
  toast=ElMessage({type:'success',message:s,duration:1750,grouping:true,customClass:'success-toast'})
}
export async function ask(message:string,title='确认操作',button='确认',customClass=''){
  try{
    await ElMessageBox.confirm(message,title,{confirmButtonText:button,cancelButtonText:'取消',closeOnClickModal:false,distinguishCancelAndClose:true,customClass})
    return true
  }catch{return false}
}
export function useTask(){
  const busy=ref(false)
  async function run(fn:()=>Promise<unknown>){
    if(busy.value)return
    busy.value=true
    try{await fn()}catch(e){error(e)}finally{busy.value=false}
  }
  return {busy,run}
}

let stream:EventSource|undefined
let interval:number|undefined
let seq=0
let applied=0
let session=0
export async function request<T>(path:string,data?:unknown):Promise<T>{
  const binary=data instanceof File
  const response=await fetch('/api'+path,{
    method:data===undefined?'GET':'POST',
    body:binary?data:data===undefined?undefined:JSON.stringify(data),
    credentials:'same-origin',cache:'no-store',
    headers:{'X-Requested-With':'fish',...data!==undefined?{'Content-Type':binary?'application/octet-stream':'application/json'}:{}}
  })
  const result=await response.json().catch(()=>null)
  if(!response.ok){
    if(response.status===401 && signedIn.value) stop()
    const message=result?.detail
    throw new Error(typeof message==='string'?message:message?.[0]?.msg||'请求未完成（'+response.status+'）')
  }
  return result
}
export async function refresh(){
  const index=++seq, previous=session
  const value=await request<Snapshot>('/state')
  if(index<applied||session!==previous) return
  state.value={...empty,...value}
  if(shop.value&&!value.shops.some(s=>s.id===shop.value))shop.value=''
  applied=index
  revision.value++
}
export async function write<T=unknown>(path:string,data:unknown={},message=''):Promise<T>{
  const result=await request<T>(path,data)
  try{await refresh()}catch{ElMessage.warning('已提交，加载最新状态失败，请刷新核对')}
  if(message) success(message)
  return result
}
export function stop(){
  session++
  stream?.close()
  window.clearInterval(interval)
  signedIn.value=false
  activeAccount.value=undefined
  ready.value=true
  modalOrder.value=targetDialog.value=targetSKU.value=auditTarget.value=shop.value=''
  state.value=empty
}
export async function boot(){
  const auth=await request<{setup:boolean;authenticated:boolean}>('/auth')
  setup.value=auth.setup
  if(auth.authenticated){
    await refresh()
    signedIn.value=true
    connection.value='loading'
    stream?.close()
    stream=new EventSource('/api/stream')
    let timer:number|undefined
    const sync=()=>{ if(signedIn.value)refresh().catch(()=>connection.value='reconnecting') }
    stream.onopen=()=>{connection.value='live';sync()}
    stream.onmessage=()=>{window.clearTimeout(timer);timer=window.setTimeout(sync,220)}
    stream.onerror=()=>{connection.value='reconnecting'}
    window.clearInterval(interval)
    interval=window.setInterval(()=>{timestamp.value=Date.now();if(connection.value!=='live')sync()},10000)
  }else stop()
  ready.value=true
}
