import { lazy, memo, Suspense, useState } from 'react'
import { ArrowLeft, ChevronRight, Plus, Trash2 } from 'lucide-react'
import { api } from '../../api/client'
import { ACTION_DEFS, createNewStep } from '../../constants/actions'
import type { Workflow, WorkflowStep } from '../../types'
import { findStepInTree, updateStepInTree, deleteStepInTree } from '../WorkflowEditor/stepTree'
import { buildStepVisualSummary } from '../WorkflowEditor/stepRegistry'
import { Resource, message } from './Resource'

const Inspector = lazy(() => import('../WorkflowEditor/StepInspector').then(m => ({ default: m.StepInspector })))

type Summaries = Awaited<ReturnType<typeof api.workflowSummaries>>
export type Selection = { id: string; summaries?: Summaries; repairStepId?: string }
type Props = {
  selection: Selection
  inspect: (open: boolean) => void
  leave: () => void
  saved: () => void
  changed: (state: 'dirty' | 'saving') => void
}

function Outline({ steps, select }: { steps: WorkflowStep[]; select: (id: string) => void }) {
  return <ol>{steps.map((step, index) =>
    <li key={step.id}>
      <button className="rn-node" onClick={() => select(step.id)}>
        <span>{String(index + 1).padStart(2, '0')}</span>
        <div><strong>{step.name}{!step.enabled && ' · 已禁用'}</strong>
          <small>{buildStepVisualSummary(step).plainText || step.type}</small>
        </div><ChevronRight/>
      </button>
      {!!step.children?.length && <Outline steps={step.children} select={select}/>}
      {!!step.else_children?.length && <><small>否则</small><Outline steps={step.else_children} select={select}/></>}
    </li>)}</ol>
}

function Draft({ initial, selection, summaries, leave, saved, changed, inspect }: Props & {
  initial: Workflow; summaries: Summaries
}) {
  const [draft, setDraft] = useState(initial)
  const [selected, setSelected] = useState(selection.repairStepId || '')
  function select(id: string) {
    setSelected(id)
    inspect(!!id)
  }
  const [saving, setSaving] = useState(false)
  const [notice, notify] = useState('')
  const step = findStepInTree(draft.steps, selected)
  const scriptOnly = !initial.steps.length && !!initial.script_code.trim()
  function update(patch: Partial<Workflow>) {
    changed('dirty')
    setDraft(d => ({ ...d, ...patch }))
  }
  async function save() {
    if (saving || !draft.name.trim()) return
    if (draft === initial) return leave()
    changed('saving')
    setSaving(true)
    notify('')
    try {
      await api.updateWorkflow(initial.id, {
        expected_edit_revision: initial.edit_revision,
        name: draft.name.trim(),
        ...(draft.steps !== initial.steps ? { steps: draft.steps } : {}),
      })
      saved()
    } catch (e) {
      notify(message(e))
      setSaving(false)
      changed('dirty')
    }
  }
  return <>
    <div className="rn-bar">
      <button aria-label={selection.repairStepId ? '返回任务' : '返回流程'} disabled={saving} onClick={leave}><ArrowLeft/></button>
      <input aria-label="流程名称" value={draft.name} disabled={saving} onChange={e => update({ name: e.target.value })}/>
      {draft !== initial && <small>未保存</small>}
      <button className="rn-primary" onClick={save} disabled={saving || !draft.name.trim()}>{saving ? '保存中' : '保存'}</button>
    </div>
    {notice && <button className="rn-notice" role="alert" onClick={() => notify('')}>{notice}</button>}
    <div className="rn-editor-body" ref={node => { if (node) node.inert = saving }}>
      {step ? <>
        <div className="rn-bar">
          <button onClick={() => select('')}><ArrowLeft/>步骤列表</button>
          <button className="rn-danger" onClick={() => {
            if (window.confirm('删除此步骤及其所有子步骤？保存后生效。')) {
              update({ steps: deleteStepInTree(draft.steps, step.id) })
              select('')
            }
          }}><Trash2/>删除步骤</button>
        </div>
        <div className="rn-properties"><Suspense fallback="正在加载属性…">
          <Inspector step={step} workflow={draft} allWorkflows={summaries}
            onNotify={notify} onSelectStep={select}
            onLink={(steps, focus) => { update({ steps }); select(focus) }}
            onChange={next => update({ steps: updateStepInTree(draft.steps, step.id, () => next) })}/>
        </Suspense></div>
      </> : <div className="rn-canvas">
        {scriptOnly ? <><p>此流程仅含脚本，请在完整工作台中修改代码。</p><pre>{draft.script_code}</pre></> : <>
          <Outline steps={draft.steps} select={select}/>
          <label><Plus/>添加步骤
            <select aria-label="添加步骤" value="" onChange={e => {
              const next = createNewStep(e.target.value)
              update({ steps: [...draft.steps, next] })
              select(next.id)
            }}>
              <option value="" disabled>选择动作</option>
              {ACTION_DEFS.map(action => <option value={action.type} key={action.type}>{action.label}</option>)}
            </select>
          </label>
        </>}
      </div>}
    </div>
  </>
}

export default memo(function Editor(props: Props) {
  const { id, repairStepId, summaries } = props.selection
  return <Resource load={async signal => {
    const [initial, rows] = await Promise.all([api.getWorkflow(id, signal), summaries ?? api.workflowSummaries(signal)])
    if (repairStepId && !findStepInTree(initial.steps, repairStepId)) {
      throw new Error('当前主流程中找不到这一步，请在工作台核对流程版本和子流程。')
    }
    return { initial, rows }
  }}
    fallback={<button onClick={props.leave}>返回流程</button>}>
    {({ initial, rows }) => <Draft {...props} initial={initial} summaries={rows}/>}
  </Resource>
})
