// Version 1 fixes all parameters, including the work factor. File inputs cannot raise it.
export type VaultKind = 'assist' | 'simulation'
const encoder = new TextEncoder()
const magic = encoder.encode('YUBAN01')
const headerSize = 8 + 16 + 12  // magic + scope, salt, AES-GCM IV
const tagSize = 16
const maxSize = {assist:2*1024*1024-1024, simulation:64*1024*1024}
export const maxFileSize = maxSize.simulation + headerSize + tagSize

export function checkKey(value:string) {
  if(value.trim()!==value || value.length<12 || value.length>128)
    throw new Error('请使用 12 至 128 位独立口令，避免首尾空格。')
}

async function derive(value:string, header:Uint8Array<ArrayBuffer>, usage:'encrypt'|'decrypt'){
  if(!globalThis.crypto?.subtle) throw new Error('请在本机地址或可信 HTTPS 页面操作加密备份。')
  checkKey(value)
  const raw=encoder.encode(value)
  try{
    const key=await crypto.subtle.importKey('raw',raw,'PBKDF2',false,['deriveKey'])
    return await crypto.subtle.deriveKey(
      {name:'PBKDF2',hash:'SHA-256',salt:header.subarray(8,24),iterations:600000},
      key,{name:'AES-GCM',length:256},false,[usage])
  }finally{raw.fill(0)}
}

function params(header:Uint8Array<ArrayBuffer>){
  return {name:'AES-GCM',iv:header.subarray(24),additionalData:header,tagLength:128}
}

export async function seal(kind:VaultKind, bytes:ArrayBuffer, value:string):Promise<Blob>{
  if(!bytes.byteLength || bytes.byteLength>maxSize[kind]) throw new Error('备份为空或超过大小限制。')
  const header=crypto.getRandomValues(new Uint8Array(headerSize))
  header.set(magic)
  header[7]=kind==='assist'?1:2
  const key=await derive(value,header,'encrypt')
  const payload=await crypto.subtle.encrypt(params(header),key,bytes)
  return new Blob([header,payload],{type:'application/octet-stream'})
}

export async function unseal(file:Blob,value:string){
  if(file.size>maxFileSize || file.size<=headerSize+tagSize)
    throw new Error('备份大小异常，请检查文件是否完整。')
  const bytes=await file.arrayBuffer()
  const header=new Uint8Array(bytes,0,headerSize)
  if(!magic.every((b,i)=>header[i]===b) || ![1,2].includes(header[7]))
    throw new Error('请选择鱼伴导出的 .yuban 加密文件。旧版 JSON 请使用下方的模拟备份。')
  const kind:VaultKind=header[7]===1?'assist':'simulation'
  if(file.size>maxSize[kind]+headerSize+tagSize) throw new Error('文件超过备份大小限制。')
  const key=await derive(value,header,'decrypt')
  try{
    const data=await crypto.subtle.decrypt(params(header),key,new Uint8Array(bytes,headerSize))
    return {kind,data}
  }catch{
    throw new Error('口令不正确或文件已损坏，未导入任何数据。')
  }
}

export function previewAssist(raw:string){
  try{
    const snapshot=JSON.parse(raw)
    if(snapshot?.format!=='yuban-assist/1' || typeof snapshot.created!=='string' ||
       !Number.isFinite(Date.parse(snapshot.created)) || !Array.isArray(snapshot.accounts) ||
       !snapshot.accounts.length || snapshot.accounts.length>256) throw new Error()
    let products=0
    for(const account of snapshot.accounts){
      if(typeof account?.name!=='string'||!Array.isArray(account.products)||account.products.length>5000)
        throw new Error()
      products+=account.products.length
    }
    return {snapshot,created:snapshot.created as string,accounts:snapshot.accounts.length as number,products}
  }catch{
    throw new Error('档案格式或版本不兼容，请选择有效的辅助档案备份。')
  }
}
