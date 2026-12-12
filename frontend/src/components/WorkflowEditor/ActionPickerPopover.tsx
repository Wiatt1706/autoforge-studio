import React, { useMemo, useState } from 'react'
import { ChevronDown, Plus, Search, X } from 'lucide-react'
import { ACTION_CATEGORIES, ACTION_DEFS, ACTION_MAP, type ActionCategoryId } from '../../constants/actions'
import { Popover, PopoverContent, PopoverTrigger } from '../ui/popover'
import { getStepVisualMeta } from '../ui/BrandIcons'
import { getStepAccent } from './stepRegistry'
import { cn } from '../../lib/utils'

interface Props {
  onSelect: (actionType: string) => void
  trigger: React.ReactNode
  align?: 'start' | 'center' | 'end'
  title?: string
}

const SHORT_CAT_LABELS: Record<ActionCategoryId, string> = {
  mouse_key: '键鼠',
  input: '输入',
  window_uia: '窗口',
  vision_ocr: '视觉OCR',
  web: '网页',
  human_pool: '协助/池',
  control: '逻辑流',
  code_ai: '脚本/AI',
}

const ACTION_ALIASES: Record<string, string> = {
  mouse_click: '单击 双击 右键 坐标',
  key_press: '回车 换行 空格',
  hotkey: '快捷键 复制 粘贴',
  web_goto: '打开网址 访问链接',
  web_input: '填写表单',
  web_extract: '抓取 采集 读取',
  loop: '重复 遍历 清单',
  condition_if: '如果 否则 判断',
  random_choice: '随机分支 随机选择 入口 抽选',
  step_group: '分组 操作组合',
  file_search: '查找 搜索 系统文件 打开应用 目录',
  wait: '暂停 延时 休眠',
}

// Different locators keep their own runtime contracts, but share one entry by intent.
const QUICK_GROUPS = [
  ['点击', 'mouse_click', 'uia_click', 'web_click', 'ocr_click', 'image_click'],
  ['输入', 'text_input', 'uia_set_text', 'web_input'],
  ['读取', 'uia_get_text', 'web_extract', 'ocr_read'],
  ['等待', 'wait', 'window_wait', 'web_wait', 'image_wait'],
  ['逻辑', 'condition_if', 'loop', 'loop_list', 'random_choice', 'step_group', 'call_workflow'],
]
const QUICK_LABELS: Record<string, string> = {
  mouse_click: '坐标', uia_click: '控件', web_click: '网页', ocr_click: '文字', image_click: '图片',
  text_input: '键盘', uia_set_text: '控件', web_input: '网页',
  uia_get_text: '控件', web_extract: '网页', ocr_read: '屏幕文字',
  wait: '时长', window_wait: '窗口', web_wait: '网页', image_wait: '图片',
  condition_if: '条件', loop: '循环', loop_list: '遍历列表', call_workflow: '子流程',
  random_choice: '随机入口', step_group: '步骤组',
}
const QUICK_TYPES = new Set(QUICK_GROUPS.flatMap(([, ...types]) => types))
const ADVANCED_COUNT = ACTION_DEFS.filter(a => a.advanced && !QUICK_TYPES.has(a.type)).length

