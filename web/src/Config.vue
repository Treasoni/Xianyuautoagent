<script setup lang="ts">
import {computed,ref} from 'vue'
import {ElDialog} from 'element-plus'
import {Plus,Bell,Bot,Check,CheckCircle2,Settings2} from 'lucide-vue-next'
import {state,shop,shopName,notices,todos,openOrder,useTask,route,write,ask,success} from './store'
import {experts,channels,levels,routeShop,date,type Profile,type Channel} from './model'
const {busy,run}=useTask()
const models=route.value==='models'
const profiles=computed(()=>routeShop(state.value.models,shop.value))
const destinations=computed(()=>routeShop(state.value.channels,shop.value))
const tab=ref('待处理'),level=ref(''),show=ref(false),preview=ref(''),sending=ref<Channel>()
const list=computed(()=>notices.value.filter(n=>!!n.resolved===(tab.value==='已处理')&&(!level.value||n.level===level.value)))
const model=ref<Profile>(),channel=ref<Channel>(),events=ref<string[]>([])
function editModel(m?:Profile){
  model.value=m?{...m,enabled:!!m.enabled}:{id:'',shop_id:shop.value,expert:'all',enabled:false,key_env:'',base_url:'http://127.0.0.1:11434/v1',name:'',model:''}
  show.value=true
}
function editChannel(c?:Channel){
  channel.value=c?{...c,enabled:!!c.enabled}:{id:'',shop_id:shop.value,kind:'wecom',enabled:false,target_env:'',events:'warn,critical'}
  events.value=channel.value.events.split(',')
  show.value=true
}
function save(){
  run(async()=>{
    if(models&&model.value){
      const m=model.value
      if(m.enabled&&!await ask('将按需向 '+m.base_url+' 发送脱敏后的咨询信息，远程调用可能产生费用。','启用模型？','启用并保存'))return
      await write('/models',{...m,id:m.id||undefined},'模型配置已保存')
    }else if(channel.value){
      const c=channel.value
      if(!events.value.length)throw new Error('请选择至少一个提醒级别')
      if(c.enabled&&!await ask('将根据提醒级别实际发送通知，请先核对服务器端 '+c.target_env+' 的接收目标。','启用通知渠道？','启用并保存'))return
      await write('/channels',{...c,events:events.value.join(',')},'渠道已保存')
    }
    show.value=false
  })
}
function test(m:Profile){
  run(async()=>{
    if(!await ask('将向 '+m.base_url+' 发送测试请求，可能产生费用。','测试模型连接？','发送测试'))return
    const result=await write<{ok:boolean;message:string}>('/models/'+m.id+'/test',{})
    if(!result.ok)throw new Error(result.message)
    success(result.message)
  })
}
function notify(c:Channel,send=false){
  run(async()=>{
    if(send&&!await ask('将实际发送至 '+c.target_env+' 配置的接收目标。','发送测试通知？','确认发送'))return
    const result=await write<{preview:string;sent:boolean}>('/channels/'+c.id+'/test',{send})
    if(result.sent){success('测试通知已发送');preview.value=''}
    else {sending.value=c;preview.value=result.preview}
  })
}
</script>
<template>
<div class="stack">
  <template v-if="models">
    <div class="heading"><div><h1>模型配置</h1><p>按专家和店铺分配兼容 OpenAI 的本地或云端模型。</p></div><button class="btn primary" @click="editModel()"><Plus/>添加模型</button></div>
    <div class="hint row"><Bot/>优先匹配指定专家，同类配置优先使用当前店铺。未启用模型时使用本地规则演练。</div>
    <div class="grid-cards">
      <section class="card padded stack compact" v-for="m in profiles" :key="m.id">
        <div class="row"><span class="tile mint"><Bot/></span><h2 class="fill">{{m.name}}</h2><span class="chip" :class="m.enabled?'mint':'muted'">{{m.enabled?'已启用':'已停用'}}</span></div>
        <dl class="pairs"><dt>适用范围</dt><dd>{{shopName(m.shop_id)}} · {{experts[m.expert]}}</dd><dt>模型</dt><dd>{{m.model}}</dd><dt>接口地址</dt><dd>{{m.base_url}}</dd><dt>密钥变量</dt><dd>{{m.key_env||'本地免密'}}</dd></dl>
        <div class="row"><button class="btn" @click="editModel(m)">编辑</button><button class="text push" :disabled="busy||state.frozen" @click="test(m)">测试连接</button></div>
      </section>
    </div>
    <section class="card empty" v-if="!profiles.length"><Bot/>当前使用本地规则演练<small>添加并启用模型后，匹配的专家将调用模型。</small></section>
  </template>
  <template v-else>
    <div class="heading"><div><h1>通知与待办</h1><p>集中处理异常提醒，按需设置外部推送。</p></div><button v-if="tab==='通知渠道'" class="btn primary" @click="editChannel()"><Plus/>添加渠道</button></div>
    <div class="tabs"><button v-for="t in ['待处理','已处理','通知渠道']" :class="{chosen:tab===t}" :key="t" @click="tab=t">{{t}}{{t==='待处理'?' '+todos.length:''}}</button></div>
    <template v-if="tab==='通知渠道'">
      <div class="grid-cards">
        <section class="card padded stack compact" v-for="c in destinations" :key="c.id">
          <div class="row"><span class="tile mint"><Bell/></span><h2 class="fill">{{channels[c.kind]}}</h2><span class="chip" :class="c.enabled?'mint':'muted'">{{c.enabled?'已启用':'已停用'}}</span></div>
          <p>{{shopName(c.shop_id)}} · {{c.events.split(',').map(k=>levels[k]).join(' / ')}}</p>
          <code>{{c.target_env}}</code>
          <div class="row"><button class="btn" @click="editChannel(c)">编辑</button><button class="text push" :disabled="busy" @click="notify(c)">预览与测试</button></div>
        </section>
      </div>
      <div v-if="!destinations.length" class="card empty"><Settings2/>还没有外部通知渠道<small>未配置渠道时，所有提醒仍会保留在工作台。</small></div>
    </template>
    <section v-else class="card">
      <div class="section-title"><h2>{{list.length}} 条提醒</h2><select v-model="level" aria-label="提醒级别"><option value="">全部级别</option><option v-for="(v,k) in levels" :value="k" :key="k">{{v}}</option></select></div>
      <div v-for="n in list" :key="n.id" class="list-item wrap">
        <i class="point" :class="n.level"/><div class="fill"><b>{{n.detail}}</b><small>{{levels[n.level]}} · {{shopName(n.shop_id)}} · {{date(n.created_at,true)}} · 共 {{n.count}} 次</small></div>
        <button v-if="n.order_id" class="text" @click="openOrder(n.order_id)">查看订单</button>
        <button v-if="!n.resolved" class="btn" :disabled="busy||state.frozen" @click="run(()=>write('/notices/'+n.id+'/resolve',{},'提醒已处理，关联订单仍需单独操作'))"><Check/>标记已处理</button>
      </div>
      <div v-if="!list.length" class="empty"><CheckCircle2/>没有符合条件的提醒</div>
    </section>
  </template>
  <ElDialog v-model="show" :title="models?'模型配置':'通知渠道'" width="min(94vw,540px)" append-to-body :close-on-click-modal="false" destroy-on-close>
    <form class="stack compact" @submit.prevent="save">
      <template v-if="models&&model">
        <label>配置名称<input required maxlength="80" v-model.trim="model.name" placeholder="例如 本地客服"></label>
        <div class="two">
          <label>适用店铺<select v-model="model.shop_id"><option value="">全部店铺</option><option v-for="s in state.shops" :key="s.id" :value="s.id">{{s.name}}</option></select></label>
          <label>适用专家<select v-model="model.expert"><option v-for="(v,k) in experts" :key="k" :value="k">{{v}}</option></select></label>
        </div>
        <label>接口根地址<input type="url" required maxlength="300" v-model.trim="model.base_url" placeholder="https://api.openai.com/v1"><small>远程接口使用 HTTPS，本机模型可使用回环地址。</small></label>
        <label>模型 ID<input required v-model.trim="model.model" maxlength="120" placeholder="例如 qwen3:8b"></label>
        <label>密钥环境变量名<input v-model.trim="model.key_env" pattern="FISH_MODEL_[A-Z0-9_]+" maxlength="100" placeholder="FISH_MODEL_PRIMARY" autocomplete="off"><small>仅填写服务器端变量名，勿粘贴密钥。本机免密可留空。</small></label>
        <label class="check"><input type="checkbox" v-model="model.enabled">启用模型</label>
      </template>
      <template v-else-if="channel">
        <label>通知渠道<select v-model="channel.kind"><option v-for="(v,k) in channels" :key="k" :value="k">{{v}}</option></select></label>
        <label>适用店铺<select v-model="channel.shop_id"><option value="">全部店铺</option><option v-for="s in state.shops" :key="s.id" :value="s.id">{{s.name}}</option></select></label>
        <label>接收目标环境变量名<input required v-model.trim="channel.target_env" pattern="FISH_NOTIFY_[A-Z0-9_]{1,60}" placeholder="FISH_NOTIFY_MAIN" autocomplete="off"><small>请在服务器中配置接收目标，此处只填写变量名。</small></label>
        <div class="row wrap">提醒级别<label class="check" v-for="(v,k) in levels" :key="k"><input type="checkbox" :value="k" v-model="events">{{v}}</label></div>
        <label class="check"><input type="checkbox" v-model="channel.enabled">启用真实通知</label>
      </template>
      <div class="row push"><button class="btn" type="button" @click="show=false">取消</button><button class="btn primary" :disabled="busy||state.frozen">保存</button></div>
    </form>
  </ElDialog>
  <ElDialog :model-value="!!preview" title="测试通知预览" append-to-body width="min(94vw,450px)" @close="preview=''">
    <div class="stack"><p>{{preview}}</p><small>当前仅预览。启用渠道后可实际发送测试。</small>
      <div class="row push"><button class="btn" @click="preview=''">关闭</button><button class="btn primary" v-if="sending?.enabled" :disabled="busy||state.frozen" @click="notify(sending,true)">发送测试</button></div>
    </div>
  </ElDialog>
</div>
</template>
