<script setup lang="ts">
import {computed,ref} from 'vue'
import {Search,ArrowRight,FlaskConical,ClipboardList} from 'lucide-vue-next'
import {openOrder,orders,go,shopName,skuName} from './store'
import {date,deliveries,payments,statuses,summary,matches,money} from './model'
const q=ref(''),status=ref(''),paid=ref(''),delivery=ref('')
const filtered=computed(()=>orders.value.filter(o=>(!status.value||o.status===status.value)&&(!paid.value||o.payment===paid.value)&&(!delivery.value||o.delivery===delivery.value)&&matches(q.value,o.id,o.buyer,skuName(o.sku_id),shopName(o.shop_id))))
</script>
<template>
  <div class="stack">
    <div class="heading"><div><h1>订单管理</h1><p>查看 {{filtered.length}} 笔模拟订单，核对付款、出库和交付结果。</p></div><button class="btn primary" @click="go('sim')"><FlaskConical/>模拟下单</button></div>
    <section class="card">
      <div class="toolbar">
        <label class="finder"><Search/><input type="search" v-model="q" aria-label="搜索订单" placeholder="订单号、买家或商品"></label>
        <select v-model="status" aria-label="筛选处理状态"><option value="">全部状态</option><option v-for="(v,k) in statuses" :key="k" :value="k">{{v}}</option></select>
        <select v-model="paid" aria-label="筛选支付状态"><option value="">全部支付</option><option v-for="(v,k) in payments" :key="k" :value="k">{{v}}</option></select>
        <select v-model="delivery" aria-label="筛选发货方式"><option value="">全部交付</option><option v-for="(v,k) in deliveries" :key="k" :value="k">{{v}}</option></select>
      </div>
      <div class="table-wrap" v-if="filtered.length">
        <table class="records">
          <thead><tr><th>订单 / 买家</th><th>店铺与规格</th><th>实付状态</th><th>履约</th><th>操作</th></tr></thead>
          <tbody><tr v-for="o in filtered" :key="o.id">
            <td><button class="text" @click="openOrder(o)">{{o.buyer}} · {{o.id.slice(-8)}}</button><small>{{date(o.created_at)}}</small></td>
            <td>{{skuName(o.sku_id)}} × {{o.qty}}<small>{{shopName(o.shop_id)}}</small></td>
            <td>{{money(o.amount)}}<small>{{payments[o.payment]}}</small></td>
            <td><span class="chip" :class="['held','uncertain','approval'].includes(o.status)?'amber':'muted'">{{summary(o)}}</span><small>{{deliveries[o.delivery]}}</small></td>
            <td><button class="text" @click="openOrder(o)">详情 <ArrowRight/></button></td>
          </tr></tbody>
        </table>
      </div>
      <div class="empty" v-else><ClipboardList/>{{orders.length?'没有匹配的订单':'还没有订单'}}
        <button class="text" v-if="orders.length" @click="q=status=paid=delivery=''">清空筛选</button><button v-else class="text" @click="go('sim')">去模拟交易</button>
      </div>
    </section>
  </div>
</template>
