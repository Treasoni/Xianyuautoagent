<script setup lang="ts">
import { ref } from 'vue'
import { LockKeyhole,ArrowRight,Eye,EyeOff,ShieldCheck,AlertTriangle } from 'lucide-vue-next'
import { boot,request,setup } from './store'
const password=ref(''),confirm=ref(''),visible=ref(false),busy=ref(false),warning=ref('')
async function submit(){
  if(setup.value && (password.value.length<10||confirm.value!==password.value)){
    warning.value=password.value.length<10?'请设置至少 10 位密码':'两次密码输入不一致'
    return
  }
  if(busy.value)return
  busy.value=true
  warning.value=''
  try{
    const first=setup.value
    await request(first?'/setup':'/login',{password:password.value})
    password.value=confirm.value=''
    await boot()
    if(first&&!setup.value)warning.value='密码设置成功，请登录'
  }catch(e){warning.value=(e as Error).message}
  finally{busy.value=false}
}
</script>
<template>
<main class="welcome">
  <section class="poster">
    <div class="brand"><img src="/fish.svg" alt="">鱼伴</div>
    <div>
      <p class="overline">闲鱼客服 · 模拟工作台</p>
      <h1>从第一声问候，<br>到每一次交付。</h1>
      <img src="/sea.svg" alt="" class="scene">
    </div>
    <p>多店协作 <span>·</span> 智能议价 <span>·</span> 模拟发货</p>
  </section>
  <section class="entry">
    <form @submit.prevent="submit">
      <div class="brand"><img src="/fish.svg" alt="">鱼伴</div>
      <div class="auth-badge"><ShieldCheck :size="17"/> 个人工作台</div>
      <h1>{{setup?'设置管理员密码':'欢迎回来'}}</h1>
      <p>{{setup?'首次使用，创建密码后即可体验模拟交易。':'输入管理员密码，继续管理你的模拟店铺。'}}</p>
      <label>管理员密码
        <span class="secret"><LockKeyhole :size="17"/>
          <input data-testid="password" v-model="password" :type="visible?'text':'password'" :autocomplete="setup?'new-password':'current-password'" :placeholder="setup?'至少 10 个字符':'输入密码'" required>
          <button type="button" :aria-label="visible?'隐藏密码':'显示密码'" @click="visible=!visible"><EyeOff v-if="visible"/><Eye v-else/></button>
        </span>
      </label>
      <label v-if="setup">确认密码
        <span class="secret"><LockKeyhole :size="17"/><input data-testid="confirm-password" v-model="confirm" :type="visible?'text':'password'" autocomplete="new-password" placeholder="再次输入密码" required></span>
      </label>
      <div role="alert" class="warning" v-if="warning"><AlertTriangle/>{{warning}}</div>
      <button class="btn primary" data-testid="submit-auth" type="submit" :disabled="busy">{{busy?'正在验证…':setup?'创建并进入工作台':'登录工作台'}}<ArrowRight/></button>
      <p class="footnote">仅用于登录本系统，无需提供闲鱼账号或密码。</p>
    </form>
  </section>
</main>
</template>
