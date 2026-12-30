import type { AxiosRequestConfig } from 'axios'
import client from '@/api/client'

export interface Chapter { id: string; title: string; content: string }
export interface CourseDraft { title: string; description: string; chapters: Chapter[] }
export interface CourseSummary {
  id: string
  title: string
  revision: number
  chapter_count: number
  updated_at: string
  published_at: string | null
  class_ids: string[]
  is_published: boolean
  has_changes: boolean
}
export interface EditableCourse extends CourseSummary { draft: CourseDraft }

const base = '/teaching/courses'
export const coursesApi = {
  list: () => client.get<{ items: CourseSummary[] }>(base),
  get: (id: string) => client.get<EditableCourse>(base + '/' + id),
  create: (draft: CourseDraft) => client.post<EditableCourse>(base, draft),
  update: (course: EditableCourse, draft: CourseDraft) =>
    client.put<EditableCourse>(base + '/' + course.id, { revision: course.revision, draft }),
  publish: (course: EditableCourse, class_ids: string[]) =>
    client.post<EditableCourse>(base + '/' + course.id + '/publish', { revision: course.revision, class_ids }),
  withdraw: (course: EditableCourse) =>
    client.post<EditableCourse>(base + '/' + course.id + '/withdraw', { revision: course.revision }),
  importFile: (file: File, options?: Pick<AxiosRequestConfig, 'signal' | 'onUploadProgress'>) => {
    const body = new FormData()
    body.append('file', file)
    return client.post<{ chapters: Chapter[] }>(base + '/import', body, options)
  },
}
