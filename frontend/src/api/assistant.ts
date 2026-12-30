export type AssistantActionType = 'study_plan' | 'practice' | 'retest' | 'resume_version'

export interface AssistantWorkflow {
  workflow_id: string
  draft_ids: string[]
  steps: Array<{ id: string; action_type: AssistantActionType; step: number }>
  links: Array<{ label: string; url: string }>
}
