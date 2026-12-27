<script setup lang="ts">
import {ref,onMounted} from 'vue'
import {Download,Upload,ShieldCheck,DatabaseBackup,History,RotateCcw} from 'lucide-vue-next'
import {state,request,write,ask,useTask,go} from './store'
import {date,previewBackup} from './model'
import Vault from './Vault.vue'
const {busy,run}=useTask()
const working=ref(false)
const file=ref<HTMLInputElement>(),confirm=ref('')
const health=ref('正在检查服务')
onMounted(async()=>{
  try{
    const {version,status}=await request<{version:string;status:string}>('/health')
    health.value='鱼伴 v'+version+' · '+(status==='ok'?'服务正常':'服务状态异常')
  }catch{health.value='服务状态未知'}
})
function restore(){
  const f=file.value?.files?.[0]
  if(!f)return
  run(async()=>{
    if(f.size>64*1024*1024)throw new Error('备份文件大小不能超过 64 MB')
    const info=previewBackup(await f.text())
    const summary=info.format+' · '+date(info.created,true)+' · '+info.shops+' 家店铺、'+info.orders+' 笔订单。'
    if(!await ask(summary+'将用 '+f.name+' 覆盖当前业务数据。请保存备份，恢复后需核对并重新启用外部配置。','确认从文件恢复？','确认恢复'))return
    await write('/restore',f,'已恢复，核对后可继续运行')
    if(file.value)file.value.value=''
  })
}
function unfreeze(){
  run(async()=>{
    if(await ask('确认已核对库存和订单？历史暂停的订单仍需单独处理。','恢复自动处理？','恢复运行'))await write('/unfreeze',{},'已恢复运行')
  })
}
function reset(){
  run(async()=>{
    if(confirm.value!=='RESET'||!await ask('将删除 '+state.value.shops.length+' 家店铺、'+state.value.orders.length+' 笔订单、'+state.value.conversations.length+' 个会话以及库存、模型和通知配置，恢复初始样例。该操作无法撤销。','确定清空演练数据？','清空并重置'))return
    await write('/reset',{confirm:confirm.value},'已重置为演练样例')
    confirm.value=''
    go('home')
  })
}
</script>
<template>
<div class="stack settings">
  <div class="heading"><div><h1>系统设置</h1><p>辅助档案和模拟交易分别备份，完整迁移时请停服并保管整个数据目录。</p></div><span class="chip muted">{{health}}</span></div>
  <div class="card padded stack compact" v-if="state.frozen">
    <h2 class="row"><ShieldCheck/>恢复后核对</h2><p>当前有 {{state.shops.length}} 家店铺、{{state.pools.length}} 个库存池和 {{state.orders.length}} 笔订单。请核对后恢复运行，模型和通知需重新启用。</p>
    <div class="row wrap"><button class="btn" @click="go('orders')">核对订单</button><button class="btn" @click="go('pools')">核对库存</button>
      <button class="btn primary" data-testid="unfreeze" :disabled="busy||working" @click="unfreeze">恢复自动处理</button></div>
  </div>
  <Vault :disabled="busy" @working="working=$event"/>
  <div class="card padded stack compact">
    <h2 class="row"><DatabaseBackup/>模拟备份 · 明文 JSON</h2><p>仅用于兼容旧版，包含模拟店铺、会话、库存和业务记录。请保存在私人目录，勿上传至代码仓库。</p>
    <div><a class="btn" href="/api/backup" data-testid="backup" download="fish-backup.json"><Download/>下载明文备份</a></div>
  </div>
  <form class="card padded stack compact" @submit.prevent="restore">
    <h2 class="row"><History/>从 JSON 恢复模拟数据</h2><p>恢复会覆盖模拟数据并暂停自动处理，辅助档案保持不变。</p>
    <div class="row wrap"><input ref="file" type="file" class="fill" aria-label="选择备份文件" data-testid="restore-file" required accept=".json,application/json"><button class="btn" data-testid="restore" :disabled="busy||working"><Upload/>导入备份</button></div>
  </form>
  <form class="card padded stack compact" @submit.prevent="reset">
    <h2 class="row"><RotateCcw/>重置演练</h2><p>删除当前业务数据与自定义配置，重新生成示例店铺和商品。管理员密码保持不变。</p>
    <small>涉及全部店铺 · {{state.shops.length}} 家店铺，{{state.orders.length}} 笔订单，{{state.conversations.length}} 个会话，{{state.pools.length}} 个库存池。</small>
    <div class="row wrap"><input class="fill" aria-label="重置确认" autocomplete="off" placeholder="输入 RESET 以确认" v-model="confirm"><button class="btn danger" :disabled="busy||working||confirm!=='RESET'">重置演练数据</button></div>
  </form>
</div>
</template>
