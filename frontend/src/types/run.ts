export type Stage = 'planning' | 'draft_content' | 'review_content' | 'revise_content' | 'revise_requested' | 'create_document'
export type RunStatus = 'running' | 'completed' | 'needs_attention' | 'failed' | 'timeout'

export interface Review {
  draft_version: number
  outcome: 'passed' | 'failed'
  feedback: string
}
export interface Step {
  stage: Stage
  description: string | null
  status: 'running' | 'completed' | 'failed'
  draft_version: number | null
  automatic_revision: number | null
  review: Review | null
}
export interface Draft {
  title: string
  document_type: string
  assumptions: string[]
  markdown: string
  draft_version: number
  revision_count: number
  automatic_revisions: number
  review: Review
  document_url: string | null
}
export interface RunFailure {
  status_code: number
  code: string
  message: string
}
export interface Run {
  id: string
  correlation_id: string
  status: RunStatus
  operation: 'generation' | 'revision'
  stages: Step[]
  draft: Draft | null
  error: RunFailure | null
}
