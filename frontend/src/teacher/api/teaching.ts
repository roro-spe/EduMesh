import client from '@/api/client'

export interface TeachingClass {
  id: string
  name: string
  course_id: string
  course_ids: string[]
  member_count: number
}

export interface ClassDetail extends Omit<TeachingClass, 'member_count'> {
  progress_course_id: string | null
  progress_courses: Array<{ id: string; title: string | null; total: number | null }>
  members: Array<{ id: string; username: string; completed_chapters: number; ongoing_chapters: number }>
  exams: Array<{ id: string; title: string; published_at: string }>
}

export interface ClassExamStats {
  graded_count: number
  avg_score: number | null
  max_score: number | null
  min_score: number | null
  full_score: number | null
  pass_rate: number | null
}

export interface ClassExamReport {
  id: string
  title: string
  class_name: string
  course_id: string | null
  expected: number
  submitted: number
  published: number
  stats?: ClassExamStats
  roster: Array<{
    student_id: string
    username: string
    submission_id: string | null
    status: string | null
    score?: number | null
    full_score?: number | null
    score_rate?: number | null
    submitted_at?: string | null
    published_at?: string | null
  }>
  weak_points: Array<{ tag: string; wrong_count: number; affected_students: number; eligible_students: number; lost_points: number }>
  remediation: Array<{ tag: string; assigned: number; completed: number; retested: number; mean_delta: number | null }>
}

export const teachingApi = {
  list: () => client.get<{ items: TeachingClass[]; courses: string[]; course_titles: Record<string, string> }>('/teaching/classes'),
  create: (name: string, courseIds: string[]) => client.post<TeachingClass>('/teaching/classes', { name, course_ids: courseIds }),
  updateCourses: (id: string, courseIds: string[]) =>
    client.put(`/teaching/classes/${encodeURIComponent(id)}/courses`, { course_ids: courseIds }),
  detail: (id: string, courseId?: string) => client.get<ClassDetail>(`/teaching/classes/${encodeURIComponent(id)}`, {
    params: { course_id: courseId || undefined },
  }),
  report: (id: string) => client.get<ClassExamReport>(`/teaching/exams/${encodeURIComponent(id)}`),
  exportReport: (id: string) => client.get<Blob>(`/teaching/exams/${encodeURIComponent(id)}/export`, {
    responseType: 'blob',
  }),
  assignRemediation: (id: string, tag: string) => client.post<{ eligible: number; created: number }>(
    `/teaching/exams/${encodeURIComponent(id)}/remediation`, { knowledge_tag: tag },
  ),
  confirmExamCourse: (id: string, courseId: string) =>
    client.put<{ exam_id: string; course_id: string }>(`/teaching/exams/${encodeURIComponent(id)}/course`, { course_id: courseId }),
}
