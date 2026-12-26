<script setup lang="ts">
import { ElDrawer } from 'element-plus'
import { activeOrder } from './store'
import OrderPanel from './OrderPanel.vue'
defineProps<{id:string}>()
defineEmits<{close:[]}>()
</script>
<template>
  <ElDrawer :model-value="true" @close="$emit('close')" title="订单详情 · 模拟交易" size="min(100%, 510px)" append-to-body>
    <OrderPanel v-if="activeOrder" :order="activeOrder"/>
    <div class="empty" v-else>未找到此订单</div>
  </ElDrawer>
</template>
