import client from '@/api/client'

export interface ClassInvitation {
  id: string
  name: string
  course_id: string
  course_ids: string[]
  course_titles?: Record<string, string>
  joined: boolean
}

export const invitationApi = {
  invitation: (id: string) => client.get<ClassInvitation>(`/teaching/invitations/${encodeURIComponent(id)}`),
  join: (id: string) => client.post<ClassInvitation>(`/teaching/invitations/${encodeURIComponent(id)}/join`),
}
