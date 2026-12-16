import { useEffect, useState } from 'react'
import {
  ArrowRight, CheckCircle2, Code2, Database, FilePlus2, Globe, Layers, Monitor, PackagePlus,
  ScanEye, Search, Sparkles, Workflow as FlowIcon, type LucideIcon,
} from 'lucide-react'
import { api } from '../../api/client'
import { ACTION_MAP } from '../../constants/actions'
import { t } from '../../locale'
import type { BlueprintCase, Workflow, WorkflowStep } from '../../types'
import { Back, Empty, OpsDialog, SearchBox, useConfirmation } from '../Operations'

export interface CreationOptions {
  folders?: string[]
  assign?: (id: string, folder: string) => void
}

interface Props {
  workflows: Workflow[]
  options: CreationOptions
  onRefresh: () => Promise<void>
  onOpen: (id: string) => void
  onClose: () => void
  onNotify: (message: string, level: 'success' | 'error' | 'info') => void
}

const icons: Record<string, LucideIcon> = {
  globe: Globe, database: Database, eye: ScanEye, monitor: Monitor, code: Code2, sparkles: Sparkles,
}

function Steps({ steps }: { steps: WorkflowStep[] }) {
  return <ol className="template-steps">
    {steps.map((step, index) => <li key={step.id || index}>
      <div><span>{index + 1}</span><b>{step.name}</b><small>{ACTION_MAP[step.type]?.label || step.type}</small></div>
      {step.comment && <p>{step.comment}</p>}
      {!!step.children?.length && <>
        <small>{step.type === 'condition_if' ? t('满足条件', 'Then') : step.type === 'random_choice'
          ? t('随机执行一个入口','Choose one') : step.type === 'step_group' ? t('组内步骤','Group') : t('循环体','Loop')}</small>
        <Steps steps={step.children}/>
      </>}
      {!!step.else_children?.length && <><small>{t('否则','Else')}</small><Steps steps={step.else_children}/></>}
    </li>)}
  </ol>
}

function countSteps(steps: WorkflowStep[]): number {
  let n = 0
  for (const s of steps || []) {
    n += 1
    if (s.children?.length) n += countSteps(s.children)
    if (s.else_children?.length) n += countSteps(s.else_children)
  }
  return n
}

function Preview({ bp }: { bp: BlueprintCase }) {
  const [guide, setGuide] = useState(false)
  const pool = bp.companion_pool
  const extraPools = bp.extra_pools || []
  const allPools = [pool, ...extraPools].filter((x): x is NonNullable<typeof pool> => !!x)
  const vars = Object.entries(bp.workflow.variables || {})
  const totalSteps = countSteps(bp.workflow.steps || [])
  return <div className="scroll ops-body stack">
    <div>
      <div className="tools mb-2"><span className="badge info">{bp.category}</span><small>{bp.difficulty}</small></div>
      <h3>{bp.name}</h3>
      <p className="mt-2">{bp.summary}</p>
    </div>
    <div className="tools">{(bp.capabilities || []).map(label => <span className="badge" key={label}>{label}</span>)}</div>
    {allPools.length > 0 && <div className="tools note ok"><Database size={15}/>{t('配套数据池','Includes pool')} · {allPools.map(x => x.name).join('、')}</div>}
    {vars.length > 0 && <div className="text-xs text-slate-600 bg-slate-50 border border-slate-200 rounded-lg px-2.5 py-2 flex flex-wrap gap-x-3 gap-y-1">
      <strong className="text-slate-700">{t('预置变量','Variables')}:</strong>
      {vars.map(([k, v]) => <code key={k} className="text-[11px] bg-white border border-slate-200 rounded px-1.5 py-0.5">{k}={String(v)}</code>)}
    </div>}
    <div className="segments">
      <button aria-pressed={!guide} onClick={() => setGuide(false)}>
        {bp.mode === 'script' ? t('脚本预览','Script') : t('步骤预览','Steps') + ' · ' + totalSteps}
      </button>
      <button aria-pressed={guide} onClick={() => setGuide(true)}>{t('使用指引','Guide')}</button>
    </div>
    {guide ? <>
      <strong>{t('设计亮点','Highlights')}</strong>
      <ul className="list-disc pl-5 space-y-1">{(bp.highlights || []).map(h => <li key={h}>{h}</li>)}</ul>
      <strong>{t('使用建议','Getting started')}</strong>
      <ol className="list-decimal pl-5 space-y-1">{(bp.usage_tips || []).map(tip => <li key={tip}>{tip}</li>)}</ol>
      {allPools.map(pl => <div className="stack" key={pl.name}>
        <strong>{pl.name} · {pl.mode}</strong>
        <p>{pl.description}</p>
        <pre className="code-block">{pl.items.length ? JSON.stringify(pl.items, null, 2) : t('初始为空，运行时写入。','Filled during the run.')}</pre>
      </div>)}
    </> : bp.mode === 'script' ? <pre className="code-block">{bp.workflow.script_code}</pre> : <Steps steps={bp.workflow.steps}/>}
  </div>
}

