<script setup lang="ts">
import {computed} from 'vue'
import {UserRoundPlus,Square} from 'lucide-vue-next'
import type {ReceptionForm} from './Reception'

const props=defineProps<{form:ReceptionForm;locked:boolean;canStart:boolean;canStop:boolean;stopping:boolean}>()
defineEmits<{start:[];stop:[];settings:[id:string]}>()
const status=computed(()=>props.form.status)
const automatic=computed(()=>status.value?.entries.filter(row=>row.mode==='auto').length??0)
const drafts=computed(()=>status.value?.entries.filter(row=>row.mode==='draft').length??0)
const waiting=computed(()=>{
  const seconds=status.value?.oldest_seconds??0
  return seconds<60?seconds+' 秒':Math.floor(seconds/60)+' 分 '+seconds%60+' 秒'
})
</script>

<template>
  <section v-if="status" class="reception" aria-label="新客自动接待" data-testid="reception">
    <div class="row wrap spread">
      <div class="row wrap title">
        <UserRoundPlus/><b>新客自动接待</b>
        <span class="chip" :class="!status.enabled?'muted':automatic?'red':'mint'" role="status" data-testid="reception-status">
          {{!status.enabled?'未开启':automatic?'自动回复中':'仅拟稿'}}
        </span>
        <small v-if="status.enabled">{{automatic}} 个规格自动回复 · {{drafts}} 个仅拟稿</small>
      </div>
      <div class="row wrap">
        <button class="btn" data-testid="reception-toggle" :aria-expanded="form.editing" :disabled="locked"
          @click="form.editing?form.close():form.open()">{{form.editing?'取消设置':status.enabled?'调整接待':'设置接待'}}</button>
        <button v-if="status.enabled" class="btn danger" data-testid="reception-stop" :disabled="!canStop"
          @click="$emit('stop')"><Square/>{{stopping?'正在停止…':'停止接待'}}</button>
      </div>
    </div>
    <div v-if="status.enabled||status.review" class="counts" data-testid="reception-counts">
      <span>已打开 <b>{{status.opened}}</b></span>
      <span>排队 <b>{{status.waiting}}</b></span>
      <span>最久等候 <b>{{status.waiting?waiting:'—'}}</b></span>
      <span :class="{attention:status.review}">待核对 <b>{{status.review}}</b></span>
    </div>
    <p v-if="status.hint" data-testid="reception-hint">{{status.hint}}</p>
    <small v-if="status.enabled">仅本次登录窗口生效。停止接待后，已接待会话转人工，保留未读发现。</small>
    <small v-else-if="!form.editing">由你选择哪些商品只拟稿、哪些自动回复。默认由人工接待。</small>
    <div v-if="form.editing" class="editor stack compact" data-testid="reception-editor">
      <p v-if="form.loading" role="status">正在读取商品关联和规则…</p>
      <div v-else-if="form.error" role="alert" class="warning">
        {{form.error}}<button class="text" :disabled="locked" @click="form.open()">重新读取</button>
      </div>
      <div v-else-if="!form.rows.length" class="hint">先在下方添加商品规格，再关联闲鱼商品并保存值守规则。</div>
      <template v-else>
        <small>开启后自动发现并打开近期新增、未读标记明确的咨询，可能变成已读。默认按 1 件核对，未配置的规格交给人工。</small>
        <ul class="products">
          <li v-for="(row,i) in form.rows" :key="row.product_id">
            <div class="identity">
              <b>{{row.label}}</b>
              <small v-if="row.needsLink">请到<a href="#readonly" class="text">只读核对</a>保存此规格的闲鱼商品关联。</small>
              <small v-else>闲鱼商品 {{row.item}}</small>
              <button v-if="row.needsRule" class="text" :disabled="locked" @click="$emit('settings',row.product_id)">去保存值守规则</button>
              <small v-else-if="row.external">已启用外部回复，仅支持拟稿或人工。</small>
            </div>
            <select v-model="row.mode" :aria-label="row.label+' 接待方式'" :data-testid="'reception-mode-'+i"
              :disabled="locked||row.needsLink||row.needsRule" @change="row.clarify=false">
              <option value="manual">人工处理</option>
              <option value="draft">仅拟稿</option>
              <option value="auto" :disabled="row.external">自动回复</option>
            </select>
            <label class="check" v-if="row.mode==='auto'">
              <input type="checkbox" v-model="row.clarify" :data-testid="'reception-clarify-'+i"
                :aria-label="row.label+' 规格不明时追问一次'" :disabled="locked">
              规格不明时追问一次
            </label>
          </li>
        </ul>
        <p v-if="form.incomplete" class="warning" role="status">同一闲鱼商品下有规格未允许自动回复或追问，规格不明时将交给人工。</p>
        <small v-else>同一闲鱼商品的所有规格均选择自动回复并勾选追问后，才会自动追问一次。</small>
        <div class="row wrap spread">
          <label class="delay">自动回复延迟（秒）
            <input v-model="form.delay" data-testid="reception-delay" inputmode="numeric" autocomplete="off"
              placeholder="0 至 30" :disabled="locked" :aria-invalid="!form.validDelay">
          </label>
          <small class="fill" v-if="!form.validDelay" role="alert">延迟须为 0 至 30 的整数。</small>
          <small class="fill" v-else-if="!status.enabled&&!form.hasSlot">请在下方打开一个空闲官网标签。</small>
          <small class="fill" v-else-if="!form.selected.length">至少选择一个规格拟稿或自动回复。</small>
          <small class="fill" role="alert" v-else-if="form.selected.length>500">最多可选 500 个规格。</small>
          <small class="fill" v-else>已选 {{form.selected.length}} 个规格，退出登录后不保留设置。</small>
          <button class="btn primary" data-testid="reception-start" :disabled="!canStart" @click="$emit('start')">
            {{status.enabled?'确认变更':'开启接待'}}
          </button>
        </div>
      </template>
    </div>
  </section>
</template>

<style scoped>
.reception{display:grid;grid-template-columns:minmax(0,1fr);gap:7px;border-bottom:1px solid var(--line);padding-bottom:12px}
.reception .row{gap:8px}
.title svg{color:var(--brand)}
.reception .btn,.reception p{font-size:13px}
.counts{display:flex;flex-wrap:wrap;gap:6px 22px;font-size:13px;color:var(--sub);font-variant-numeric:tabular-nums}
.counts b{color:var(--ink)}
.attention,.attention b{color:#914b00;font-weight:600}
.editor{padding:12px 16px;background:#f5faf8;border:1px solid #dcece6;border-radius:10px;gap:10px}
.products{list-style:none;margin:0;padding:0;max-height:310px;overflow:auto}
.products li{display:grid;grid-template-columns:minmax(0,1fr) 130px 175px;align-items:center;gap:6px 14px;border-top:1px solid var(--line);padding:9px 2px}
.identity{min-width:0}
.identity .text{padding:0 4px;text-decoration:underline}
.check{font-size:13px;min-height:38px}
.delay{flex-direction:row;align-items:center}
.delay input{width:76px}
.editor .fill{flex-basis:140px}
@media(max-width:700px){
  .editor{padding:10px}
  .products li{grid-template-columns:minmax(0,1fr) minmax(100px,38%);gap:4px 8px}
  .products select{padding-inline:5px;font-size:13px}
  .check{grid-column:1/-1}
  .reception .btn{padding-inline:9px}
  .editor .btn,.delay{flex-basis:100%}
  .delay{justify-content:space-between}
}
</style>
