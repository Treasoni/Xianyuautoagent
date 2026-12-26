<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {Search,Download,ReceiptText} from 'lucide-vue-next'
import {state,revision,shop,shopName,auditTarget,request,error,openOrder} from './store'
import {routeShop,matches,date,experts,levels,type Audit} from './model'
const usage=ref(false),q=ref(''),level=ref(''),kind=ref(''),start=ref(''),end=ref(''),expert=ref(''),page=ref(1)
const rows=ref<Audit[]>([]),total=ref(0),busy=ref(false)
const params=computed(()=>new URLSearchParams({shop_id:shop.value,q:q.value,kind:kind.value,level:level.value,start:start.value,end:end.value}).toString())
const calls=computed(()=>routeShop(state.value.usage,shop.value).filter(m=>(!expert.value||expert.value===m.expert)&&matches(q.value,m.model,m.error,shopName(m.shop_id))&&(!start.value||m.created_at.slice(0,10)>=start.value)&&(!end.value||m.created_at.slice(0,10)<=end.value)))
const count=computed(()=>usage.value?calls.value.length:total.value)
const tokens=(k:'input_tokens'|'output_tokens')=>calls.value.reduce((acc,m)=>acc+(m[k]??0),0).toLocaleString()
function clear(){q.value=level.value=kind.value=start.value=end.value=expert.value='';page.value=1}
watch(auditTarget,value=>{if(value){usage.value=false;clear();q.value=value;auditTarget.value=''}},{immediate:true})
watch([params,expert,usage],()=>page.value=1)
watch([params,page,revision,usage],(_,__,cleanup)=>{
  if(usage.value){busy.value=false;return}
  let stale=false
  busy.value=true
  const timer=window.setTimeout(async()=>{
    try{
      const r=await request<{items:Audit[];total:number}>('/audit?'+params.value+'&page='+page.value)
      if(!stale){ rows.value=r.items;total.value=r.total }
    }catch(e){if(!stale){rows.value=[];total.value=0;error(e)}}
    finally{if(!stale)busy.value=false}
  },200)
  cleanup(()=>{stale=true;clearTimeout(timer)})
},{immediate:true})
</script>
<template>
<div class="stack">
  <div class="heading"><div><h1>日志中心</h1><p>日期筛选采用 UTC，时间显示为浏览器本地时间。</p></div><a v-if="!usage" class="btn" :href="'/api/audit/exports?'+params" download><Download/>导出筛选结果</a></div>
  <div class="tabs"><button :class="{chosen:!usage}" @click="usage=false;clear()">操作记录</button><button :class="{chosen:usage}" @click="usage=true;clear()">模型用量</button></div>
  <section class="card">
    <div class="toolbar">
      <label class="finder"><Search/><input type="search" v-model="q" aria-label="搜索日志" :placeholder="usage?'模型、店铺或错误':'订单号、类别或详情'"></label>
      <template v-if="!usage">
        <select v-model="level" aria-label="筛选级别"><option value="">全部级别</option><option v-for="(v,k) in levels" :key="k" :value="k">{{v}}</option></select>
        <input class="short" list="types" v-model.trim="kind" aria-label="按类别筛选" placeholder="类别">
        <datalist id="types"><option v-for="k in new Set(state.audit.map(x=>x.kind))" :key="k">{{k}}</option></datalist>
      </template>
      <select v-else v-model="expert" aria-label="按专家筛选"><option value="">全部专家</option><option v-for="(v,k) in experts" :key="k" :value="k">{{v}}</option></select>
      <input type="date" aria-label="起始日期" :max="end" v-model="start"><span>至</span><input type="date" aria-label="截止日期" :min="start" v-model="end">
      <button class="text" @click="clear">重置</button>
    </div>
    <div v-if="usage" class="hint">成功 {{calls.filter(c=>c.ok).length}} 次 · 已知输入 {{tokens('input_tokens')}} / 输出 {{tokens('output_tokens')}} Token · 未返回用量显示为 —</div>
    <div class="table-wrap" v-if="count">
      <table class="records" v-if="!usage">
        <thead><tr><th>时间 / 店铺</th><th>级别</th><th>类别</th><th>操作详情</th><th>关联订单</th></tr></thead>
        <tbody><tr v-for="r in rows" :key="r.id"><td>{{date(r.created_at,true)}}<small>{{shopName(r.shop_id)}}</small></td>
          <td><span class="chip" :class="r.level==='info'?'muted':r.level==='warn'?'amber':'red'">{{levels[r.level]}}</span></td>
          <td>{{r.kind}}</td><td>{{r.detail}}</td><td><button v-if="r.order_id" class="text" @click="openOrder(r.order_id)">{{r.order_id.slice(-8)}}</button></td>
        </tr></tbody>
      </table>
      <table class="records" v-else>
        <thead><tr><th>时间 / 店铺</th><th>模型</th><th>专家</th><th>输入 / 输出</th><th>状态</th></tr></thead>
        <tbody><tr v-for="r in calls.slice((page-1)*50,page*50)" :key="r.id"><td>{{date(r.created_at,true)}}<small>{{shopName(r.shop_id)}}</small></td>
          <td>{{r.model}}</td><td>{{experts[r.expert]||r.expert}}</td><td>{{r.input_tokens??'—'}} / {{r.output_tokens??'—'}}</td>
          <td>{{r.ok?'成功':'失败'}}<small v-if="r.error">{{r.error}}</small></td>
        </tr></tbody>
      </table>
    </div>
    <div class="empty" v-else><ReceiptText/>{{busy?'加载中…':'暂无匹配记录'}}</div>
    <div class="toolbar" v-if="count>50||page>1"><small>共 {{count}} 条 · 第 {{page}} 页</small><button class="btn push" :disabled="page<=1" @click="page--">上一页</button><button class="btn" :disabled="page*50>=count" @click="page++">下一页</button></div>
  </section>
</div>
</template>