export const ActionPickerPopover: React.FC<Props> = ({
  onSelect,
  trigger,
  align = 'start',
  title = '插入动作步骤',
}) => {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [activeCat, setActiveCat] = useState<'all' | ActionCategoryId>('all')
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [activeIdx, setActiveIdx] = useState(0)

  const groups = useMemo(() => {
    if (!open) return []
    const q = query.trim().toLowerCase()
    const quick = !q && activeCat === 'all' ? QUICK_GROUPS.map(([label, ...types]) => ({
      cat: { id: label, label },
      items: types.map(type => ACTION_MAP[type]),
    })) : []
    const categories = ACTION_CATEGORIES.filter((c) => q || activeCat === 'all' || c.id === activeCat)
      .map((cat) => {
        const items = ACTION_DEFS.filter(
          (a) =>
            a.category === cat.id &&
            (q || activeCat !== 'all' || !QUICK_TYPES.has(a.type)) &&
            (q || activeCat !== 'all' || showAdvanced || !a.advanced) &&
            (!q ||
              ACTION_ALIASES[a.type]?.includes(q) ||
              a.label.toLowerCase().includes(q) ||
              a.type.toLowerCase().includes(q) ||
              a.desc.toLowerCase().includes(q) ||
              cat.label.toLowerCase().includes(q))
        )
        return { cat, items }
      })
      .filter((g) => g.items.length > 0)
    return [...quick, ...categories]
  }, [open, query, activeCat, showAdvanced])

  const flatItems = useMemo(() => groups.flatMap(g => g.items), [groups])
  const indices = useMemo(() => new Map(flatItems.map((item, index) => [item.type, index])), [flatItems])
  const activeRef = React.useRef<HTMLButtonElement>(null)
  React.useEffect(() => {
    if (open) activeRef.current?.scrollIntoView({ block: 'nearest' })
  }, [activeIdx, open])

  const pick = (type: string) => {
    onSelect(type)
    setOpen(false)
    setQuery('')
    setActiveCat('all')
    setActiveIdx(0)
  }

  return (
    <Popover
      open={open}
      onOpenChange={(v) => {
        setOpen(v)
        if (!v) {
          setQuery('')
          setActiveCat('all')
          setActiveIdx(0)
        }
      }}
    >
      <PopoverTrigger asChild>{trigger}</PopoverTrigger>
      {open && <PopoverContent
        align={align}
        collisionPadding={10}
        className="w-[416px] max-w-[calc(100vw_-_20px)] p-0 overflow-hidden rounded-2xl border-[#e2e5ed] shadow-[0_20px_50px_-14px_rgba(15,23,42,0.2)] flex flex-col max-h-[var(--radix-popover-content-available-height)]"
      >
        {/* Top Search & Title (fixed) */}
        <div className="shrink-0 px-3.5 pt-3 pb-2.5 border-b border-[#eef0f5] bg-[#fafbfd] space-y-2.5">
          <div className="flex items-center justify-between">
            <span className="text-[11.5px] font-semibold text-[#18181b]">{title}</span>
            <span className="text-[10px] font-mono text-[#94a3b8]">↑↓ 选择 · Enter 插入</span>
          </div>
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-[#94a3b8] absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              autoFocus
              value={query}
              onChange={(e) => {
                setQuery(e.target.value)
                setActiveIdx(0)
              }}
              onKeyDown={(e) => {
                if (e.key === 'ArrowDown') {
                  e.preventDefault()
                  setActiveIdx((i) => (flatItems.length ? (i + 1) % flatItems.length : 0))
                } else if (e.key === 'ArrowUp') {
                  e.preventDefault()
                  setActiveIdx((i) => (flatItems.length ? (i - 1 + flatItems.length) % flatItems.length : 0))
                } else if (e.key === 'Enter' && flatItems[activeIdx]) {
                  e.preventDefault()
                  pick(flatItems[activeIdx].type)
                }
              }}
              placeholder="搜索点击、智能输入、找图、OCR、条件、循环、AI..."
              className="w-full h-8 pl-8 pr-7 rounded-xl border border-[#dfe3ec] bg-white text-xs text-[#18181b] placeholder:text-[#94a3b8] focus:outline-none focus:border-[#2563eb] focus:ring-2 focus:ring-[#2563eb]/15 transition"
            />
            {query && (
              <button
                type="button"
                onClick={() => { setQuery(''); setActiveIdx(0) }}
                className="absolute right-2 top-1/2 -translate-y-1/2 text-[#94a3b8] hover:text-[#18181b]"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>

          {/* Category Quick-Filter Pills */}
          {!query && (
            <div className="flex items-center gap-1 flex-wrap">
              <button
                type="button"
                onClick={() => {
                  setActiveCat('all')
                  setActiveIdx(0)
                }}
                className={cn(
                  'px-2 py-0.5 rounded-full text-[10.5px] font-medium transition border',
                  activeCat === 'all'
                    ? 'bg-[#18181b] text-white af-on-color border-[#18181b]'
                    : 'bg-white text-[#52525b] border-[#e4e6ed] hover:bg-[#f4f5f8]'
                )}
              >
                全部
              </button>
              {ACTION_CATEGORIES.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => {
                    setActiveCat(c.id)
                    setActiveIdx(0)
                  }}
                  className={cn(
                    'px-2 py-0.5 rounded-full text-[10.5px] font-medium transition border',
                    activeCat === c.id
                      ? 'bg-[#2563eb] text-white af-on-color border-[#2563eb]'
                      : 'bg-white text-[#52525b] border-[#e4e6ed] hover:bg-[#f4f5f8]'
                  )}
                >
                  {SHORT_CAT_LABELS[c.id]}
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Scrollable Action Catalog (shrinks with the window instead of overflowing it) */}
        <div className="flex-1 min-h-0 max-h-[380px] overflow-y-auto overscroll-contain p-2.5 space-y-3.5">
          {groups.length === 0 ? (
            <div className="py-10 text-center text-xs text-[#94a3b8]">未找到匹配的动作步骤</div>
          ) : (
            groups.map(({ cat, items }) => QUICK_TYPES.has(items[0].type) && !query.trim() && activeCat === 'all' ? (
              <div className="flex items-center gap-1 flex-wrap" key={cat.id}>
                <span className="w-11 pl-2 text-xs font-medium text-slate-500">{cat.label}</span>
                {items.map(a => {
                  const index = indices.get(a.type)!
                  return (
                    <button type="button" key={a.type} title={a.desc} aria-label={a.label}
                      ref={activeIdx === index ? activeRef : undefined}
                      onMouseMove={() => setActiveIdx(index)} onClick={() => pick(a.type)}
                      className={cn('px-2.5 py-1.5 rounded-md text-xs',
                        activeIdx === index ? 'bg-blue-50 text-blue-700' : 'bg-slate-50 text-slate-700')}>
                      {QUICK_LABELS[a.type]}
                    </button>
                  )
                })}
              </div>
            ) : (
              <div key={cat.id}>
                <div className="px-1.5 pb-1 text-[10.5px] font-semibold tracking-wider text-[#64748b] flex items-center justify-between">
                  <span>{cat.label}</span>
                  <span className="font-mono text-[10px] text-[#a1a1aa]">{items.length}</span>
                </div>
                <div className="space-y-0.5">
                  {items.map((a) => {
                    const vis = getStepVisualMeta(a.type)
                    const Icon = vis.icon
                    const acc = getStepAccent(a.type)
                    const flatIndex = indices.get(a.type)!
                    const isHighlighted = flatIndex === activeIdx
                    return (
                      <button
                        key={a.type}
                        ref={isHighlighted ? activeRef : undefined}
                        type="button"
                        onMouseMove={() => setActiveIdx(flatIndex)}
                        onClick={() => pick(a.type)}
                        className={cn(
                          'w-full flex items-center gap-2.5 px-2 py-1.5 rounded-xl text-left transition-colors group',
                          isHighlighted ? 'bg-[#eff6ff]' : 'hover:bg-[#f4f5f8]'
                        )}
                      >
                        <div
                          className={cn(
                            'w-7 h-7 rounded-lg flex items-center justify-center shrink-0 border',
                            acc.iconBg,
                            acc.iconText,
                            acc.iconBorder
                          )}
                        >
                          <Icon className="w-3.5 h-3.5" />
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-1.5">
                            <span className="text-[12.5px] font-medium text-[#18181b] truncate">{a.label}</span>
                            {a.hasChildren && (
                              <span className="px-1.5 py-0 rounded bg-[#f5f3ff] border border-[#ddd6fe] text-[9.5px] font-medium text-[#6d28d9] shrink-0">
                                容器
                              </span>
                            )}
                          </div>
                          <div className="text-[11px] text-[#71717a] truncate">{a.desc}</div>
                        </div>
                        <Plus className="w-3.5 h-3.5 text-[#a1a1aa] opacity-0 group-hover:opacity-100 group-hover:text-[#2563eb] shrink-0 transition" />
                      </button>
                    )
                  })}
                </div>
              </div>
            ))
          )}
        </div>

        {/* Footer Advanced Toggle */}
        {!query && activeCat === 'all' && (
          <div className="shrink-0 px-2.5 py-1.5 border-t border-[#eef0f5] bg-[#fafbfd]">
            <button
              type="button"
              onClick={() => { setShowAdvanced(v => !v); setActiveIdx(0) }}
              className="w-full py-1 rounded-lg text-[11.5px] text-[#64748b] hover:text-[#18181b] hover:bg-white flex items-center justify-center gap-1 transition"
            >
              <span>{showAdvanced ? '收起进阶动作' : `展开进阶动作 (+${ADVANCED_COUNT})`}</span>
              <ChevronDown className={cn('w-3 h-3 transition-transform', showAdvanced && 'rotate-180')} />
            </button>
          </div>
        )}
      </PopoverContent>}
    </Popover>
  )
}
