<template>
  <main class="login-page">
    <div class="login-hero"><div class="hero-brand"><img src="@/assets/edu-brand-mark.svg" alt="" /> EduMesh</div><h2>从课堂到职场，<br><span>和 AI 一起成长</span></h2><p>课程答疑 · 答卷与成绩 · 简历审查 · 模拟面试</p><div class="hero-art" aria-hidden="true"><img class="hero-campus" src="@/assets/campus.svg" alt="" /><img class="hero-tutor" src="@/assets/ai-tutor.svg" alt="" /></div></div>
    <section class="login-card" aria-labelledby="login-heading">
      <div class="login-brand">
        <img class="brand-icon" src="@/assets/edu-brand-mark.svg" alt="" />
        <span>EduMesh</span>
      </div>
      <h1 id="login-heading">欢迎回来</h1>
      <p class="login-intro">登录 EduMesh，继续你的学习与教学。</p>
      <div class="auth-tabs" role="tablist" aria-label="账户操作">
        <button type="button" :class="{ active: authMode === 'login' }" role="tab" :aria-selected="authMode === 'login'" @click="switchAuthMode('login')">登录</button>
        <button type="button" :class="{ active: authMode === 'register' }" role="tab" :aria-selected="authMode === 'register'" @click="switchAuthMode('register')">机构入驻</button>
      </div>
      <p v-if="typeof route.query.exam_id === 'string' && route.query.exam_id" class="exam-notice">登录后继续提交答卷。</p>
      <p v-else-if="typeof route.query.class_id === 'string' && route.query.class_id" class="exam-notice">登录后查看班级邀请。</p>
      <p v-else-if="route.query.next === 'profile'" class="exam-notice">请登录学生账号以查看个人中心。</p>
      <el-form
        v-if="authMode === 'login'"
        ref="formRef" :model="form" :rules="rules" :disabled="loading"
        label-position="top" @submit.prevent="handleLogin"
      >
        <el-form-item label="用户名或邮箱" prop="username">
          <el-input v-model.trim="form.username" autocomplete="username" placeholder="请输入用户名或邮箱" size="large" :prefix-icon="User" />
        </el-form-item>
        <el-form-item label="密码" prop="password">
          <el-input
            v-model="form.password" type="password" autocomplete="current-password"
            size="large" placeholder="请输入密码" :prefix-icon="Lock" show-password
          />
        </el-form-item>
        <p class="login-error" role="alert">{{ errorMessage }}</p>
        <el-button type="primary" native-type="submit" size="large" :loading="loading" class="login-button">
          {{ loading ? '正在登录' : '登录' }} <el-icon v-if="!loading" class="login-arrow" aria-hidden="true"><ArrowRight /></el-icon>
        </el-button>
      </el-form>
      <el-form
        v-else
        ref="registerFormRef" :model="registerForm" :rules="registerRules" :disabled="registerLoading"
        label-position="top" @submit.prevent="handleRegister"
      >
        <el-form-item label="机构名称" prop="org_name">
          <el-input v-model.trim="registerForm.org_name" autocomplete="organization" placeholder="例如：启航技术学院" size="large" />
        </el-form-item>
        <el-form-item label="机构标识" prop="org_slug">
          <el-input v-model.trim="registerForm.org_slug" autocomplete="off" placeholder="仅限小写字母、数字和连字符" size="large" />
        </el-form-item>
        <el-form-item label="管理员用户名" prop="admin_username">
          <el-input v-model.trim="registerForm.admin_username" autocomplete="username" placeholder="请输入管理员用户名" size="large" />
        </el-form-item>
        <el-form-item label="管理员邮箱" prop="admin_email">
          <el-input v-model.trim="registerForm.admin_email" type="email" autocomplete="email" placeholder="请输入管理员邮箱" size="large" />
        </el-form-item>
        <el-form-item label="登录密码" prop="password">
          <el-input v-model="registerForm.password" type="password" autocomplete="new-password" placeholder="至少 8 位，包含字母和数字" size="large" show-password />
        </el-form-item>
        <p class="login-error" role="alert">{{ registerErrorMessage }}</p>
        <el-button type="primary" native-type="submit" size="large" :loading="registerLoading" class="login-button">
          {{ registerLoading ? '正在创建机构' : '创建机构并登录' }}
        </el-button>
      </el-form>
      <section v-if="demoTenants.length" class="demo-section" aria-label="快速体验">
        <h2>快速体验</h2>
        <div v-for="tenant in demoTenants" :key="tenant.tenant_id || tenant.tenant_name" class="demo-tenant">
          <span>{{ tenant.tenant_name }}</span>
          <div class="demo-actions">
            <button v-for="account in tenant.accounts" :key="account.username" type="button" :disabled="loading" @click="fillDemo(account)">
              {{ account.role === 'teacher' ? '教师' : account.role === 'student' ? '学生' : account.role }}体验
            </button>
          </div>
        </div>
      </section>
      <p class="login-footer">学生与教师使用同一入口登录</p>
    </section>
  </main>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { isAxiosError } from 'axios'
