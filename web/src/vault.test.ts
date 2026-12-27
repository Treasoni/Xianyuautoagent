import {describe,expect,it} from 'vitest'
import {checkKey,maxFileSize,previewAssist,seal,unseal,type VaultKind} from './vault'

const phrase='本机虚构备份测试专用'.repeat(2)
const sample=JSON.stringify({format:'yuban-assist/1',created:'2026-01-03T16:00:00Z',
  accounts:[{name:'春日小铺',products:[{name:'杯垫'}]}]})
const raw=new TextEncoder().encode(sample)

describe('本地加密备份',()=>{
  it.each<VaultKind>(['assist','simulation'])('加密 %s 备份并完整还原原始字节',async kind=>{
    const file=await seal(kind,raw.buffer,phrase)
    expect(await file.text()).not.toContain('春日小铺')
    expect(await file.text()).not.toContain(phrase)
    const opened=await unseal(file,phrase)
    expect(opened.kind).toBe(kind)
    expect(new Uint8Array(opened.data)).toEqual(raw)
  })
  it('重复备份使用不同随机值，口令不符和受损内容无法还原',async()=>{
    const file=await seal('assist',raw.buffer,phrase)
    const another=await seal('assist',raw.buffer,phrase)
    expect(new Uint8Array(await file.arrayBuffer())).not.toEqual(new Uint8Array(await another.arrayBuffer()))
    await expect(unseal(file,phrase+'错')).rejects.toThrow('口令不正确')
    const bytes=new Uint8Array(await file.arrayBuffer())
    bytes[7]=2
    await expect(unseal(new Blob([bytes]),phrase)).rejects.toThrow('文件已损坏')
    bytes[7]=1
    bytes[bytes.length-1]^=1
    await expect(unseal(new Blob([bytes]),phrase)).rejects.toThrow('文件已损坏')
  })
  it('拒绝短口令、无效文件和超限文件',async()=>{
    expect(()=>checkKey(' '.repeat(20))).toThrow()
    expect(()=>checkKey('短口令')).toThrow()
    expect(()=>checkKey('字'.repeat(129))).toThrow()
    await expect(unseal(new Blob([sample]),phrase)).rejects.toThrow('.yuban')
    await expect(unseal({size:maxFileSize+1} as Blob,phrase)).rejects.toThrow('大小异常')
    await expect(unseal(new Blob(),phrase)).rejects.toThrow('大小异常')
  })
  it('档案预览不混用交易备份',()=>{
    expect(previewAssist(sample)).toMatchObject({accounts:1,products:1})
    expect(()=>previewAssist(sample.replace('yuban-assist/1','fish/1'))).toThrow('不兼容')
    expect(()=>previewAssist('{}')).toThrow('不兼容')
  })
})
