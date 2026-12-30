import client from './client'

export type ProgressStatus = 'not_started' | 'in_progress' | 'completed'
export interface LearningProgress { course_id: string; course_title?: string; chapter_id: string; title: string; status: ProgressStatus; started_at?: string | null; completed_at?: string | null }
export interface LearningTask { id: string; title: string; status: string; source_type?: string; source_id?: string | null; course_id?: string | null; chapter_id?: string | null; due_at?: string | null; weak_point?: string | null; knowledge_tag?: string | null; practice_questions?: string[]; plan_id?: string | null; position?: number }
export interface LearningPlan { id: string; title: string; status: string; start_date?: string; end_date?: string; starts_on?: string; ends_on?: string; source?: string; tasks: LearningTask[] }
export interface RetestQuestion { question_id: string; question_no: number; question_type: string; content: string; full_score: number; knowledge_tag?: string | null }
export interface RetestDraft { id: string; title: string; status: string; source_submission_id?: string; original_submission_id?: string; weak_points?: string[]; knowledge_tag?: string | null; question_count?: number; task_id?: string; questions?: RetestQuestion[] }
export interface LearningRetestAnswerResult { question_id: string; answer: string; correct_answer?: string; correct?: boolean | null; score?: number; full_score?: number; feedback?: string }
export interface LearningRetestResult { score?: number; full_score?: number; original?: { score: number | null; full_score: number | null }; comparison?: { score_delta: number | null; percentage_delta: number | null }; answers?: LearningRetestAnswerResult[]; remaining_weak_points?: string[] }
export interface LearningRetest { id: string; status: string; task_id?: string; question_count?: number; questions: RetestQuestion[]; result?: LearningRetestResult; score?: number; full_score?: number; original?: { score: number | null; full_score: number | null }; comparison?: { score_delta: number | null; percentage_delta: number | null }; answers?: LearningRetestAnswerResult[]; remaining_weak_points?: string[] }
export interface LearningSummary { progress: LearningProgress[]; plans: LearningPlan[]; tasks: LearningTask[]; retests: Array<RetestDraft & { result?: LearningRetestResult }> }

export const learningApi = {
  summary: () => client.get<LearningSummary>('/learning/summary'),
  progress: (courseId: string) => client.get<{ items: LearningProgress[] }>(`/learning/courses/${encodeURIComponent(courseId)}/progress`),
  updateProgress: (courseId: string, chapterId: string, status: ProgressStatus) => client.put<LearningProgress>(`/learning/courses/${encodeURIComponent(courseId)}/chapters/${encodeURIComponent(chapterId)}/progress`, { status }),
  createPlan: (data: { title: string; start_date?: string; end_date?: string; tasks?: Partial<LearningTask>[] }) => client.post<LearningPlan>('/learning/plans', { ...data, starts_on: data.start_date, ends_on: data.end_date }),
  getPlan: (planId: string) => client.get<LearningPlan>(`/learning/plans/${encodeURIComponent(planId)}`),
  updateTask: (taskId: string, data: Partial<Pick<LearningTask, 'status' | 'due_at' | 'title' | 'position'>>) => client.patch<LearningTask>(`/learning/tasks/${encodeURIComponent(taskId)}`, data),
  createTask: (data: Partial<LearningTask>) => client.post<LearningTask>('/learning/tasks', data),
  createRetestFromTask: (taskId: string) => client.post<RetestDraft>(`/learning/tasks/${encodeURIComponent(taskId)}/retest-draft`),
  createRetestDraft: (data: { source_submission_id?: string; weak_points?: string[]; task_id?: string }) => client.post<RetestDraft>('/learning/retests/drafts', data),
  confirmRetest: (draftId: string) => client.post<LearningRetest>(`/learning/retests/drafts/${encodeURIComponent(draftId)}/confirm`, {}),
  getRetest: (id: string) => client.get<LearningRetest>(`/learning/retests/${encodeURIComponent(id)}`),
  submitRetest: (id: string, answers: Array<{ question_id: string; answer: string }>) => client.post<LearningRetest>(`/learning/retests/${encodeURIComponent(id)}/answers`, { answers }),
}
