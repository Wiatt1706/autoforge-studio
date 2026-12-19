import type { WorkspaceDraft } from '../../api/client'
import type { WorkflowStep } from '../../types'

// Only update structured bindings. Script bodies, literal messages and unrelated
// pool references are never rewritten by a name change.
export function renameDraft(draft: WorkspaceDraft, key: keyof WorkspaceDraft, name: string): WorkspaceDraft {
  const { workflow, table_draft: table } = draft
  if (key === 'workflow') return workflow ? { ...draft, workflow: { ...workflow, name } } : draft
  if (!table || name === table.name) return draft
  const previous = table.name
  function rebind(step: WorkflowStep): WorkflowStep {
    const binds = step.type.startsWith('pool_') || step.type === 'loop' && step.params.loop_mode === 'data_pool'
    return {
      ...step,
      params: binds && step.params.pool_name === previous ? { ...step.params, pool_name: name } : step.params,
      children: step.children.map(rebind),
      else_children: step.else_children.map(rebind),
    }
  }
  return {
    table_draft: { ...table, name },
    workflow: workflow ? { ...workflow, steps: workflow.steps.map(rebind) } : null,
  }
}
