import client from '@/api/client'
import type { AxiosRequestConfig } from 'axios'

export interface ResumeUploadResponse {
  review_id: string
  version_id: string
  status: string
  message: string
}

export interface DimensionScore {
  key: string
  dimension: string
  score: number | null
  weight: number | null
  issues: string[]
  suggestions: string[]
}

export interface IssueItem {
  priority: 'high' | 'medium' | 'low'
  dimension: string
  description: string
  location: string
  suggestion: string
}

export interface ResumeSummary {
  highlights: string[]
  core_improvements: string[]
  overall_comment: string
  fit_assessment: string
}

export interface ReviewDetail {
  review_id: string
  version_id?: string | null
  status: 'processing' | 'done' | 'failed'
  error_msg?: string
  weighted_score?: number | null
  dimension_scores?: DimensionScore[]
  issues?: IssueItem[]
  summary?: ResumeSummary
}

export interface ReviewListItem {
  review_id: string
  version_id?: string | null
  status: string
  created_at: string
  weighted_score?: number | null
}

export interface ResumeVersion {
  id: string
  version_no: number
  name: string
  content?: string
  source?: string
  parent_version_id?: string | null
  source_review_id?: string | null
  source_interview_session_id?: string | null
  created_at?: string
  status?: 'draft' | 'processing' | 'done' | 'failed' | string
  latest_review_id?: string | null
  latest_review?: ReviewListItem | null
  reviews?: ReviewListItem[]
  interview_count?: number
}

export interface ResumeVersionDraft {
  name: string
  content: string
  source?: 'edited' | 'resume_review' | 'interview_report' | 'assistant'
  parent_version_id?: string | null
  source_review_id?: string | null
  source_interview_session_id?: string | null
}

export interface ResumeDraft extends ResumeVersionDraft {
  suggestions: string[]
}

export const resumeApi = {
  upload: (file: File, options?: Pick<AxiosRequestConfig, 'signal' | 'onUploadProgress'>) => {
    const form = new FormData()
    form.append('file', file)
    return client.post<ResumeUploadResponse>('/resume/upload', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      ...options,
    })
  },

  getReview: (reviewId: string) =>
    client.get<ReviewDetail>(`/resume/reviews/${reviewId}`),

  listReviews: () =>
    client.get<{ items: ReviewListItem[]; total: number }>('/resume/reviews'),

  deleteReview: (reviewId: string) =>
    client.delete(`/resume/reviews/${reviewId}`),

  listVersions: () => client.get<{ items: ResumeVersion[]; total: number }>('/resume/versions'),
  getVersion: (versionId: string) => client.get<ResumeVersion>(`/resume/versions/${versionId}`),
  createVersion: (data: ResumeVersionDraft) => client.post<ResumeVersion>('/resume/versions', data),
  reviewVersion: (versionId: string) =>
    client.post<{ review_id: string; version_id: string; status: string }>(`/resume/versions/${versionId}/review`),
  draftFromReview: (reviewId: string) => client.post<ResumeDraft>(`/resume/reviews/${reviewId}/draft`),
}
