<script setup lang="ts">
import {computed} from 'vue'
import {ArrowUpRight, ArrowRight, CheckCircle2, Plus, FlaskConical, ShoppingBag, MessagesSquare, ClipboardCheck, PackageOpen, CircleDollarSign, Store} from 'lucide-vue-next'
import {state,shop,orders,dialogs,skus,todos,go,skuName,shopName,openOrder,timestamp} from './store'
import {summary,date,money} from './model'
import {BookOpenCheck,MessageSquareText} from 'lucide-vue-next'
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
    <h1>今天从哪里开始？</h1>
    <p>扫码登录后，最多同时接待 3 位买家。<br>分会话核对建议、开启自动回复或接管。</p>
    <button class="btn lime" data-testid="start-assist" @click="go('assist')"><MessageSquareText/>个人卖家助手<ArrowRight/></button></div>
    <img src="/sea.svg" alt="">
  </section>
  <div class="entry-links">
    <button class="card start-link" data-testid="start-readonly" @click="go('readonly')">
      <span class="tile mint"><ClipboardCheck/></span>
      <span class="fill"><b>只读核对</b><small>对照商品规格、实付金额和售后状态</small></span><ArrowRight/>
    </button>
    <button class="card start-link" data-testid="start-access" @click="go('access')">
      <span class="tile blue"><BookOpenCheck/></span>
      <span class="fill"><b>店铺接入</b><small>核实渠道和权限，管理授权材料记录</small></span><ArrowRight/>
    </button>
    <button class="card start-link" data-testid="start-sim" @click="go('sim')">
      <span class="tile mint"><FlaskConical/></span>
      <span class="fill"><b>开始模拟交易</b><small>用示例商品练习咨询、议价、付款和发货</small></span><ArrowRight/>
    </button>
  </div>
  <div class="heading"><h2>模拟店铺概览</h2><small>已启用 {{shops.filter(s=>s.enabled).length}} 家 · {{skus.length}} 个商品规格</small></div>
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
<style scoped>
.entry-links{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:15px}
.start-link{display:flex;align-items:center;gap:15px;padding:19px 21px;text-align:left}
.start-link:hover{border-color:#88c2b1;background:#fbfffe}
.start-link b{font-size:16px}.start-link small{margin-top:3px;font-size:13px}
.start-link>svg{color:var(--brand)}
@media(max-width:760px){.entry-links{grid-template-columns:1fr;gap:10px}.start-link{padding:14px;gap:10px}.start-link small{font-size:12px}}
</style>
