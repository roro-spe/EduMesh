import type { SessionListItem } from '@/student/api/interview'

export function interviewNeedsRestart(session: SessionListItem, userId?: string): boolean {
  if (session.status !== 'in_progress') return false
  if (session.can_resume !== undefined) return !session.can_resume
  if (!userId) return false
  try { return sessionStorage.getItem(`edu:unavailable:${userId}:${session.session_id}`) === '1' }
  catch { return false }
}
