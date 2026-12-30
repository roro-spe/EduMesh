import axios from 'axios'
import client from '@/api/client'

export interface StudentProfile {
  nickname: string | null
  school: string | null
  education: string | null
  major: string | null
  enrollment_year: number | null
  graduation_year: number | null
  interests: string | null
  learning_goals: string | null
  target_position: string | null
}

// Use the page's captured session and handle errors there without displaying server details.
const profileClient = axios.create({ baseURL: client.defaults.baseURL, timeout: client.defaults.timeout })
const path = '/student/profile'

function requestConfig(token: string, signal: AbortSignal) {
  return { headers: { Authorization: `Bearer ${token}` }, signal }
}

export const studentProfileApi = {
  async get(token: string, signal: AbortSignal) {
    const { data } = await profileClient.get<StudentProfile>(path, requestConfig(token, signal))
    return data
  },
  async update(patch: Partial<StudentProfile>, token: string, signal: AbortSignal) {
    const { data } = await profileClient.patch<StudentProfile>(path, patch, requestConfig(token, signal))
    return data
  },
}
