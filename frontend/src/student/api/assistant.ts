import client from '@/api/client'
import type { AssistantActionType } from '@/api/assistant'

export type AssistantDraftStatus = 'draft' | 'failed' | 'confirmed' | 'cancelled'

export interface AssistantDraft {
  id: string
  action_type: AssistantActionType
  payload: Record<string, unknown>
  source?: unknown
  status: AssistantDraftStatus
  result?: unknown
  created_at?: string
  confirmed_at?: string | null
  revision: number
  workflow_id: string
  step?: number
  depends_on?: string | null
}

export const assistantApi = {
  drafts: (workflowId: string) => client.get<{ items: AssistantDraft[]; total: number }>('/assistant/drafts', { params: { workflow_id: workflowId } }),
  updateDraft: (id: string, revision: number, payload: Record<string, unknown>) => client.patch<AssistantDraft>(`/assistant/drafts/${encodeURIComponent(id)}`, { revision, payload }),
  confirmDraft: (id: string, revision: number, payload?: Record<string, unknown>) => client.post<AssistantDraft>(`/assistant/drafts/${encodeURIComponent(id)}/confirm`, { revision, ...(payload ? { payload } : {}) }),
  cancelDraft: (id: string, revision: number) => client.post<AssistantDraft>(`/assistant/drafts/${encodeURIComponent(id)}/cancel`, { revision }),
}
