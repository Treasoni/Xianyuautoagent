<script setup lang="ts">
import {computed} from 'vue'
import {ArrowUpRight, ArrowRight, CheckCircle2, Plus, FlaskConical, ShoppingBag, MessagesSquare, ClipboardCheck, PackageOpen, CircleDollarSign, Store} from 'lucide-vue-next'
import {state,shop,orders,dialogs,skus,todos,go,skuName,shopName,openOrder,timestamp} from './store'
import {summary,date,money} from './model'
const today=computed(()=>new Date(timestamp.value))
const todayOrders=computed(()=>orders.value.filter(o=>new Date(o.created_at).toDateString()===today.value.toDateString()))
const amount=computed(()=>todayOrders.value.reduce((s,o)=>s+(o.payment==='paid'?o.amount:0),0))
const stats=computed(()=>[
  {title:'待处理提醒',count:todos.value.length,icon:ClipboardCheck,link:'notices',color:'amber'},
  {title:'买家会话',count:dialogs.value.length,icon:MessagesSquare,link:'chat',color:'blue'},
  {title:'今日模拟订单',count:todayOrders.value.length,icon:ShoppingBag,link:'orders',color:'purple'},
  {title:'今日模拟成交额',count:money(amount.value),icon:CircleDollarSign,link:'orders',color:'mint'}
])
const shops=computed(()=>state.value.shops.filter(s=>!shop.value||s.id===shop.value))
</script>
<template>
<div class="stack">
  <section class="hero">
    <div><div class="eyebrow">{{today.toLocaleDateString('zh-CN',{month:'long',day:'numeric',weekday:'long'})}}</div>
    <h1>欢迎回来，管理员</h1>
    <p>已启用 {{shops.filter(s=>s.enabled).length}} 家模拟店铺，共有 {{skus.length}} 个商品规格。</p>
    <button class="btn lime" data-testid="start-sim" @click="go('sim')"><FlaskConical/>开始模拟交易<ArrowRight/></button></div>
    <img src="/sea.svg" alt="">
  </section>
  <div class="metrics">
    <button class="card metric" v-for="item in stats" :key="item.title" @click="go(item.link)">
      <div class="row"><span class="tile" :class="item.color"><component :is="item.icon"/></span>{{item.title}}<ArrowUpRight class="push"/></div>
      <strong>{{item.count}}</strong>
    </button>
  </div>
  <div class="home-grid">
    <section class="card">
      <div class="section-title"><h2>待办事项</h2><button class="text" @click="go('notices')">查看全部 <ArrowRight/></button></div>
      <template v-if="todos.length">
        <button v-for="n in todos.slice(0,4)" class="list-item" :key="n.id" @click="n.order_id?openOrder(n.order_id):go('notices')">
          <i class="point" :class="n.level"/><div class="fill"><b class="clamp">{{n.detail}}</b><small>{{shopName(n.shop_id)}} · {{date(n.created_at)}}</small></div><ArrowRight/>
        </button>
      </template>
      <div v-else class="empty"><CheckCircle2/>暂无待处理提醒<small>需要你介入的事项会在这里汇总</small></div>
    </section>
    <section class="card">
      <div class="section-title"><h2>店铺概览</h2><button class="text" @click="go('shops')">管理店铺 <ArrowRight/></button></div>
      <div class="list-item" v-for="s in shops.slice(0,4)" :key="s.id">
        <span class="tile mint"><Store/></span>
        <div class="fill"><b>{{s.name}}</b><small>{{skus.filter(k=>k.shop_id===s.id).length}} 个规格 · {{dialogs.filter(d=>d.shop_id===s.id).length}} 个会话</small></div>
        <span class="chip" :class="s.enabled?'mint':'muted'">{{s.enabled?'已启用':'已停用'}}</span>
      </div>
      <div class="empty" v-if="!shops.length"><Store/>还没有模拟店铺 <button class="text" @click="go('shops')"><Plus/>添加店铺</button></div>
    </section>
  </div>
  <section class="card">
    <div class="section-title"><h2>近期订单</h2><button class="text" @click="go('orders')">全部订单 <ArrowRight/></button></div>
    <button class="list-item" v-for="o in orders.slice(0,5)" :key="o.id" @click="openOrder(o)">
      <span class="tile muted"><ShoppingBag/></span><div class="fill"><b>{{skuName(o.sku_id)}}</b><small>{{o.buyer}} · {{shopName(o.shop_id)}} · {{date(o.created_at)}}</small></div>
      <b>{{money(o.amount)}}</b><span class="chip muted">{{summary(o)}}</span><ArrowRight/>
    </button>
    <div v-if="!orders.length" class="empty"><PackageOpen/>暂无订单<button class="text" @click="go('sim')">模拟一笔交易 <ArrowRight/></button></div>
  </section>
</div>
</template>
