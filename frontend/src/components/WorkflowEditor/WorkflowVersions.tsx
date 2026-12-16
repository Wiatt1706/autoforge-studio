import { useEffect, useState } from 'react'
import { CheckCircle2, GitCompare, History, Play, RotateCcw, Sparkles, UploadCloud } from 'lucide-react'
import { api, type ProposalKind, type WorkflowProposal } from '../../api/client'
import { t } from '../../locale'
import type { Workflow, WorkflowStep } from '../../types'
import { findStepInTree } from './stepTree'
import type { VersionDiff, VersionList, VersionSummary } from '../../types/workflowVersions'
import { Back, Empty, OpsDialog, Refresh, useConfirmation } from '../Operations'
import { ProposalPreview } from './ProposalPreview'
import { VersionPerformancePanel } from './VersionPerformance'
import { versionRequest } from './versionRequest'

interface Props {
  kind: 'versions' | ProposalKind
  saved: Workflow
  running: boolean
  close: () => void
  loadDraft: (workflow: Workflow, keepUndo?: boolean) => void
  onRunStarted: (id: string) => void
  notify: (message: string, level: 'success' | 'info' | 'warn') => void
}

const fields: Record<string, string> = {
  name: t('名称', 'Name'), description: t('描述', 'Description'), category: t('分类', 'Category'),
  tags: t('标签', 'Tags'), mode: t('模式', 'Mode'), script_code: t('Python 代码', 'Python code'),
  variables: t('变量', 'Variables'), inputs: t('输入', 'Inputs'), outputs: t('输出', 'Outputs'),
  settings: t('运行设置', 'Run settings'), type: t('类型', 'Type'), enabled: t('启用状态', 'Enabled'),
  breakpoint: t('断点', 'Breakpoint'), thumbnail: t('缩略图', 'Thumbnail'),
  delay_before_ms: t('执行前等待', 'Pre-delay'), delay_after_ms: t('执行后等待', 'Post-delay'),
  retry_count: t('重试次数', 'Retries'), retry_interval_ms: t('重试间隔', 'Retry interval'),
  on_error: t('出错处理', 'Error handling'), comment: t('备注', 'Comment'), params: t('参数', 'Parameters'),
}
const kinds = {
  added: [t('新增', 'Added'), 'ok'],
  removed: [t('移除', 'Removed'), 'bad'],
  changed: [t('修改', 'Changed'), 'info'],
  moved: [t('移动', 'Moved'), 'warn'],
}
const versionsTitle = t('发布与版本', 'Publish & versions')
const historyTitle = t('版本历史', 'Version history')
const refreshMessage = t('草稿或子流程已变更，请刷新后重新核对。', 'The draft or a subworkflow changed. Refresh and review again.')

// Compare the original server response, before the editor hydrates scripts and optional fields.
// Run activity must not make an unchanged draft appear stale.
function definition(wf: Workflow) {
  return JSON.stringify([wf.id, wf.name, wf.description, wf.category, wf.tags, wf.mode, wf.script_code,
    wf.steps, wf.variables, wf.inputs, wf.outputs, wf.settings, wf.hotkey])
}

function Changes({ diff, before, after }: { diff: VersionDiff; before?: WorkflowStep[]; after?: WorkflowStep[] }) {
  function details(id: string, keys: string[]) {
    // Only the proposal view includes values. Never display the original input text.
    if (!before || !after) return names(keys)
    const old = findStepInTree(before, id)
    const next = findStepInTree(after, id)
    if (old && next?.type === 'wait') {
      const duration = old.params.ms + ' ms'
      return duration + ' → ' + (next.params.smart_wait ? t('智能等待', 'Smart wait') : next.params.ms + ' ms')
    }
    if (next && ['text_input', 'web_input'].includes(next.type)) {
      return t('固定文本', 'Fixed text') + ' → ' + next.params.text
    }
    return names(keys)
  }
  const { added, changed, removed } = diff.dependencies
  const names = (keys: string[]) => keys.map(key => fields[key] || key).join(t('、', ', '))
  return <>
    {diff.changed_fields.length > 0 && <p>{t('流程变更', 'Workflow changes')} · {names(diff.changed_fields)}</p>}
    {!!(added || removed || changed) && <p>{t('子流程', 'Subworkflows')} · {t(
      `新增 ${added}，修改 ${changed}，移除 ${removed}`,
      `${added} added, ${changed} changed, ${removed} removed`,
    )}</p>}
    <ul className="divide-y divide-slate-100">
      {diff.changes.map(({ kind, step_id, step_name, fields }, i) => (
        <li key={i} className="flex items-start gap-2 py-2">
          <span className={'badge ' + kinds[kind][1]}>{kinds[kind][0]}</span>
          <div className="min-w-0">
            <strong title={step_id}>{step_name || step_id}</strong>
            {fields.length > 0 && <p className="text-xs mt-0.5">{details(step_id, fields)}</p>}
          </div>
        </li>
      ))}
    </ul>
    {diff.truncated && <p className="note warn">{t('变更较多，仅显示部分步骤。', 'Only some changed steps are shown.')}</p>}
  </>
}