export function CreateWorkflowDialog({ workflows, options, onRefresh, onOpen, onClose, onNotify }: Props) {
  const [templates, setTemplates] = useState<BlueprintCase[]>()
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const [category, setCategory] = useState('')
  const [query, setQuery] = useState('')
  const [selected, select] = useState('')
  const [detail, showDetail] = useState(false)
  const [folder, setFolder] = useState('')
  const [busy, setBusy] = useState(false)
  const { ask, dialog } = useConfirmation()
  useEffect(() => {
    let live = true
    setError('')
    api.listBlueprints().then(list => { if (live) setTemplates(list) })
      .catch(e => { if (live) setError(e.message) })
    return () => { live = false }
  }, [retry])

  const list = (templates || []).filter(bp => (!category || bp.category === category)
    && [bp.name, bp.summary, bp.category, ...(bp.capabilities || [])].join(' ').toLowerCase().includes(query.trim().toLowerCase()))
  const active = list.find(bp => bp.id === selected) || list[0]
  const installed = (bp: BlueprintCase) => workflows.find(w => w.name === bp.workflow.name)
  const existing = active && installed(active)
  async function create(bp?: BlueprintCase) {
    if (busy) return
    setBusy(true)
    try {
      const result = bp && await api.installBlueprint(bp.id)
      const wf = result?.workflow ?? await api.createWorkflow({
        name: t('新建流程 ', 'New workflow ') + (workflows.length + 1),
        description: t('支持可视化步骤流与 Python 代码双向同体编排', 'Visual workflow with Python sync'),
        category: '自定义', mode: 'steps', steps: [],
      })
      if (folder) options.assign?.(wf.id, folder)
      await onRefresh()
      onOpen(wf.id)
      onNotify(t('已创建 ', 'Created ') + wf.name + (result?.pool_created
        ? t('，已添加数据池 ', ' · Added pool ') + result.pool_name : ''), 'success')
    } catch (e) {
      onNotify(String(e), 'error')
    } finally { setBusy(false) }
  }
  const importAll = t('导入全部','Import all')
  async function installAll() {
    setBusy(true)
    try {
      const result = await api.installAllBlueprints()
      await onRefresh()
      onNotify(t('已导入 ', 'Imported ') + result.count + t('，已跳过 ', ' · Skipped ') + result.skipped.length, 'success')
    } catch (e) {
      onNotify(String(e), 'error')
    } finally { setBusy(false) }
  }

  return <OpsDialog title={t('新建流程', 'New workflow')} icon={FlowIcon} close={onClose} busy={busy} variant="create-workflow">
    <div className="ops-split" data-detail={detail && !!active}>
      <div className="ops-list">
        <div className="stack p-3">
          <button className="blank-workflow" disabled={busy} onClick={() => create()}>
            <FilePlus2/>{t('创建空白流程','Create blank workflow')}<ArrowRight className="ml-auto"/>
          </button>
          {!!options.folders?.length && <select aria-label={t('保存到分组','Save to group')} value={folder}
            onChange={e => setFolder(e.target.value)}>
            <option value="">{t('未分组','Ungrouped')}</option>
            {options.folders.map(f => <option key={f}>{f}</option>)}
          </select>}
          <div className="bar">
            <strong>{t('流程模板', 'Templates')} · {list.length}</strong>
            <select aria-label={t('模板分类','Category')} value={category} onChange={e => setCategory(e.target.value)}>
              <option value="">{t('全部分类','All categories')}</option>
              {[...new Set(templates?.map(bp => bp.category))].map(cat => <option key={cat}>{cat}</option>)}
            </select>
          </div>
          <SearchBox value={query} change={setQuery} label={t('搜索模板或功能', 'Find templates or features')}/>
        </div>
        <div className="scroll list-rows">
          {error ? <div className="note bad">{error} <button onClick={() => setRetry(n => n + 1)}>{t('重试','Retry')}</button></div>
            : !templates ? <p role="status">{t('加载中…','Loading…')}</p>
            : !list.length && <Empty icon={Search} title={t('没有匹配的模板','No matching templates')}>
              <button onClick={() => { setQuery(''); setCategory('') }}>{t('清除筛选','Clear filters')}</button>
            </Empty>}
          {list.map(bp => {
            const Icon = icons[bp.icon] || Layers
            return <button className="ops-row" key={bp.id} aria-current={bp === active} disabled={busy}
              onClick={() => { select(bp.id); showDetail(true) }}>
              <span className="tile" data-icon={bp.icon}><Icon/></span>
              <span className="row-text">
                <strong>{bp.name}</strong>
                <small>{bp.category} · {bp.difficulty} {installed(bp) && <CheckCircle2 className="text-emerald-600"/>}</small>
              </span>
            </button>
          })}
        </div>
        <div className="ops-bottom">
          <button className="ghost" disabled={busy || !templates?.length}
            onClick={() => ask(importAll, t('将所有模板导入未分组，跳过已存在的同名流程。','Import all templates as ungrouped workflows and skip existing names.'), installAll, false)}>
            <PackagePlus/>{importAll}
          </button>
        </div>
      </div>
      <div className="ops-detail">
        <Back label={t('返回模板列表','Back to templates')} onClick={() => showDetail(false)}/>
        {active ? <>
          <Preview key={active.id} bp={active}/>
          <div className="ops-bottom tools justify-end">
            {existing && <button disabled={busy} onClick={() => onOpen(existing.id)}>{t('打开已有流程','Open existing')}</button>}
            <button className="primary" disabled={busy} onClick={() => create(active)}>
              {existing ? t('创建副本', 'Create copy') : t('使用此模板', 'Use template')}<ArrowRight/>
            </button>
          </div>
        </> : <Empty icon={Layers} title={t('选择模板查看详情','Select a template to preview')}/>}
      </div>
    </div>
    {dialog}
  </OpsDialog>
}
