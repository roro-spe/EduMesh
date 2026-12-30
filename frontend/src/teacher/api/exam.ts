import client from '@/api/client'
import type { AxiosRequestConfig } from 'axios'
import type { ShareableExam, ReviewDetail, PaperQuestion } from '@/api/exam'

export interface PaperRecognition {
  questions: PaperQuestion[]
  warnings: string[]
  contains_answers: boolean
}
export interface PaperDraft {
  title: string
  description: string
  questions: PaperQuestion[]
  reference_text?: string
}

export interface ManagedPaper extends ShareableExam {
  is_active: boolean
  published_once?: boolean
  catalog_visible: boolean
  revision: number
  paper_filename: string | null
  due_date?: string | null
  class_id?: string | null
  course_id?: string | null
  authoring_draft?: PaperDraft
  published_exams?: ManagedPaper[]
}

export interface PendingReviewItem {
  submission_id: string
  requires_resubmission?: boolean
  student_name: string
  exam_title: string
  submitted_at: string
  pre_review: {
    total_score: number
    full_score: number
    needs_review_count: number
  }
  weak_points: Array<{ tag: string; wrong_count: number; total_count?: number; question_nos?: number[]; suggestion?: string }>
}

export interface ConfirmRequest {
  action: 'approve' | 'modify'
  modifications: Array<{
    question_id: string
    new_score?: number
    comment?: string
  }>
}

export interface ConfirmResponse {
  submission_id: string
  status: string
  final_score: number
  full_score: number
  score_rate: number
  weak_points: Array<{ tag: string; wrong_count: number; total_count?: number; question_nos?: number[]; suggestion?: string }>
  weak_points_summary: string
}

export const examApi = {
  listManagedPapers: () => client.get<{ items: ManagedPaper[] }>('/exam/management'),
  createPaper: (paper: PaperDraft) => client.post<ManagedPaper>('/exam/management', paper),
  managedPaper: (id: string) => client.get<ManagedPaper>(`/exam/management/${id}`),
  savePaper: (id: string, revision: number, paper: PaperDraft) =>
    client.put<ManagedPaper>(`/exam/management/${id}`, { ...paper, revision }),
  saveChatPaper: (turn: string) => client.post<ManagedPaper>(`/exam/management/from-chat/${encodeURIComponent(turn)}`),
  publishPaper: (
    id: string,
    revision: number,
    catalog_visible: boolean,
    classId?: string,
    courseId?: string,
    options?: { classIds?: string[]; dueDate?: string | null },
  ) =>
    client.post<ManagedPaper>(`/exam/management/${id}/publish`, {
      revision,
      catalog_visible,
      ...(options?.classIds?.length ? { class_ids: options.classIds } : (classId ? { class_id: classId } : {})),
      ...(courseId ? { course_id: courseId } : {}),
      ...(options?.dueDate ? { due_date: options.dueDate } : {}),
    }),
  deactivatePaper: (id: string, revision: number) =>
    client.post<ManagedPaper>(`/exam/management/${id}/deactivate`, { revision }),
  duplicatePaper: (id: string) =>
    client.post<ManagedPaper>(`/exam/management/${id}/duplicate`),
  uploadPaperPdf: (id: string, revision: number, file: File, options?: Pick<AxiosRequestConfig, 'signal' | 'onUploadProgress'>) => {
    const data = new FormData()
    data.append('revision', String(revision))
    data.append('file', file)
    return client.put<ManagedPaper>(`/exam/management/${id}/pdf`, data, options)
  },
  recognizePaper: (id: string, file?: File, options?: Pick<AxiosRequestConfig, 'signal' | 'onUploadProgress'>) => {
    const data = new FormData()
    if (file) data.append('file', file)
    return client.post<PaperRecognition>(`/exam/management/${id}/recognize`, data, options)
  },
  draftPaperAnswers: (id: string, questions: PaperQuestion[]) =>
    client.post<{ items: Array<{ number: number; answer: string }> }>(
      `/exam/management/${id}/draft-answers`, { questions }, { timeout: 150000 },
    ),
  listShareableExams: () =>
    client.get<{ items: ShareableExam[] }>('/exam/shareable-exams'),
  getPendingReviews: () =>
    client.get<{ items: PendingReviewItem[]; total: number }>('/exam/pending-reviews'),
  getSubmissionReviewTeacher: (submissionId: string) =>
    client.get<ReviewDetail>(`/exam/submissions/${submissionId}/review`),

  confirmReview: (submissionId: string, data: ConfirmRequest) =>
    client.post<ConfirmResponse>(`/exam/submissions/${submissionId}/confirm`, data),

  returnForResubmission: (submissionId: string, submittedAt: string | null) =>
    client.post<{ submission_id: string; status: 'submitted' }>(
      `/exam/submissions/${submissionId}/return-for-resubmission`, { submitted_at: submittedAt },
    ),
}
