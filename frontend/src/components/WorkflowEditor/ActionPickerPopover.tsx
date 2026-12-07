import React, { useMemo, useState } from 'react'
import { Plus, Search, ChevronDown } from 'lucide-react'
import { ACTION_CATEGORIES, ACTION_DEFS } from '../../constants/actions'
import { Popover, PopoverContent, PopoverTrigger } from '../ui/popover'
import { getStepVisualMeta } from '../ui/BrandIcons'
import { cn } from '../../lib/utils'

interface Props {
  onSelect: (actionType: string) => void
  trigger: React.ReactNode
  align?: 'start' | 'center' | 'end'
  title?: string
}

export const ActionPickerPopover: React.FC<Props> = ({
  onSelect,
  trigger,
  align = 'start',
  title = '插入动作步骤',
}) => {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [showAdvanced, setShowAdvanced] = useState(false)

  const groups = useMemo(() => {
    const q = query.trim().toLowerCase()
    return ACTION_CATEGORIES.map((cat) => {
      const items = ACTION_DEFS.filter(
        (a) =>
          a.category === cat.id &&
          (q || showAdvanced || !a.advanced) &&
          (!q ||
            a.label.toLowerCase().includes(q) ||
            a.type.toLowerCase().includes(q) ||
            a.desc.toLowerCase().includes(q))
      )
      return { cat, items }
    }).filter((g) => g.items.length > 0)
  }, [query, showAdvanced])

  const advancedCount = useMemo(() => ACTION_DEFS.filter((a) => a.advanced).length, [])

  return (
    <Popover
      open={open}
      onOpenChange={(v) => {
        setOpen(v)
        if (!v) setQuery('')
      }}
    >
      <PopoverTrigger asChild>{trigger}</PopoverTrigger>
      <PopoverContent align={align} className="w-[340px] p-0 overflow-hidden">
        <div className="px-3 py-2.5 border-b border-[#f4f4f5] bg-[#fafafa]">
          <div className="text-[11px] font-semibold text-[#71717a] mb-1.5">{title}</div>
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-[#a1a1aa] absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              autoFocus
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索点击、识字取数、网页提取、条件判断..."
              className="w-full h-8 pl-8 pr-2.5 rounded-lg border border-[#e4e4e7] bg-white text-xs text-[#18181b] placeholder:text-[#a1a1aa] focus:outline-none focus:border-[#1a73e8] focus:ring-2 focus:ring-[#1a73e8]/15"
            />
          </div>
        </div>

        <div className="max-h-[360px] overflow-y-auto p-2 space-y-3">
          {groups.length === 0 ? (
            <div className="py-8 text-center text-xs text-[#a1a1aa]">未找到匹配步骤</div>
          ) : (
            groups.map(({ cat, items }) => (
              <div key={cat.id}>
                <div className="px-2 pb-1 text-[10.5px] font-semibold tracking-wider text-[#71717a]">
                  {cat.label}
                </div>
                <div className="space-y-0.5">
                  {items.map((a) => {
                    const vis = getStepVisualMeta(a.type)
                    const Icon = vis.icon
                    return (
                      <button
                        key={a.type}
                        type="button"
                        onClick={() => {
                          onSelect(a.type)
                          setOpen(false)
                          setQuery('')
                        }}
                        className="w-full flex items-center gap-2.5 px-2 py-1.5 rounded-lg text-left hover:bg-[#f4f4f5] transition-colors group"
                      >
                        <div className={cn('w-7 h-7 rounded-lg flex items-center justify-center shrink-0 border', vis.iconBg, vis.iconColor, vis.accentBorder)}>
                          <Icon className="w-3.5 h-3.5" />
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="text-[12.5px] font-medium text-[#18181b] truncate">{a.label}</div>
                          <div className="text-[11px] text-[#71717a] truncate">{a.desc}</div>
                        </div>
                        <Plus className="w-3.5 h-3.5 text-[#a1a1aa] opacity-0 group-hover:opacity-100 group-hover:text-[#1a73e8] shrink-0 transition" />
                      </button>
                    )
                  })}
                </div>
              </div>
            ))
          )}
        </div>

        {!query && (
          <div className="px-2 py-1.5 border-t border-[#f4f4f5] bg-[#fafafa]">
            <button
              type="button"
              onClick={() => setShowAdvanced((v) => !v)}
              className="w-full py-1 rounded-md text-[11.5px] text-[#71717a] hover:text-[#18181b] hover:bg-[#f4f4f5] flex items-center justify-center gap-1 transition"
            >
              <span>{showAdvanced ? '收起进阶底层动作' : `展开进阶底层动作 (+${advancedCount})`}</span>
              <ChevronDown className={cn('w-3 h-3 transition-transform', showAdvanced && 'rotate-180')} />
            </button>
          </div>
        )}
      </PopoverContent>
    </Popover>
  )
}
