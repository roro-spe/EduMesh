<template>
  <section class="tenant-admin-page" aria-labelledby="tenant-admin-heading">
    <header class="page-head">
      <div>
        <h1 id="tenant-admin-heading">机构管理与 AI 用量</h1>
        <p class="subtitle">
          {{ overview ? `${overview.name}（${overview.slug} · ${overview.plan.toUpperCase()}）` : '管理本机构师生账号并监控多 Agent 调用指标' }}
        </p>
      </div>
      <div class="head-actions">
        <select v-model.number="days" class="window-select" aria-label="统计周期" @change="loadUsage">
          <option :value="7">近 7 天</option>
          <option :value="30">近 30 天</option>
          <option :value="90">近 90 天</option>
        </select>
        <el-button type="primary" @click="openCreateModal">新增师生账号</el-button>
      </div>
    </header>

    <el-skeleton v-if="loading" :rows="6" animated />

    <template v-else>
      <div class="kpi-grid" aria-label="机构核心指标">
        <article class="kpi-card">
          <span class="kpi-label">机构成员</span>
          <strong class="kpi-value">{{ overview?.total_members ?? 0 }}</strong>
          <span class="kpi-sub">教师 {{ overview?.teacher_count ?? 0 }} · 学生 {{ overview?.student_count ?? 0 }}</span>
        </article>
        <article class="kpi-card">
          <span class="kpi-label">AI 调用次数（近 {{ days }} 天）</span>
          <strong class="kpi-value">{{ usage?.total_calls ?? 0 }}</strong>
          <span class="kpi-sub">模型降级率 {{ ((usage?.fallback_rate ?? 0) * 100).toFixed(1) }}%</span>
        </article>
        <article class="kpi-card">
          <span class="kpi-label">累计 Token 消耗</span>
          <strong class="kpi-value">{{ formatNumber(usage?.total_tokens ?? 0) }}</strong>
          <span class="kpi-sub">输入 {{ formatNumber(usage?.prompt_tokens ?? 0) }} · 输出 {{ formatNumber(usage?.completion_tokens ?? 0) }}</span>
        </article>
        <article class="kpi-card">
          <span class="kpi-label">平均响应延迟</span>
          <strong class="kpi-value">{{ usage?.avg_latency_ms ?? 0 }} ms</strong>
          <span class="kpi-sub">租户级隔离统计</span>
        </article>
      </div>

      <section class="panel" aria-labelledby="agent-usage-heading">
        <h2 id="agent-usage-heading">各 Agent 调用分布</h2>
        <div v-if="usage?.by_agent.length" class="agent-bars">
          <div v-for="item in usage.by_agent" :key="item.agent_type" class="agent-bar-row">
            <div class="bar-meta">
              <strong>{{ agentLabel(item.agent_type) }}</strong>
              <span>{{ item.calls }} 次 · {{ formatNumber(item.tokens) }} tokens · 均耗时 {{ item.avg_latency_ms }} ms</span>
            </div>
            <div class="bar-track" aria-hidden="true">
              <div class="bar-fill" :style="{ width: barWidth(item.calls) }" />
            </div>
          </div>
        </div>
        <p v-else class="empty-hint">统计周期内暂无 AI 调用记录。</p>
      </section>

      <section class="panel" aria-labelledby="members-heading">
        <div class="panel-head">
          <h2 id="members-heading">机构成员列表</h2>
          <span class="member-count">共 {{ members.length }} 人</span>
        </div>
        <div class="table-wrap">
          <table class="member-table">
            <thead>
              <tr>
                <th>用户名</th>
                <th>邮箱</th>
                <th>角色</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="member in members" :key="member.id">
                <td><strong>{{ member.username }}</strong></td>
                <td>{{ member.email }}</td>
                <td><span class="role-pill" :class="member.role">{{ roleText(member.role) }}</span></td>
                <td>
                  <span class="status-pill" :class="{ active: member.is_active }">
                    {{ member.is_active ? '正常' : '已停用' }}
                  </span>
                </td>
                <td>
                  <el-button
                    size="small"
                    :disabled="member.id === auth.user?.userId || togglingId === member.id"
                    @click="toggleStatus(member)"
                  >
                    {{ member.is_active ? '停用' : '启用' }}
                  </el-button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </template>

    <el-dialog
      v-model="createOpen"
      title="新增本机构师生账号"
      width="min(92vw, 460px)"
      :close-on-click-modal="false"
    >
      <el-form ref="formRef" :model="form" :rules="rules" label-position="top" @submit.prevent="submitMember">
        <el-form-item label="角色" prop="role">
          <select v-model="form.role" class="native-select" aria-label="成员角色">
            <option value="student">学生</option>
            <option value="teacher">教师</option>
          </select>
        </el-form-item>
        <el-form-item label="用户名" prop="username">
          <el-input v-model.trim="form.username" placeholder="例如：student_demo02" />
        </el-form-item>
        <el-form-item label="邮箱" prop="email">
          <el-input v-model.trim="form.email" type="email" placeholder="例如：student02@edumesh.local" />
        </el-form-item>
        <el-form-item label="初始密码" prop="password">
          <el-input v-model="form.password" type="password" show-password placeholder="至少 8 位，含字母与数字" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createOpen = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitMember">确认创建</el-button>
      </template>
    </el-dialog>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { isAxiosError } from 'axios'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import {
  tenantAdminApi,
  type TenantMember,
  type TenantOverview,
  type TenantUsageSummary,
} from '@/teacher/api/tenantAdmin'

