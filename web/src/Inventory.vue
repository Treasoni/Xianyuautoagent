<script setup lang="ts">
import {computed,ref} from 'vue'
import {ElDialog} from 'element-plus'
import {Plus,FlaskConical,Package,Database,Search,Store} from 'lucide-vue-next'
import {go,route,state,skus,shop,targetSKU,shopName,skuName,useTask,write} from './store'
import {deliveries,strategies,money,matches,toCents,type Sku,type Shop,type Pool} from './model'
const {busy,run}=useTask()
const show=ref(false),title=ref(''),kind=ref(''),q=ref(''),delivery=ref(''),poolId=ref(''),codes=ref(''),mode=ref('qty'),qty=ref(10)
const account=ref({id:'',name:'',enabled:true})
const shops=computed(()=>state.value.shops.filter(s=>!shop.value||s.id===shop.value))
const filtered=computed(()=>skus.value.filter(s=>(!delivery.value||delivery.value===s.delivery)&&matches(q.value,s.product,s.name,shopName(s.shop_id))))
const bound=(pool:string)=>state.value.skus.filter(s=>s.pool_id===pool)
const pools=computed(()=>state.value.pools.filter(p=>!shop.value||!bound(p.id).length||bound(p.id).some(s=>s.shop_id===shop.value)))
function initial(){
  return {shop_id:shop.value||state.value.shops[0]?.id||'',id:'',version:0,name:'',product:'',strategy:'fixed',steps:'1,2,3',price:10,floor:8,ttl:30,bulk_off:0,bulk_qty:0,discount:15,free_shipping:false,rounds:3,approval:'auto',delivery:'text',content:'',pool_id:'',script:''}
}
const form=ref(initial())
function open(action:string,label:string){kind.value=action;title.value=label;show.value=true}
function editShop(s?:Shop){
  account.value={id:s?.id||'',name:s?.name||'',enabled:s?!!s.enabled:true}
  open('shop',s?'编辑店铺':'新建模拟店铺')
}
function editSku(s?:Sku,copy=false){
  form.value=s?{...s,id:copy?'':s.id,name:copy?'':s.name,free_shipping:!!s.free_shipping,price:s.price/100,floor:s.floor/100,bulk_off:s.bulk_off/100,steps:s.steps?s.steps.split(',').map(x=>Number(x)/100).join(','):'1,2,3'}:initial()
  open('sku',copy?'添加同款规格':s?'编辑商品规格':'新建商品规格')
}
function stock(p?:Pool){
  poolId.value=p?.id||''
  codes.value=''
  mode.value='qty'
  qty.value=10
  open(p?'stock':'pool',p?'补货 · '+p.name:'新建库存池')
}
function simulate(s:Sku){targetSKU.value=s.id;go('sim')}
function save(){
  run(async()=>{
    if(kind.value==='shop')await write('/shops',{...account.value,id:account.value.id||undefined},'店铺已保存')
    if(kind.value==='pool')await write('/pools',{name:codes.value},'库存池已创建，请补货并绑定商品规格')
    if(kind.value==='stock')await write('/pools/'+poolId.value+'/stock',mode.value==='qty'?{qty:qty.value}:{codes:codes.value.split(/\r?\n/).map(x=>x.trim()).filter(Boolean)},'已补充模拟库存')
    if(kind.value==='sku'){
      const f=form.value
      const steps=f.strategy==='steps'?f.steps.split(/[,，]/).map(toCents).join(','):''
      await write('/skus',{...f,id:f.id||undefined,version:f.id?f.version:undefined,steps,price:toCents(f.price),floor:toCents(f.floor),bulk_off:toCents(f.bulk_off)},'商品规格已保存')
    }
    show.value=false
    codes.value=''
  })
}
</script>
<template>
<div class="stack">
  <template v-if="route==='shops'">
    <div class="heading"><div><h1>我的店铺</h1><p>这里只管理模拟店铺。想核对真实店铺权限？<a class="text" href="#access">前往店铺接入</a></p></div><button class="btn primary" @click="editShop()"><Plus/>新建店铺</button></div>
    <div class="grid-cards">
      <section class="card padded stack" v-for="s in shops" :key="s.id">
        <div class="row"><span class="tile mint"><Store/></span><h2 class="fill">{{s.name}}</h2><span class="chip" :class="s.enabled?'mint':'muted'">{{s.enabled?'已启用':'已停用'}}</span></div>
        <p>{{skus.filter(k=>k.shop_id===s.id).length}} 个商品规格 · {{state.orders.filter(o=>o.shop_id===s.id).length}} 笔模拟订单</p>
        <div class="row"><button class="btn" @click="editShop(s)">编辑店铺</button><button class="text push" @click="shop=s.id;go('products')">管理商品</button></div>
      </section>
    </div>
  </template>
  <template v-else-if="route==='pools'">
    <div class="heading"><div><h1>库存管理</h1><p>同一库存池可跨店铺共享。独立库存请单独建池，随后在规格中绑定。</p></div><button class="btn primary" @click="stock()"><Plus/>新建库存池</button></div>
    <div class="grid-cards">
      <section class="card padded stack" v-for="p in pools" :key="p.id">
        <div class="row"><span class="tile blue"><Database/></span><h2 class="fill">{{p.name}}</h2><button class="btn" @click="stock(p)">补货</button></div>
        <div class="stock"><div v-for="(v,k) in {'可用':p.available,'预留':p.reserved,'已核销':p.used}" :key="k"><small>{{k}}</small><strong>{{v}}</strong></div></div>
        <div><b>{{bound(p.id).length>1?'共享':bound(p.id).length?'独立':'未绑定'}}库存</b>
          <small v-for="s in bound(p.id)" :key="s.id">{{shopName(s.shop_id)}} / {{skuName(s.id)}}</small>
          <button v-if="!bound(p.id).length" class="text push" @click="go('products')">去绑定规格</button>
        </div>
      </section>
    </div>
    <div v-if="!pools.length" class="card empty"><Database/>暂无库存池</div>
  </template>
  <template v-else>
    <div class="heading"><div><h1>商品与规格</h1><p>同一商品可添加多个规格，分别设置价格、话术和发货方式。</p></div><button class="btn primary" @click="editSku()"><Plus/>新建规格</button></div>
    <section class="card">
      <div class="toolbar">
        <label class="finder"><Search/><input type="search" v-model="q" aria-label="搜索商品" placeholder="商品名、规格或店铺"></label>
        <select v-model="delivery" aria-label="筛选交付方式"><option value="">全部交付方式</option><option v-for="(v,k) in deliveries" :key="k" :value="k">{{v}}</option></select>
      </div>
      <div class="table-wrap" v-if="filtered.length"><table class="records">
        <thead><tr><th>商品 / 规格</th><th>售价 / 底价</th><th>议价策略</th><th>交付 / 库存</th><th>操作</th></tr></thead>
        <tbody><tr v-for="s in filtered" :key="s.id">
          <td><b>{{s.product}} · {{s.name}}</b><small>{{shopName(s.shop_id)}}</small></td>
          <td>{{money(s.price)}}<small>{{money(s.floor)}}</small></td>
          <td>{{strategies[s.strategy]}}<small>{{s.approval==='manual'?'人工确认':'自动改价'}}</small></td>
          <td>{{deliveries[s.delivery]}}<small>{{state.pools.find(p=>p.id===s.pool_id)?.name||'不限库存'}}</small></td>
          <td><div class="row wrap"><button class="text" @click="editSku(s)">编辑</button><button class="text" @click="editSku(s,true)">加规格</button>
            <button class="text" v-if="shops.find(x=>x.id===s.shop_id)?.enabled" @click="simulate(s)"><FlaskConical/>演练</button></div></td>
        </tr></tbody>
      </table></div>
      <div v-else class="empty"><Package/>暂无匹配商品</div>
    </section>
  </template>
  <ElDialog v-model="show" :title="title" append-to-body :width="kind==='sku'?'min(94vw,680px)':'min(94vw,460px)'" :close-on-click-modal="false" destroy-on-close>
    <form class="stack compact" @submit.prevent="save">
      <template v-if="kind==='shop'">
        <label>店铺名称<input required v-model.trim="account.name" maxlength="128" placeholder="例如 海风工作室"></label>
        <label class="check"><input type="checkbox" v-model="account.enabled">启用店铺</label>
      </template>
      <label v-else-if="kind==='pool'">库存池名称<input required maxlength="128" v-model.trim="codes" placeholder="例如 两店共享月卡"></label>
      <template v-else-if="kind==='stock'">
        <label>补货方式<select v-model="mode"><option value="qty">自动生成模拟库存</option><option value="codes">批量录入模拟卡密</option></select></label>
        <label v-if="mode==='qty'">补货数量<input required type="number" min="1" max="5000" v-model.number="qty"></label>
        <label v-else>模拟卡密，每行一条<textarea v-model="codes" required rows="6" placeholder="请勿填写真实卡密"/></label>
      </template>
      <template v-else>
        <label>所属店铺<select required :disabled="!!form.id" v-model="form.shop_id"><option v-for="s in state.shops" :key="s.id" :value="s.id">{{s.name}}</option></select></label>
        <div class="two"><label>商品名称<input required maxlength="128" v-model.trim="form.product"></label><label>规格名称<input required maxlength="128" v-model.trim="form.name"></label></div>
        <h3>价格与议价</h3>
        <div class="two">
          <label>单价（元）<input required type="number" min=".01" step=".01" v-model.number="form.price"></label>
          <label>单件底价（元）<input required type="number" min=".01" :max="form.price" step=".01" v-model.number="form.floor"></label>
          <label>议价策略<select v-model="form.strategy"><option v-for="(v,k) in strategies" :key="k" :value="k">{{v}}</option></select></label>
          <label>改价审批<select v-model="form.approval"><option value="auto">自动改价</option><option value="manual">人工确认</option></select></label>
          <label>最多让价轮数<input required type="number" min="0" max="100" v-model.number="form.rounds"></label>
          <label>最大优惠（%）<input required type="number" min="0" max="100" v-model.number="form.discount"></label>
          <label>满减件数（0 关闭）<input required type="number" min="0" max="10000" v-model.number="form.bulk_qty"></label>
          <label>整单再减（元）<input required type="number" min="0" step=".01" v-model.number="form.bulk_off"></label>
          <label>报价有效期（分钟）<input required type="number" min="1" max="43200" v-model.number="form.ttl"></label>
          <label class="check"><input type="checkbox" v-model="form.free_shipping">包邮</label>
        </div>
        <label v-if="form.strategy==='steps'">每轮单件累计减价（元，逗号分隔）<input v-model="form.steps" required placeholder="1,2,3"></label>
        <h3>发货与客服</h3>
        <div class="two">
          <label>发货方式<select v-model="form.delivery"><option v-for="(v,k) in deliveries" :key="k" :value="k">{{v}}</option></select></label>
          <label>库存池<select v-model="form.pool_id" :required="form.delivery==='card'"><option value="">{{form.delivery==='card'?'请选择库存池':'不限库存'}}</option><option v-for="p in state.pools" :key="p.id" :value="p.id">{{p.name}} · {{p.available}}</option></select></label>
        </div>
        <label>模拟交付内容<textarea v-model="form.content" :required="form.delivery==='text'" maxlength="4000" placeholder="仅填写演练数据，不要填写真实卡密、密钥或接口凭据"/></label>
        <label>商品客服话术<textarea v-model="form.script" maxlength="4000" placeholder="介绍商品、规格或购买须知"/></label>
        <small v-if="form.id">保存后，旧版本的未使用报价将失效。</small>
      </template>
      <div class="row push"><button type="button" class="btn" @click="show=false">取消</button><button type="submit" class="btn primary" :disabled="busy">{{kind==='stock'?'确认补货':'保存'}}</button></div>
    </form>
  </ElDialog>
</div>
</template>
