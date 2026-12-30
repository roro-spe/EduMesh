export interface ShareableExam {
  id: string
  title: string
  my_submission?: Pick<MySubmissionItem, 'submission_id' | 'status'>
}

export type QuestionType = 'single_choice' | 'multi_choice' | 'judge' | 'short_answer' | 'code'

export interface PaperQuestion {
  question_type: QuestionType
  content: string
  correct_answer: string
  score: number | null
  knowledge_tag: string
  answer_source?: 'model' | null
}

export interface ReviewDetail {
  submission_id: string
  student_id: string
  pre_review_summary: {
    total_score: number
    full_score: number
    by_question: Array<{
      question_id: string
      question_no: number
      question_type: string
      full_score: number
      score: number
      content?: string
      student_answer: string
      correct_answer?: string
      ai_feedback: string
      needs_review: boolean
      requires_manual_score?: boolean
      point_results?: Array<{
        point_score: number
        point_desc: string
        earned: boolean
        missing?: string
      }>
      test_cases_passed?: number
      test_cases_total?: number
      sandbox_skipped?: boolean
      quality_feedback?: string[]
      teacher_comment?: string
      final_score?: number
    }>
  }
  weak_points: Array<{ tag: string; wrong_count: number; total_count?: number; question_nos?: number[]; suggestion?: string }>
  weak_points_summary: string
}

export interface MySubmissionItem {
  submission_id: string
  exam_id: string
  exam_title: string
  status: string
  submitted_at: string
}