function VersionDetails({ version, diff, error }: { version: VersionSummary; diff?: VersionDiff; error: string }) {
  const n = version.version_number
  return <div className="ops-body scroll space-y-3">
    <div className="space-y-1">
      <h3>v{n} · {version.workflow_name}</h3>
      <small>{version.created_at} · {t(
        `${version.step_count} 步 · ${version.dependency_count} 个子流程`,
        `${version.step_count} steps · ${version.dependency_count} subworkflows`,
      )}</small>
      {version.note && <p className="whitespace-pre-wrap">{version.note}</p>}
    </div>
    <div className="bar pt-3 border-t border-slate-200">
      <strong className="inline-flex gap-1.5 items-center">
        <GitCompare size={15}/> v{n} → {t('当前草稿', 'Current draft')}
      </strong>
      {diff && <span className="badge">{t(`${diff.total_changes} 处变更`, `${diff.total_changes} changes`)}</span>}
    </div>
    {version.matches_draft || diff?.total_changes === 0
      ? <p className="note ok flex items-center gap-2"><CheckCircle2 size={16}/>{t('与已保存的草稿一致', 'Matches the saved draft')}</p>
      : diff ? <Changes diff={diff}/> : !error && <p role="status">{t('正在比较…', 'Comparing…')}</p>}
  </div>
}

