export interface VersionSummary {
  id: string
  version_number: number
  created_at: string
  note: string
  workflow_name: string
  step_count: number
  dependency_count: number
  matches_draft: boolean
}

export interface VersionList {
  edit_revision?: string
  draft_revision: string
  publish_error: string
  versions: VersionSummary[]
}

export interface VersionDiff {
  draft_revision: string
  changes: Array<{
    kind: 'added' | 'removed' | 'changed' | 'moved'
    step_id: string
    step_name: string
    fields: string[]
  }>
  changed_fields: string[]
  dependencies: { added: number; removed: number; changed: number }
  total_changes: number
  truncated: boolean
}

export interface VersionRun {
  run_id: string
  workflow_id: string
  version_id: string
  version_number: number
  status: string
  queued: boolean
}

export interface VersionPerformance {
  version_id: string
  version_number: number
  sampled: number
  executed: number
  not_dispatched: number
  unknown: number
  completed: number
  failed: number
  stopped: number
  completion_rate: number | null
  timed_runs: number
  p50_ms: number | null
  p95_ms: number | null
  ai_tokens: number
  token_runs: number
  takeover_count: number
  takeover_runs: number
  rows: {
    auto_confirmed: number
    manual_confirmed: number
    pending: number
    reopened: number
  }
}

export interface VersionPerformanceReport {
  limit: number
  selected: VersionPerformance
  baseline: VersionPerformance | null
}
