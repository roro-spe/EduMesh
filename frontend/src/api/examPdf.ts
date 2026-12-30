import client from './client'

export async function downloadExamPdf(id: string, filename: string) {
  const { data } = await client.get<Blob>(`/exam/papers/${id}/pdf`, { responseType: 'blob' })
  const href = URL.createObjectURL(data)
  const link = document.createElement('a')
  link.href = href
  link.download = filename
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(href), 30000)
}