export function WorkflowVersions({ kind, saved, running, close, loadDraft, onRunStarted, notify }: Props) {
  const ai = kind !== 'versions'
  const [result, setResult] = useState<WorkflowProposal>()
  const [list, setList] = useState<VersionList>()
  const [selectedId, select] = useState('')
  const [diff, setDiff] = useState<VersionDiff>()
  const [performance, setPerformance] = useState(false)
  const [note, setNote] = useState('')
  const [revision, refresh] = useState(0)
  const [error, setError] = useState('')
  const [stale, setStale] = useState(false)
  const [busy, setBusy] = useState(false)
  const { ask, dialog } = useConfirmation()
  const selected = list?.versions.find(v => v.id === selectedId) ?? list?.versions[0]
  const matching = list?.versions.find(v => v.matches_draft)
  const loading = !list && !result && !error && !stale
  const conflict = ai
    ? t('草稿或建议已过期，请关闭后重新生成。', 'Draft or proposal out of date. Close and generate again.')
    : refreshMessage
  function showError(e: unknown) {
    setError(e instanceof Error && 'status' in e && e.status === 409 ? conflict : String(e))
  }

  function reload() {
    setList(undefined)
    setDiff(undefined)
    setError('')
    setStale(false)
    refresh(n => n + 1)
  }

  useEffect(() => versionRequest(async signal => {
    const data = await api.listWorkflowVersions(saved.id, signal)
    // New servers include the root revision alongside the dependency digest.
    const stale = data.edit_revision && saved.edit_revision
      ? data.edit_revision !== saved.edit_revision
      : definition(await api.getWorkflow(saved.id, signal)) !== definition(saved)
    if (stale || signal.aborted) return null
    if (kind === 'versions') return { data }
    const response = await api.proposeWorkflow(saved.id, kind, data.draft_revision, signal)
    return { data, response }
  }, loaded => {
    if (!loaded) return setStale(true)
    const { data, response } = loaded
    if (!response) setList(data)
    else if (response.proposal && response.proposal.diff.draft_revision !== data.draft_revision) setError(conflict)
    else setResult(response)
  }, showError), [saved, revision, kind])

  useEffect(() => {
    if (performance || diff || !selected || selected.matches_draft) return
    return versionRequest(signal => api.diffWorkflowVersion(saved.id, selected.id, signal), data => {
      if (data.draft_revision !== list?.draft_revision) setError(refreshMessage)
      else setDiff(data)
    }, showError)
  }, [saved.id, selected, list, performance, diff])

  async function perform(action: () => Promise<void>) {
    if (busy) return
    setBusy(true)
    try {
      await action()
    } catch (e) {
      showError(e)
    } finally {
      setBusy(false)
    }
  }

  function publish() {
    if (!list || error) return
    void perform(async () => {
      const version = await api.publishWorkflowVersion(saved.id, list.draft_revision, note.trim())
      notify(t(`已发布 v${version.version_number}，可在定时计划中选择此版本`,
        `Published v${version.version_number}. Select it in a schedule to pin it.`), 'success')
      setNote('')
      select(version.id)
      reload()
    })
  }

  function restore() {
    if (!list || !selected || !diff || error) return
    const n = selected.version_number
    ask(t('确认恢复', 'Confirm restore'), t(
      `用 v${n} 覆盖当前流程的草稿？跟随草稿的定时任务将使用恢复后的内容。快捷键、子流程草稿和已固定版本的计划保持不变。`,
      `Replace this workflow’s draft with v${n}? Schedules following the draft will use the restored content. Hotkeys, subworkflow drafts and pinned schedules will stay unchanged.`,
    ), () => void perform(async () => {
      const workflow = await api.restoreWorkflowVersion(saved.id, selected.id, diff.draft_revision)
      loadDraft(workflow)
    }))
  }

  function run() {
    if (!selected) return
    void perform(async () => {
      const result = await api.runWorkflowVersion(saved.id, selected.id)
      onRunStarted(result.run_id)
      close()
      const n = result.version_number
      if (result.status === 'stopped' || result.status === 'failed') {
        notify(t(`v${n} 未启动，请查看运行记录`, `v${n} did not start. Check run history.`), 'warn')
      } else {
        notify(result.queued ? t(`v${n} 已排队`, `v${n} queued`) : t(`已启动 v${n}`, `Started v${n}`), 'info')
      }
    })
  }

  function applyProposal() {
    const proposal = result?.proposal
    if (!proposal || running || error) return
    void perform(async () => {
      const next = await api.applyWorkflowProposal(saved.id, proposal.diff.draft_revision, proposal.token)
      loadDraft(next, true)
    })
  }

  return <OpsDialog title={ai ? t('AI 修改预览', 'Review AI changes') : versionsTitle}
    icon={ai ? Sparkles : History} close={close} busy={busy}
    variant={'!w-[min(840px,95vw)] ' + (ai ? 'h-[min(604px,92dvh)]' : 'h-[min(710px,92dvh)]')}>
    <div className="ops-section stack max-h-[42dvh] overflow-auto">
      <div className="bar">
        <div className="min-w-0 flex-1">
          <strong className="block truncate" title={saved.name}>{saved.name}</strong>
          <small>{ai ? t('核对建议后再应用。取消将保留现有草稿。', 'Review before applying. Cancel keeps the saved draft.')
            : t('发布会固定当前流程及其子流程。定时任务需单独选择版本。',
                'Publishing freezes this workflow and its subworkflows. Select the version in each schedule.')}</small>
        </div>
        {!ai && <Refresh busy={busy || loading} onClick={reload}/>}
      </div>
      {error && <p role="alert" className="note bad">{error}</p>}
      {list?.publish_error ? <p role="alert" className="note warn">{list.publish_error}</p>
        : matching ? <span className="badge ok">{t('当前草稿已发布为 ', 'Current draft published as ')}v{matching.version_number}</span>
        : list && <div className="tools">
          <input className="grow" maxLength={240} value={note} onChange={e => setNote(e.target.value)} disabled={busy}
            aria-label={t('版本说明', 'Release note')} placeholder={t('版本说明（选填）', 'Release note (optional)')}/>
          <button className="primary" disabled={busy || !!error} onClick={publish}>
            <UploadCloud/>{t('发布版本', 'Publish version')}
          </button>
        </div>}
    </div>

    {loading && <p className="ops-body" role="status">
      {ai ? t('正在生成建议…', 'Generating suggestions…') : t('加载版本中…', 'Loading versions…')}
    </p>}
    {ai && !result && !stale && <div className="ops-bottom tools justify-end mt-auto">
      <button disabled={busy} onClick={close}>{t('取消', 'Cancel')}</button>
    </div>}
    {result && <ProposalPreview result={result} running={running} busy={busy} locked={!!error}
      apply={applyProposal} close={close}>
      {result.proposal && <Changes diff={result.proposal.diff} before={saved.steps} after={result.proposal.steps}/>}
    </ProposalPreview>}
    {stale && <Empty icon={History} title={t('已保存的草稿已变更', 'The saved draft changed')}>
      <p>{t('请重新加载后核对修改。', 'Reload the draft to review the latest changes.')}</p>
      <button disabled={busy} onClick={() => perform(async () => loadDraft(await api.getWorkflow(saved.id)))}>
        {t('重新加载草稿', 'Reload draft')}
      </button>
    </Empty>}
    {list && !selected && <Empty icon={History} title={t('还没有发布版本', 'No versions published yet')}>
      <p>{t('发布后，可在这里比较草稿、运行旧版本或恢复到草稿。',
        'Publish a version to compare drafts, run earlier versions or restore a draft.')}</p>
    </Empty>}
    {list && selected && <div className="ops-split" data-detail={!!selectedId}>
      <section className="ops-list">
        <strong className="ops-section">{historyTitle} · {list.versions.length}</strong>
        <div className="list-rows scroll pt-2">
          {list.versions.map(v => <button key={v.id} className="ops-row" disabled={busy}
            aria-label={t('查看 v', 'View v') + v.version_number}
            aria-current={v.id === selected.id}
            onClick={() => {
              if (v.id !== selected.id) setDiff(undefined)
              select(v.id)
            }}>
            <span className="row-text">
              <span className="bar"><strong>v{v.version_number}</strong><small>{v.created_at}</small></span>
              <span className="truncate">{v.note || v.workflow_name}</span>
            </span>
          </button>)}
        </div>
      </section>
      <section className="ops-detail">
        <Back label={historyTitle} onClick={() => {
          setPerformance(false)
          if (selected.id !== list.versions[0]?.id) setDiff(undefined)
          select('')
        }}/>
        <div className="ops-section">
          <div className="segments">
            <button aria-pressed={!performance} onClick={() => setPerformance(false)}>
              {t('草稿差异', 'Draft changes')}
            </button>
            <button aria-pressed={performance} onClick={() => setPerformance(true)}>
              {t('运行效果', 'Performance')}
            </button>
          </div>
        </div>
        {performance
          ? <VersionPerformancePanel key={selected.id} workflowId={saved.id} selected={selected} versions={list.versions}/>
          : <VersionDetails key={selected.id} version={selected} diff={diff} error={error}/>}
        <div className="ops-bottom tools justify-end">
          {!performance && diff && !diff.changes.length && !diff.changed_fields.length && <small className="grow">
            {t('主流程未变化。恢复操作不会覆盖子流程草稿。', 'This draft is unchanged. Restore leaves subworkflow drafts intact.')}
          </small>}
          {!performance && <button onClick={restore} disabled={busy || running || !diff || !!error || (!diff.changes.length && !diff.changed_fields.length)}>
            <RotateCcw/>{t('恢复到草稿', 'Restore to draft')}
          </button>}
          <button className="primary" onClick={run} disabled={busy || running || !!error}>
            <Play/>{t('运行此版本', 'Run version')}
          </button>
        </div>
      </section>
    </div>}
    {dialog}
  </OpsDialog>
}