const auth = useAuthStore()
const loading = ref(true)
const days = ref(30)
const overview = ref<TenantOverview | null>(null)
const members = ref<TenantMember[]>([])
const usage = ref<TenantUsageSummary | null>(null)
const togglingId = ref('')
const createOpen = ref(false)
const creating = ref(false)
const formRef = ref<FormInstance>()

const form = reactive({
  role: 'student' as 'student' | 'teacher',
  username: '',
  email: '',
  password: '',
})

const rules: FormRules = {
  username: [{ required: true, min: 3, max: 64, message: '请输入 3–64 位用户名', trigger: 'blur' }],
  email: [{ required: true, type: 'email', message: '请输入有效邮箱', trigger: 'blur' }],
  password: [
    { required: true, min: 8, message: '密码至少 8 位', trigger: 'blur' },
    { pattern: /^(?=.*[A-Za-z])(?=.*\d).+$/, message: '密码需包含字母与数字', trigger: 'blur' },
  ],
}

function formatNumber(n: number) {
  return n.toLocaleString('zh-CN')
}

function agentLabel(agent: string) {
  const map: Record<string, string> = {
    qa_agent: 'QA Agent（智能问答）',
    qa: 'QA Agent（智能问答）',
    teaching_copilot: 'Teaching Copilot（教研助手）',
    exam: 'Exam Agent（试卷批改）',
    exam_agent: 'Exam Agent（试卷批改）',
    resume: 'Resume Agent（简历审查）',
    interview: 'Interview Agent（模拟面试）',
    learning_advisor: 'Learning Advisor（学习顾问）',
    supervisor: 'Supervisor（多 Agent 编排）',
  }
  return map[agent] || agent
}

function roleText(role: string) {
  return role === 'admin' ? '管理员' : role === 'teacher' ? '教师' : '学生'
}

function barWidth(calls: number) {
  const max = Math.max(1, ...(usage.value?.by_agent.map(item => item.calls) ?? [1]))
  return `${Math.max(8, Math.round((calls / max) * 100))}%`
}

async function loadUsage() {
  try {
    const { data } = await tenantAdminApi.usage(days.value)
    usage.value = data
  } catch {
    ElMessage.error('AI 用量数据加载失败')
  }
}

async function loadAll() {
  loading.value = true
  try {
    const [ov, mem, usg] = await Promise.all([
      tenantAdminApi.overview(),
      tenantAdminApi.members(),
      tenantAdminApi.usage(days.value),
    ])
    overview.value = ov.data
    members.value = mem.data.members
    usage.value = usg.data
  } catch {
    ElMessage.error('加载机构管理数据失败')
  } finally {
    loading.value = false
  }
}

