import type { AxiosRequestConfig } from 'axios'
import client from '@/api/client'
import type { ShareableExam, ReviewDetail, PaperQuestion, MySubmissionItem } from '@/api/exam'

export interface CatalogPaper extends ShareableExam {
  description: string | null
  paper_filename: string | null
}

export interface StudentPaper extends CatalogPaper {
  questions: Array<Pick<PaperQuestion, 'question_type' | 'content' | 'score'> & { question_no: number }>
}

export interface ExamSubmitResponse {
  submission_id: string
  status: string
  message: string
}

export type ExamResult = ReviewDetail & { status: 'published'; exam_id?: string; course_id?: string | null }
export type ExamSubmissionDetail = ExamResult | {
  submission_id: string
  exam_id?: string
  status: 'submitted' | 'ai_processing' | 'pending_review' | 'reviewed'
  error_message?: string | null
}

export const examApi = {
  catalog: () => client.get<{ items: CatalogPaper[] }>('/exam/catalog'),
  paper: (id: string) => client.get<StudentPaper>(`/exam/papers/${encodeURIComponent(id)}`),
  getShareableExam: (examId: string) =>
    client.get<ShareableExam>(`/exam/shareable-exams/${encodeURIComponent(examId)}`),

  listMySubmissions: () =>
    client.get<{ items: MySubmissionItem[] }>('/exam/my-submissions'),

  submit: (examId: string, file: File, options?: Pick<AxiosRequestConfig, 'signal' | 'onUploadProgress'>) => {
    const form = new FormData()
    form.append('exam_id', examId)
    form.append('file', file)
    return client.post<ExamSubmitResponse>('/exam/submit', form, {
      ...options,
    })
  },

  getSubmissionReview: (submissionId: string) =>
    client.get<ExamSubmissionDetail>(`/exam/my-submissions/${submissionId}`),
}
