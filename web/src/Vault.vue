<script setup lang="ts">
import {onBeforeUnmount,ref} from 'vue'
import {Download,LockKeyhole,Upload} from 'lucide-vue-next'
import {ask,signedIn,stop,write} from './store'
import {date,previewBackup} from './model'
import {checkKey,previewAssist,seal,unseal,type VaultKind} from './vault'

const props=defineProps<{disabled:boolean}>()
const emit=defineEmits<{working:[value:boolean]}>()
const available=!!globalThis.crypto?.subtle
const loading=ref(false), busy=ref(false), kind=ref<VaultKind>('assist')
const file=ref<HTMLInputElement>(), prefix=ref(''), key=ref(''), repeat=ref('')
const failure=ref(''), result=ref('')
let mounted=true
function wipe(){key.value=repeat.value=''}
onBeforeUnmount(()=>{mounted=false;wipe()})
function active(){return mounted && signedIn.value}
function mode(restore:boolean){
  if(busy.value||restore===loading.value)return
  wipe()
  prefix.value=failure.value=result.value=''
  loading.value=restore
}
async function download(){
  if(repeat.value!==key.value)throw new Error('两次口令不一致，请重新输入。')
  const scope=kind.value
  // Read the original bytes. Parsing and re-encoding simulation JSON would break its checksum.
  const response=await fetch(scope==='assist'?'/api/assist/vault':'/api/backup',
    {cache:'no-store',credentials:'same-origin',redirect:'error',headers:{'X-Requested-With':'fish'}})
  if(!response.ok){
    if(response.status===401)stop()
    const data=await response.json().catch(()=>null)
    throw new Error(typeof data?.detail==='string'?data.detail:'读取备份失败，请刷新后重试。')
  }
  if(!response.headers.get('content-type')?.startsWith('application/json'))
    throw new Error('未取得可用的备份，请检查服务版本。')
  const source=await response.arrayBuffer()
  try{
    if(!active())return
    const blob=await seal(scope,source,key.value)
    if(!active())return
    const link=document.createElement('a')
    link.download='yuban-'+scope+'-'+new Date().toISOString().replace(/[:.]/g,'-')+'.yuban'
    const url=URL.createObjectURL(blob)
    link.href=url
    link.click()
    window.setTimeout(()=>URL.revokeObjectURL(url),30000)
    result.value='已发起加密下载，请确认文件已保存。口令丢失后无法找回。'
  }finally{new Uint8Array(source).fill(0)}
}
async function restore(){
  const source=file.value?.files?.[0]
  if(!source)throw new Error('请选择备份文件。')
  const {kind:scope,data}=await unseal(source,key.value)
  try{
    if(!active())return
    const raw=new TextDecoder('utf-8',{fatal:true}).decode(data)
    if(scope==='assist'){
      const info=previewAssist(raw)
      const rename=prefix.value.trim()
      const message=date(info.created,true)+' · '+info.accounts+' 个辅助档案，'+info.products+' 个规格。'+
        (rename?'统一添加前缀「'+rename+'」。':'')+'将新建暂停的本地档案，保留现有数据。请重新核实授权及商品映射。'
      if(!await ask(message,'确认导入辅助档案？','恢复为暂停档案')||!active())return
      await write('/assist/vault',{confirm:'copy',snapshot:info.snapshot,prefix:rename})
      result.value='已恢复 '+info.accounts+' 个档案和 '+info.products+' 个规格。请到「店铺接入」核对后逐店恢复。'
    }else{
      const info=previewBackup(raw)
      const message=date(info.created,true)+' · '+info.shops+' 家模拟店铺，'+info.orders+' 笔订单。'+
        '将覆盖模拟数据并冻结处理，保留辅助档案。恢复前的模拟数据会留一份明文副本在本机。'
      if(!await ask(message,'确认覆盖模拟数据？','确认恢复模拟数据')||!active())return
      await write('/restore',new File([data],'simulation.json',{type:'application/json'}))
      result.value='已恢复模拟数据，请核对后恢复运行。'
    }
    if(file.value)file.value.value=''
    prefix.value=''
  }finally{new Uint8Array(data).fill(0)}
}
async function submit(){
  if(props.disabled || busy.value || !available)return
  busy.value=true
  emit('working',true)
  failure.value=result.value=''
  try{
    checkKey(key.value)
    if(loading.value)await restore()
    else await download()
  }catch(e){
    failure.value=e instanceof Error?e.message:'操作未完成，请检查文件后重试。'
  }finally{
    wipe()
    busy.value=false
    emit('working',false)
  }
}
</script>
<template>
  <section class="card padded stack compact">
    <div class="row wrap spread">
      <h2 class="row"><LockKeyhole/>加密备份</h2>
      <div v-if="available" class="tabs">
        <button type="button" :disabled="busy||disabled" :aria-pressed="!loading" :class="{chosen:!loading}"
          data-testid="vault-save-mode" @click="mode(false)">导出</button>
        <button type="button" :disabled="busy||disabled" :aria-pressed="loading" :class="{chosen:loading}"
          data-testid="vault-load-mode" @click="mode(true)">恢复</button>
      </div>
    </div>
    <p v-if="!available" class="warning">当前环境无法加密。请在本机地址或可信 HTTPS 页面打开鱼伴。</p>
    <form v-else class="stack compact" @submit.prevent="submit" autocomplete="off">
      <template v-if="loading">
        <label>选择加密备份
          <input type="file" ref="file" required accept=".yuban" data-testid="vault-file" :disabled="busy||disabled">
        </label>
        <p>解密后会先让你确认。辅助档案以暂停的新店铺导入，模拟备份会覆盖模拟数据。</p>
      </template>
      <template v-else>
        <label>备份范围
          <select v-model="kind" data-testid="vault-kind" :disabled="busy||disabled">
            <option value="assist">辅助档案与商品规格</option>
            <option value="simulation">模拟店铺与交易记录</option>
          </select>
        </label>
        <p v-if="kind==='assist'">包含店铺别名、规格及本地价格等模板资料。授权记录和平台映射不会迁移。</p>
        <p v-else>包含模拟店铺、会话、库存及业务记录。辅助档案请另存一份。</p>
      </template>
      <div class="two">
        <label>{{loading?'备份口令':'设置备份口令'}}
          <input type="password" autocomplete="new-password" :disabled="busy||disabled" v-model="key" required
            placeholder="12 至 128 位，单独保管" maxlength="128" data-testid="vault-key">
        </label>
        <label v-if="loading">辅助档案前缀（可选）
          <input v-model="prefix" maxlength="8" data-testid="vault-prefix" :disabled="busy||disabled" placeholder="避免同名，如“副本”">
        </label>
        <label v-else>再次输入口令
          <input type="password" autocomplete="new-password" :disabled="busy||disabled" v-model="repeat" required
            maxlength="128" data-testid="vault-repeat">
        </label>
      </div>
      <small>加解密在浏览器内完成，口令不会发给服务端。仅备份文件加密，本机运行数据仍为明文。</small>
      <p v-if="failure" class="warning" role="alert" data-testid="vault-error">{{failure}}</p>
      <p v-if="result" class="hint" role="status" data-testid="vault-result">{{result}}</p>
      <div>
        <button type="submit" :disabled="busy||disabled" class="btn primary" :data-testid="loading?'vault-load':'vault-save'">
          <Upload v-if="loading"/><Download v-else/>{{busy?'处理中…':loading?'解密并核对':'下载加密备份'}}
        </button>
      </div>
    </form>
  </section>
</template>
<style scoped>
@media(max-width:600px){.two{grid-template-columns:minmax(0,1fr)}}
</style>