function openCreateModal() {
  form.role = 'student'
  form.username = ''
  form.email = ''
  form.password = ''
  createOpen.value = true
}

async function submitMember() {
  if (creating.value || !formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return
  creating.value = true
  try {
    const { data } = await tenantAdminApi.createMember({ ...form })
    members.value.unshift(data)
    if (overview.value) {
      overview.value.total_members += 1
      overview.value.active_members += 1
      if (data.role === 'teacher') overview.value.teacher_count += 1
      else overview.value.student_count += 1
    }
    createOpen.value = false
    ElMessage.success(`已创建${roleText(data.role)}账号 ${data.username}`)
  } catch (error) {
    const detail = isAxiosError(error) ? error.response?.data?.detail : undefined
    ElMessage.error(typeof detail === 'string' ? detail : '创建成员失败，请检查输入')
  } finally {
    creating.value = false
  }
}

async function toggleStatus(member: TenantMember) {
  togglingId.value = member.id
  try {
    const { data } = await tenantAdminApi.updateMemberStatus(member.id, !member.is_active)
    member.is_active = data.is_active
    ElMessage.success(data.is_active ? `已启用 ${member.username}` : `已停用 ${member.username}`)
  } catch (error) {
    const detail = isAxiosError(error) ? error.response?.data?.detail : undefined
    ElMessage.error(typeof detail === 'string' ? detail : '状态更新失败')
  } finally {
    togglingId.value = ''
  }
}

onMounted(() => { void loadAll() })
</script>

<style scoped>
.tenant-admin-page { max-width: 1120px; margin: 0 auto; padding: 20px clamp(14px, 3vw, 28px) 40px; }
.page-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 14px; margin-bottom: 20px; }
.page-head h1 { margin: 0 0 6px; font-size: clamp(22px, 3vw, 28px); color: var(--edu-ink); }
.subtitle { margin: 0; color: var(--edu-muted); font-size: 14px; }
.head-actions { display: flex; align-items: center; gap: 10px; }
.window-select, .native-select { height: 40px; padding: 0 12px; border: 1px solid var(--edu-border); border-radius: 10px; background: var(--edu-surface); color: var(--edu-ink); font-size: 14px; }
.native-select { width: 100%; height: 44px; }
.kpi-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 14px; margin-bottom: 20px; }
.kpi-card { padding: 16px 18px; border: 1px solid var(--edu-border); border-radius: 14px; background: var(--edu-surface); display: flex; flex-direction: column; gap: 6px; }
.kpi-label { font-size: 13px; color: var(--edu-muted); }
.kpi-value { font-size: 26px; line-height: 1.2; color: var(--edu-accent); }
.kpi-sub { font-size: 12px; color: var(--edu-muted); }
.panel { padding: 18px 20px; border: 1px solid var(--edu-border); border-radius: 14px; background: var(--edu-surface); margin-bottom: 18px; }
.panel h2 { margin: 0 0 14px; font-size: 17px; color: var(--edu-ink); }
.panel-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
.panel-head h2 { margin: 0; }
.member-count, .empty-hint { color: var(--edu-muted); font-size: 13px; }
.agent-bars { display: flex; flex-direction: column; gap: 12px; }
.bar-meta { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 6px; font-size: 13px; margin-bottom: 5px; }
.bar-meta span { color: var(--edu-muted); }
.bar-track { height: 10px; border-radius: 999px; background: var(--edu-soft); overflow: hidden; }
.bar-fill { height: 100%; border-radius: 999px; background: var(--edu-accent); transition: width 220ms ease; }
.table-wrap { overflow-x: auto; }
.member-table { width: 100%; border-collapse: collapse; font-size: 14px; }
.member-table th, .member-table td { text-align: left; padding: 11px 10px; border-bottom: 1px solid var(--edu-border); }
.member-table th { color: var(--edu-muted); font-weight: 600; font-size: 13px; }
.role-pill, .status-pill { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; }
.role-pill { background: var(--edu-soft); color: var(--edu-accent); }
.status-pill { background: #fbe9e7; color: #b71c1c; }
.status-pill.active { background: #e4f7f4; color: #087a79; }
</style>
