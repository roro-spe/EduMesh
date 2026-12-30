export function resumeReviewAction(status: string): string {
  if (status === 'done') return '查看报告'
  if (status === 'failed') return '查看失败原因'
  return '查看进度'
}