import { ArrowRight, Lock, User } from '@element-plus/icons-vue'
import { type FormInstance, type FormRules } from 'element-plus'
import { authApi, type DemoAccount, type DemoTenant } from '@/api/auth'
import { useAuthStore } from '@/stores/auth'
import { friendlyName } from '@/utils/format'

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()
const formRef = ref<FormInstance>()
const registerFormRef = ref<FormInstance>()
const loading = ref(false)
const registerLoading = ref(false)
const errorMessage = ref('')
const registerErrorMessage = ref('')
const authMode = ref<'login' | 'register'>('login')
const demoTenants = ref<DemoTenant[]>([])
const form = reactive({ username: '', password: '' })
const registerForm = reactive({ org_name: '', org_slug: '', admin_username: '', admin_email: '', password: '' })
const rules: FormRules = {
  username: [{ required: true, message: '请输入用户名或邮箱', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
}
const registerRules: FormRules = {
  org_name: [{ required: true, min: 2, max: 120, message: '请输入 2–120 个字符的机构名称', trigger: 'blur' }],
  org_slug: [
    { required: true, message: '请输入机构标识', trigger: 'blur' },
    { pattern: /^[a-z0-9-]{3,32}$/, message: '机构标识须为 3–32 位小写字母、数字或连字符', trigger: 'blur' },
  ],
  admin_username: [{ required: true, min: 3, max: 64, message: '请输入 3–64 个字符的管理员用户名', trigger: 'blur' }],
  admin_email: [{ required: true, type: 'email', message: '请输入有效的管理员邮箱', trigger: 'blur' }],
  password: [
    { required: true, min: 8, message: '密码至少 8 位', trigger: 'blur' },
    { pattern: /^(?=.*[A-Za-z])(?=.*\d).+$/, message: '密码须同时包含字母和数字', trigger: 'blur' },
  ],
}

function switchAuthMode(mode: 'login' | 'register') {
  authMode.value = mode
  errorMessage.value = ''
  registerErrorMessage.value = ''
}

onMounted(async () => {
  try {
    const { data } = await authApi.demoAccounts()
    const groups = data?.tenants ?? data?.organizations
    if (!Array.isArray(groups)) return
    demoTenants.value = groups.filter((tenant): tenant is DemoTenant =>
      !!tenant && typeof tenant.tenant_name === 'string' && Array.isArray(tenant.accounts))
      .map(tenant => ({ ...tenant, accounts: tenant.accounts.filter(account =>
        !!account && typeof account.role === 'string' && typeof account.username === 'string' && typeof account.password === 'string') }))
      .filter(tenant => tenant.accounts.length > 0)
  } catch {
    // The demo endpoint is optional and must not affect normal login.
  }
})

function fillDemo(account: DemoAccount) {
  form.username = account.username
  form.password = account.password
  errorMessage.value = ''
  formRef.value?.clearValidate()
}

async function handleLogin() {
  if (loading.value || !formRef.value) return
  loading.value = true
  errorMessage.value = ''
  try {
    const valid = await formRef.value.validate().catch(() => false)
    if (!valid) return
    const { data } = await authApi.login({ username: form.username, password: form.password })
    auth.login(data.access_token, {
      userId: data.user_id,
      role: data.role as 'student' | 'teacher' | 'admin',
      tenantId: data.tenant_id ?? '',
      tenantName: data.tenant_name ?? undefined,
      username: friendlyName(form.username),
    })
    const examId = route.query.exam_id
    const classId = route.query.class_id
    if (typeof examId === 'string') await router.replace({ name: 'exam', query: { exam_id: examId } })
    else if (typeof classId === 'string' && classId) await router.replace({ name: 'join-class', params: { classId } })
    else if (route.query.next === 'learning') await router.replace({ name: 'learning' })
    else if (route.query.next === 'profile') await router.replace({ name: 'student-profile' })
    else await router.replace({ name: 'dashboard' })
  } catch (error) {
    const status = isAxiosError(error) ? error.response?.status : undefined
    if (status === 401) errorMessage.value = '用户名或密码有误，请重新输入。'
    else if (status === 403) errorMessage.value = '此账户暂时无法登录，请联系教师或管理员。'
    else if (status === 429) errorMessage.value = '登录尝试过于频繁，请稍后再试。'
    else errorMessage.value = '暂时无法连接登录服务，请稍后重试。'
  } finally {
    loading.value = false
  }
}

async function handleRegister() {
  if (registerLoading.value || !registerFormRef.value) return
  registerLoading.value = true
  registerErrorMessage.value = ''
  try {
    const valid = await registerFormRef.value.validate().catch(() => false)
    if (!valid) return
    const { data } = await authApi.registerTenant(registerForm)
    auth.login(data.access_token, {
      userId: data.user_id,
      role: data.role as 'teacher' | 'admin',
      tenantId: data.tenant_id ?? '',
      tenantName: data.tenant_name ?? registerForm.org_name,
      username: registerForm.admin_username,
    })
    await router.replace({ name: 'dashboard' })
  } catch (error) {
    const status = isAxiosError(error) ? error.response?.status : undefined
    if (status === 409) registerErrorMessage.value = '机构标识或管理员账号已存在，请更换后重试。'
    else if (status === 422) registerErrorMessage.value = '提交信息未通过校验，请检查机构标识和密码。'
    else registerErrorMessage.value = '暂时无法创建机构，请稍后重试。'
  } finally {
    registerLoading.value = false
  }
}
</script>

<style scoped>
.login-page {
  box-sizing: border-box; min-height: 100vh; min-height: 100dvh; display: flex; align-items: center; justify-content: space-evenly; gap: 40px;
  padding: 18px; background: radial-gradient(ellipse at 35% 45%, #a9dfff, transparent 58%), linear-gradient(135deg, #eef4ff, #d6dcff);
}
.login-hero { flex: 1 1 600px; min-width: 0; max-width: 700px; color: #12254b; }
.hero-brand { display: flex; align-items: center; gap: 9px; font-size: 26px; font-weight: 800; }
.hero-brand img { width: 38px; height: 38px; object-fit: contain; }
.login-hero h2 { font-size: clamp(32px, 3.5vw, 52px); line-height: 1.3; margin: clamp(30px, 6vh, 70px) 0 24px; }
.login-hero h2 span { color: #345cde; }
.login-hero p { color: #5b6d88; line-height: 1.6; }
.hero-art { position: relative; height: clamp(200px, 30vw, 320px); }
.hero-campus { position: absolute; width: 100%; height: 100%; bottom: 0; object-fit: cover; object-position: center bottom; }
.hero-tutor { position: absolute; width: clamp(160px, 19vw, 250px); max-height: none; right: 2%; bottom: 42%; object-fit: contain; }
@media(min-width: 761px) and (max-width: 1100px) {
  .hero-tutor { width: 150px; bottom: 8%; }
}
@media(max-width: 760px) {
  .login-page { flex-direction: column; gap: 20px; }
  .login-hero { flex: none; width: min(100%, 500px); }
  .login-hero h2 { margin: 20px 0 10px; font-size: 32px; }
  .hero-art { height: 140px; }
  .hero-tutor { width: 100px; bottom: 4%; right: 8%; }
}
.login-card {
  flex: 0 1 500px;
  width: min(100%, 500px); box-sizing: border-box; padding: clamp(22px, 5vw, 36px);
  border: 1px solid var(--edu-border); border-radius: 20px; background: var(--edu-surface);
  box-shadow: 0 16px 50px #345cde24;
}
.login-brand { display: flex; align-items: center; gap: 9px; color: var(--edu-accent); font-size: 16px; font-weight: 750; }
.brand-icon { width: 32px; height: 32px; object-fit: contain; }
.login-card h1 { margin: 23px 0 6px; font-size: clamp(25px, 5vw, 32px); line-height: 1.2; }
.login-intro { margin: 0 0 22px; color: var(--edu-muted); line-height: 1.55; font-size: 14px; }
.auth-tabs { display: flex; gap: 6px; margin: 0 0 18px; padding: 4px; border-radius: 10px; background: var(--edu-soft); }
.auth-tabs button { flex: 1; min-height: 38px; border: 0; border-radius: 8px; color: var(--edu-muted); background: transparent; cursor: pointer; font-weight: 600; }
.auth-tabs button.active { color: var(--edu-accent); background: var(--edu-surface); box-shadow: 0 2px 8px #345cde1c; }
.auth-tabs button:focus-visible { outline: 2px solid var(--edu-accent); outline-offset: 2px; }
.login-button { width: 100%; min-height: 44px; }
.login-card :deep(.el-input__wrapper) { min-height: 52px; border-radius: 12px; padding-inline: 16px; }
.login-card :deep(.el-form-item) { margin-bottom: 22px; }
.login-card :deep(.el-form-item__error) { position: static; width: 100%; overflow-wrap: anywhere; }
.login-card :deep(.el-input__password) { min-width: 44px; min-height: 44px; display: grid; place-items: center; }
.login-button { min-height: 54px; border: 0; border-radius: 12px; font-size: 16px; }
.login-arrow { margin-left: 12px; font-size: 18px; }
.login-card :deep(.el-input__prefix) { color: #7087ad; font-size: 18px; }
.demo-section { margin-top: 20px; padding: 12px; border: 1px solid var(--edu-border); border-radius: 12px; }
.demo-section h2 { margin: 0 0 8px; font-size: 14px; }
.demo-tenant { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; padding: 5px 0; font-size: 13px; }
.demo-actions { display: flex; flex-wrap: wrap; gap: 6px; }
.demo-actions button { padding: 5px 9px; border: 1px solid var(--edu-border); border-radius: 7px; color: var(--edu-accent); background: var(--edu-surface); cursor: pointer; }
.demo-actions button:focus-visible { outline: 2px solid var(--edu-accent); outline-offset: 2px; }
.login-footer { margin: 26px 0 0; text-align: center; color: var(--edu-muted); font-size: 13px; }
.exam-notice { color: #345cde; font-size: 14px; margin: 0 0 18px; }
.login-error { min-height: 1.5em; margin: 0 0 10px; color: var(--edu-danger); font-size: 14px; line-height: 1.5; overflow-wrap: anywhere; }
.login-card { animation: login-arrive 180ms cubic-bezier(.2, .8, .2, 1); }
@keyframes login-arrive {
  from { opacity: .94; transform: translateY(6px); }
  to { opacity: 1; transform: none; }
}
@media (min-width: 761px) { .login-brand { display: none; } }
@media (max-width: 760px) {
  .login-page { gap: 14px; padding: 14px 12px; }
  .login-card { flex: none; order: -1; padding: 18px; }
  .login-card h1 { margin-top: 12px; }
  .hero-brand, .login-hero h2, .login-hero p { display: none; }
  .hero-art { height: clamp(90px, 24vw, 140px); }
}
@media (prefers-reduced-motion: reduce) { .login-card { animation: none; } }
</style>
