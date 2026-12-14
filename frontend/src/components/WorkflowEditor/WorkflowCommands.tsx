import { useRef, useState, type ReactNode, type RefObject } from 'react'
import { Bug, ChevronDown, Code2, Columns2, Ellipsis, Layers, Play, ShieldCheck, type LucideIcon } from 'lucide-react'
import { t as tr } from '../../locale'
import { Button } from '../ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '../ui/popover'

export type EditorViewMode = 'steps' | 'split' | 'code'
type Action = {
  label: string
  icon: LucideIcon
  action: () => void
  disabled?: boolean
  hint?: string
  className?: string
}

function Command({ item, close }: { item: Action; close: () => void }) {
  const { label, icon: Icon, disabled, action, hint, className } = item
  return <button type="button" disabled={disabled} onClick={() => { close(); action() }}
    className={'w-full text-left rounded-lg flex items-center gap-2.5 px-2.5 py-2 text-xs hover:bg-slate-100 disabled:opacity-50 ' + (className || '')}>
    <Icon size={15} className="text-slate-500"/>
    {label}
    {hint && <span className="ml-auto text-[11px] text-slate-500">{hint}</span>}
  </button>
}

export function WorkflowMenu({ buttonRef, viewMode, changeView, groups, open, setOpen, children }: {
  buttonRef: RefObject<HTMLButtonElement>
  viewMode: EditorViewMode
  changeView: (mode: EditorViewMode) => void
  groups: (Action | false)[][]
  open: boolean
  setOpen: (open: boolean) => void
  children?: ReactNode
}) {
  // A command may transfer focus to a dialog or the assistant.
  const commandChosen = useRef(false)
  const label = tr('更多流程操作', 'More workflow actions')
  const views = [
    { id: 'steps', label: tr('步骤流', 'Steps'), icon: Layers },
    { id: 'split', label: tr('分屏', 'Split'), icon: Columns2 },
    { id: 'code', label: tr('代码', 'Code'), icon: Code2 },
  ] as const
  return <Popover open={open} onOpenChange={value => {
    commandChosen.current = false
    setOpen(value)
  }}>
    <PopoverTrigger asChild>
      <Button ref={buttonRef} size="sm" variant="ghost" className="max-sm:px-2" title={label} aria-label={label}>
        <Ellipsis size={17}/><span className="hidden sm:inline">{tr('更多', 'More')}</span>
      </Button>
    </PopoverTrigger>
    <PopoverContent align="end" onCloseAutoFocus={e => {
      if (commandChosen.current) e.preventDefault()
    }} className="w-64 p-1.5 max-h-[var(--radix-popover-content-available-height)] overflow-y-auto">
      {children || <>
        <div className="flex gap-0.5 p-0.5 m-1 bg-slate-100 rounded-lg" role="group" aria-label={tr('视图', 'View')}>
          {views.map(({id, icon: Icon, label}) => <button key={id} type="button" aria-pressed={viewMode === id}
            onClick={() => { setOpen(false); changeView(id) }}
            className="flex-1 text-slate-600 h-7 text-xs flex items-center justify-center gap-1 rounded-md hover:text-blue-700 aria-pressed:bg-white aria-pressed:text-blue-700 aria-pressed:shadow-sm">
            <Icon size={13}/>{label}
          </button>)}
        </div>
        {groups.map((group, index) => <div key={index} className="border-t border-slate-100 pt-1 mt-1">
          {group.map(item => item && <Command key={item.label} item={item} close={() => { commandChosen.current = true; setOpen(false) }}/>)}
        </div>)}
      </>}
    </PopoverContent>
  </Popover>
}

export function RunButton({ run, debug, diagnose, diagnosing, issues }: {
  run: () => void
  debug: () => void
  diagnose: () => void
  diagnosing: boolean
  issues: number
}) {
  const [open, setOpen] = useState(false)
  return <div className="inline-flex">
    <Button size="sm" variant="brand" className="rounded-r-none max-sm:px-2" onClick={run}>
      <Play size={13} className="fill-current"/>{tr('运行', 'Run')}
    </Button>
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button size="sm" variant="brand" aria-label={tr('运行选项', 'Run options')} className="px-1.5 rounded-l-none border-l border-white/25">
          <ChevronDown size={13}/>
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-48 p-1">
        <Command close={() => setOpen(false)} item={{ label: tr('调试运行', 'Debug run'), icon: Bug, action: debug }}/>
        <Command close={() => setOpen(false)} item={{
          label: tr('流程体检', 'Check workflow'), icon: ShieldCheck, action: diagnose, disabled: diagnosing,
          hint: issues ? tr(`${issues} 项`, `${issues} issues`) : undefined,
        }}/>
      </PopoverContent>
    </Popover>
  </div>
}
