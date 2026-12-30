import client from '@/api/client'

export interface TenantOverview {
  tenant_id: string
  slug: string
  name: string
  plan: string
  created_at: string | null
  total_members: number
  teacher_count: number
  student_count: number
  active_members: number
}

export interface TenantMember {
  id: string
  username: string
  email: string
  role: 'admin' | 'teacher' | 'student'
  is_active: boolean
  created_at: string | null
}

export interface TenantUsageSummary {
  tenant_id: string
  window_days: number
  total_calls: number
  total_tokens: number
  prompt_tokens: number
  completion_tokens: number
  avg_latency_ms: number
  fallback_rate: number
  by_agent: Array<{ agent_type: string; calls: number; tokens: number; avg_latency_ms: number }>
  by_model: Array<{ model_id: string; calls: number; tokens: number }>
}

export interface CreateTenantMemberPayload {
  username: string
  email: string
  password: string
  role: 'teacher' | 'student'
}

export const tenantAdminApi = {
  overview: () => client.get<TenantOverview>('/tenant-admin/overview'),
  members: () => client.get<{ tenant_id: string; members: TenantMember[] }>('/tenant-admin/members'),
  createMember: (payload: CreateTenantMemberPayload) => client.post<TenantMember>('/tenant-admin/members', payload),
  updateMemberStatus: (memberId: string, is_active: boolean) =>
    client.patch<TenantMember>(`/tenant-admin/members/${memberId}`, { is_active }),
  usage: (days = 30) => client.get<TenantUsageSummary>('/tenant-admin/usage', { params: { days } }),
}
