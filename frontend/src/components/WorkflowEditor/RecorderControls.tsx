import { useState } from 'react'
import { ChevronDown, CircleDot, Ellipsis, Pause, Play, Plus, RotateCcw, SlidersHorizontal, Square } from 'lucide-react'
import { api } from '../../api/client'
import { t as tr } from '../../locale'
import type { WorkflowStep } from '../../types'
import { useConfirmation } from '../Operations'
import { Button } from '../ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '../ui/popover'
import { Switch } from '../ui/switch'

export const defaultRecorderOptions = {
  record_delays: true,
  min_delay_ms: 400,
  delay_mode: 'inline' as 'wait_step' | 'inline',
  auto_window_activate: true,
  use_relative_coords: false,
  capture_thumbnails: true,
}

export interface RecorderStatus {
  paused?: boolean
  save_failed?: boolean
  step_count?: number
  branch_count?: number
  last_step?: string
  recent_steps?: Pick<WorkflowStep, 'id' | 'type' | 'name'>[]
  active_scope?: { branch: 'main' | 'loop' | 'then' | 'else' }
  insert_after_step_id?: string | null
  target_workflow_id?: string | null
}

export function RecordButton({ first, selected, recOpts, setRecOpts, start, replay, busy }: {
  first: boolean
  selected: WorkflowStep | null
  recOpts: typeof defaultRecorderOptions
  setRecOpts: (opts: typeof defaultRecorderOptions) => void
  start: (after: string | null) => void
  replay: () => void
  busy: boolean
}) {
  const [open, setOpen] = useState(false)
  const variant = first ? 'brand' : 'recordSoft'
  const size = first ? 'default' : 'sm'
  return <div className="inline-flex">
    <Button variant={variant} size={size} className="rounded-r-none border-r-0 max-sm:px-2" disabled={busy}
      title={first ? undefined : tr('追加到流程末尾', 'Append to workflow')} onClick={() => start(null)}>
      <CircleDot size={15}/>{first ? tr('开始录制', 'Start recording') : tr('录制', 'Record')}
    </Button>
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant={variant} size={size} disabled={busy} aria-label={tr('录制方式', 'Recording options')}
          className={'rounded-l-none px-1.5 border-l ' + (first ? 'border-white/25' : 'border-rose-200')}>
          <ChevronDown size={13}/>
        </Button>
      </PopoverTrigger>
      <PopoverContent align={first ? 'start' : 'end'} className="w-72 max-h-[var(--radix-popover-content-available-height)] overflow-y-auto text-xs">
        {!first && <div className="pb-1.5 mb-1.5 border-b border-slate-100">
          {selected && <button className="w-full flex items-center gap-2 text-left rounded-lg p-2 hover:bg-blue-50"
            onClick={() => { setOpen(false); start(selected.id) }}>
            <Plus size={15} className="text-blue-600 shrink-0"/>
            <span className="truncate">{tr('插在当前步之后', 'Insert after selection')}
              <small className="block text-[11px] text-slate-500 truncate">{selected.name}</small>
            </span>
          </button>}
          <button className="w-full flex items-center gap-2 text-left rounded-lg p-2 hover:bg-blue-50"
            onClick={() => { setOpen(false); replay() }}>
            <Play size={15} className="text-blue-600 shrink-0"/>
            <span className="truncate">{tr('跑完接录', 'Run & record')}
              <small className="block text-[11px] text-slate-500 truncate">
                {selected ? tr(`先运行到「${selected.name}」`, `Run through ${selected.name}`) : tr('先运行整个流程', 'Run the entire workflow first')}
              </small>
            </span>
          </button>
        </div>}
        <details open={first} className="group px-2 py-1">
          <summary className="flex items-center gap-2 cursor-pointer py-1 font-medium">
            <SlidersHorizontal size={15}/>{tr('录制偏好', 'Recorder preferences')}
            <ChevronDown className="ml-auto group-open:rotate-180" size={13}/>
          </summary>
          <div className="space-y-3 pt-3 pb-1">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[#3f3f46]">{tr('保留停顿', 'Keep pauses')}</span>
              <Switch aria-label={tr('保留停顿', 'Keep pauses')}
                checked={recOpts.record_delays}
                onCheckedChange={(v) => setRecOpts({ ...recOpts, record_delays: v })}
              />
            </div>
            {recOpts.record_delays && (
              <label className="flex items-center justify-between gap-2 text-zinc-600">
                {tr('停顿方式', 'Pause mode')}
                <select className="rounded-md border border-zinc-200 bg-white px-2 py-1"
                  value={recOpts.delay_mode}
                  onChange={e => setRecOpts({ ...recOpts, delay_mode: e.target.value === 'inline' ? 'inline' : 'wait_step' })}>
                  <option value="wait_step">{tr('独立等待步骤', 'Separate wait')}</option>
                  <option value="inline">{tr('合入下一步', 'Before next step')}</option>
                </select>
              </label>
            )}
            <div className="flex items-center justify-between gap-2">
              <span className="text-[#3f3f46]">{tr('记录窗口切换', 'Track windows')}</span>
              <Switch aria-label={tr('记录窗口切换', 'Track windows')}
                checked={recOpts.auto_window_activate}
                onCheckedChange={(v) => setRecOpts({ ...recOpts, auto_window_activate: v })}
              />
            </div>
            <details className="af-fold">
              <summary>{tr('截图与定位', 'Screenshots and positioning')}</summary>
              <div className="flex items-center justify-between gap-2 mt-3 mb-3">
                <span className="text-[#3f3f46]">{tr('保存点击截图', 'Capture clicks')}</span>
                <Switch aria-label={tr('保存点击截图', 'Capture clicks')}
                  checked={recOpts.capture_thumbnails}
                  onCheckedChange={(v) => setRecOpts({ ...recOpts, capture_thumbnails: v })}
                />
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-[#3f3f46]">{tr('相对窗口定位', 'Relative to window')}</span>
                <Switch aria-label={tr('相对窗口定位', 'Relative to window')}
                  checked={recOpts.use_relative_coords}
                  onCheckedChange={(v) => setRecOpts({ ...recOpts, use_relative_coords: v })}
                />
              </div>
            </details>
          </div>
        </details>
      </PopoverContent>
    </Popover>
  </div>
}

export function RecordingSession({ status, name, after, busy, finish, onError }: {
  status: RecorderStatus
  name: string
  after?: string
  busy: boolean
  finish: (discard: boolean) => void
  onError: (message: string) => void
}) {
  const { ask, dialog } = useConfirmation()
  const [open, setOpen] = useState(false)
  const { step_count: count = 0, recent_steps: recent = [], paused, save_failed: failed } = status
  const branch = status.active_scope?.branch
  const pending = status.last_step && (recent.length === 0 || status.last_step !== recent[recent.length - 1].name)
  const title = failed ? tr('保存失败', 'Save failed') : paused ? tr('已暂停', 'Paused') : tr('录制中', 'Recording')
  const hint = failed ? tr('步骤仍保留在录制器中，请重试保存。', 'Your steps are still in the recorder. Retry saving.')
    : paused ? tr('继续后，新的操作才会被记录。', 'Resume to capture new actions.')
    : tr('切到目标窗口操作，按 Esc 完成录制。', 'Switch to the target app. Press Esc to finish.')
  return <section aria-label={tr('录制工具栏', 'Recording toolbar')} className="flex-1 min-w-0 flex flex-col bg-white">
    <div className="flex items-center flex-wrap gap-2 px-3.5 py-2 border-b border-slate-200">
      <div className="flex items-center gap-2.5 mr-auto pl-1 text-[13px] font-semibold" role="status">
        <span className={'size-2 rounded-full ring-4 ' + (paused ? 'bg-amber-500 ring-amber-100' : 'bg-red-500 ring-red-100 animate-pulse')}/>
        {title} · {count} {tr('步', 'steps')}
      </div>
      <div className="flex items-center gap-1.5 flex-wrap">
        {!failed && count > 0 && <Button variant="ghost" size="sm" disabled={busy}
          onClick={() => api.recorderUndo().catch(e => onError(e.message))}>
          <RotateCcw size={14}/>{tr('撤销', 'Undo')}
        </Button>}
        {!failed && <Button size="sm" disabled={busy} onClick={() =>
          (paused ? api.recorderResume() : api.recorderPause()).catch(e => onError(e.message))}>
          {paused ? <Play size={14}/> : <Pause size={14}/>}
          {paused ? tr('继续', 'Resume') : tr('暂停', 'Pause')}
        </Button>}
        <Button variant="brand" size="sm" disabled={busy} onClick={() => finish(false)}>
          <Square size={11} className="fill-current"/>{failed ? tr('重试保存', 'Retry save') : tr('完成并保存', 'Finish & save')}
        </Button>
        <Popover open={open} onOpenChange={setOpen}>
          <PopoverTrigger asChild><Button variant="ghost" size="icon" aria-label={tr('更多录制操作', 'More recording actions')} disabled={busy}><Ellipsis size={16}/></Button></PopoverTrigger>
          <PopoverContent align="end" className="w-auto p-1">
            <Button variant="destructive" size="sm" onClick={() => {
              setOpen(false)
              ask(tr('放弃录制', 'Discard recording'), tr('本次录制的操作将丢失，已有步骤会保留。', 'New actions will be lost. Existing steps will be kept.'), () => finish(true))
            }}>{tr('放弃录制', 'Discard recording')}</Button>
          </PopoverContent>
        </Popover>
      </div>
    </div>
    <div className="overflow-auto flex-1 af-flow-canvas-bg">
      <div className="mx-auto max-w-xl px-5 py-10">
        <h2 className="text-base font-semibold text-slate-900 break-words">{name}</h2>
        <p className="mt-1 text-sm text-slate-600">{hint}</p>
        <div className="flex items-center flex-wrap gap-2 text-xs mt-6 mb-2 text-slate-500">
          <span className="mr-auto truncate">{tr('最近步骤', 'Recent steps')}{after && tr(` · 插在「${after}」之后`, ` · After ${after}`)}</span>
          {!failed && branch && branch !== 'main' && <Button size="xs" variant="tonalBlue"
            onClick={() => api.recorderScope('pop').catch(e => onError(e.message))}>
            {branch === 'loop' ? tr('循环', 'Loop') : branch === 'else' ? tr('否则', 'Else') : tr('条件满足', 'Then')} · {tr('返回上层', 'Exit branch')}
          </Button>}
        </div>
        <ol className="text-[13px] divide-y divide-slate-100 bg-white rounded-xl border border-slate-200 shadow-sm">
          {recent.map((step, index) => <li key={step.id} className="flex items-center gap-3 px-4 py-3 last:text-blue-700">
            <span className="text-slate-400 font-mono text-xs">{(status.branch_count ?? count) - recent.length + index + 1}</span>
            <span className="truncate" title={step.name}>{step.name}</span>
          </li>)}
          {(pending || recent.length === 0) && <li className="py-4 px-4 text-slate-500 truncate">
            {status.last_step || tr('点击或输入后，步骤会显示在这里。', 'Click or type to see steps here.')}
          </li>}
        </ol>
      </div>
    </div>
    {dialog}
  </section>
}
