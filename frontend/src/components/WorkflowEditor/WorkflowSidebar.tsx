import React, { useEffect, useMemo, useState } from 'react'
import {
  Blocks, BookOpenCheck, ChevronDown, Copy, Folder, FolderOpen, FolderPlus, Layers,
  PanelLeftClose, PanelLeftOpen, Plus, Search, Trash2, Upload,
} from 'lucide-react'
import { api } from '../../api/client'
import { t as tr } from '../../locale'
import { cn } from '../../lib/utils'
import type { Workflow } from '../../types'
import { Button } from '../ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '../ui/tooltip'
import { countAllSteps, countWorkflowReferences } from './stepTree'

interface Props {
  workflows: Workflow[]
  activeId?: string
  visible: boolean
  width: number
  onResize: React.MouseEventHandler
  onImport: () => void
  onOpenBlueprints?: () => void
  onCreate: (asComponent?: boolean) => Promise<Workflow | null>
  onSelect: (id: string) => void
  onNavigate: (id: string) => void
  onDeleted: () => void
  onRefresh: () => Promise<void>
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}

const FOLDERS_KEY = 'af.workflow.folders'
const FOLDER_MAP_KEY = 'af.workflow.folderMap'

function FolderChip({ label, active, onClick }: { label: string; active?: boolean; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      title={label}
      className={cn(
        'px-2 h-[22px] max-w-[116px] truncate rounded-md border text-[10.5px] transition',
        active
          ? 'bg-[#eff6ff] border-[#bfdbfe] text-[#1d4ed8] font-medium'
          : 'bg-white border-[#e5e7ef] text-[#475569] hover:border-[#cbd5e1] hover:bg-[#f8fafc]'
      )}
    >
      {label}
    </button>
  )
}

function readLocal<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key)
    return raw ? (JSON.parse(raw) as T) : fallback
  } catch {
    return fallback
  }
}

export function WorkflowSidebar({
  workflows, activeId, visible, width, onResize, onImport, onOpenBlueprints,
  onCreate, onSelect, onNavigate, onDeleted, onRefresh, onNotify,
}: Props) {
  const [wfSearch, setWfSearch] = useState('')
  const [leftCollapsed, setLeftCollapsed] = useState(false)
  // Workflow folders are a pure client-side organisation layer (no backend change needed)
  const [folders, setFolders] = useState<string[]>(() => readLocal< string[] >(FOLDERS_KEY, []))
  const [wfFolderMap, setWfFolderMap] = useState<Record<string, string>>(() =>
    readLocal<Record<string, string>>(FOLDER_MAP_KEY, {})
  )
  const [collapsedFolders, setCollapsedFolders] = useState<Set<string>>(() => new Set())
  const [folderPickerWfId, setFolderPickerWfId] = useState<string | null>(null)
  const [renamingFolder, setRenamingFolder] = useState<string | null>(null)
  const [dragOverFolder, setDragOverFolder] = useState<string | null>(null)
  const [createMenuOpen, setCreateMenuOpen] = useState(false)

  const handleDuplicate = async (id: string) => {
    try {
      const dup = await api.duplicateWorkflow(id)
      // Keep the copy in the same folder as the source
      const folder = wfFolderMap[id]
      if (folder) setWfFolderMap((prev) => ({ ...prev, [dup.id]: folder }))
      await onRefresh()
      onSelect(dup.id)
      onNotify(`已复制为「${dup.name}」`, 'success')
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  const handleDelete = async (id: string) => {
    if (!confirm('确定要永久删除此工作流及其关联的定时计划吗？')) return
    try {
      await api.deleteWorkflow(id)
      // Drop any stale grouping entry for the deleted workflow
      setWfFolderMap((prev) => {
        if (!(id in prev)) return prev
        const next = { ...prev }
        delete next[id]
        return next
      })
      await onRefresh()
      onDeleted()
      onNotify('工作流已删除', 'info')
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  const wfRefCounts = useMemo(() => countWorkflowReferences(workflows), [workflows])

  const filteredWorkflows = workflows.filter((w) => {
    if (!wfSearch) return true
    const q = wfSearch.toLowerCase()
    return w.name.toLowerCase().includes(q) || w.category.toLowerCase().includes(q)
  })

  // ---- Folder grouping (client-side only, persisted to localStorage) ----
  useEffect(() => {
    try {
      localStorage.setItem(FOLDERS_KEY, JSON.stringify(folders))
    } catch {
      /* ignore quota errors */
    }
  }, [folders])
  useEffect(() => {
    try {
      localStorage.setItem(FOLDER_MAP_KEY, JSON.stringify(wfFolderMap))
    } catch {
      /* ignore quota errors */
    }
  }, [wfFolderMap])

  useEffect(() => {
    if (!folderPickerWfId && !createMenuOpen) return
    const close = () => {
      setFolderPickerWfId(null)
      setCreateMenuOpen(false)
    }
    window.addEventListener('click', close)
    return () => window.removeEventListener('click', close)
  }, [folderPickerWfId, createMenuOpen])

  const UNGROUPED = '__ungrouped__'
  const groupedWorkflows = useMemo(() => {
    const groups = new Map<string, Workflow[]>()
    folders.forEach((f) => groups.set(f, []))
    filteredWorkflows.forEach((w) => {
      const f = wfFolderMap[w.id]
      const key = f && folders.includes(f) ? f : UNGROUPED
      const arr = groups.get(key)
      if (arr) arr.push(w)
      else groups.set(key, [w])
    })
    return Array.from(groups.entries())
  }, [filteredWorkflows, folders, wfFolderMap])

  const assignWorkflowToFolder = (wfId: string, folder: string) => {
    setWfFolderMap((prev) => {
      const next = { ...prev }
      if (!folder) delete next[wfId]
      else next[wfId] = folder
      return next
    })
    // Expand the target group so the moved workflow stays visible
    if (folder) {
      setCollapsedFolders((prev) => {
        if (!prev.has(folder)) return prev
        const next = new Set(prev)
        next.delete(folder)
        return next
      })
    }
    setFolderPickerWfId(null)
  }

  /** Create a new workflow and place it directly into the chosen folder */
  const createInFolder = async (folder: string) => {
    setCreateMenuOpen(false)
    const created = await onCreate(false)
    if (created && folder) assignWorkflowToFolder(created.id, folder)
  }

  const nextFolderName = () => {
    let i = folders.length + 1
    while (folders.includes(`分组 ${i}`)) i += 1
    return `分组 ${i}`
  }

  const createFolder = (opts?: { name?: string; silent?: boolean }) => {
    const name = opts?.name?.trim() || nextFolderName()
    if (folders.includes(name)) return name
    setFolders((prev) => [...prev, name])
    if (!opts?.silent) setRenamingFolder(name)
    return name
  }

  /** Drop a workflow row onto a group header */
  const handleDropOnFolder = (e: React.DragEvent, folder: string) => {
    e.preventDefault()
    setDragOverFolder(null)
    const wfId = e.dataTransfer.getData('text/plain')
    if (wfId) assignWorkflowToFolder(wfId, folder === UNGROUPED ? '' : folder)
  }

  const renameFolder = (from: string, to: string) => {
    const name = to.trim()
    setRenamingFolder(null)
    if (!name || name === from || folders.includes(name)) return
    setFolders((prev) => prev.map((f) => (f === from ? name : f)))
    setWfFolderMap((prev) => {
      const next: Record<string, string> = {}
      Object.entries(prev).forEach(([id, f]) => {
        next[id] = f === from ? name : f
      })
      return next
    })
    setCollapsedFolders((prev) => {
      if (!prev.has(from)) return prev
      const next = new Set(prev)
      next.delete(from)
      next.add(name)
      return next
    })
  }

  const deleteFolder = (name: string) => {
    setFolders((prev) => prev.filter((f) => f !== name))
    setWfFolderMap((prev) => {
      const next: Record<string, string> = {}
      Object.entries(prev).forEach(([id, f]) => {
        if (f !== name) next[id] = f
      })
      return next
    })
    setCollapsedFolders((prev) => {
      if (!prev.has(name)) return prev
      const next = new Set(prev)
      next.delete(name)
      return next
    })
    if (renamingFolder === name) setRenamingFolder(null)
  }

  if (!visible) return null

  const renderWorkflowRow = (w: Workflow) => {
    const active = activeId === w.id
    const sc = countAllSteps(w.steps)
    const isComp = w.category === '组件流程' || (w.tags || []).includes('组件')
    const refCnt = wfRefCounts[w.id] || 0
    const currentFolder = wfFolderMap[w.id] || ''
    return (
      <div
        key={w.id}
        draggable
        onDragStart={(e) => {
          e.dataTransfer.setData('text/plain', w.id)
          e.dataTransfer.effectAllowed = 'move'
        }}
        onDragEnd={() => setDragOverFolder(null)}
        onClick={() => {
          onNavigate(w.id)
        }}
        className={cn(
          'group relative px-3 py-2 rounded-xl cursor-pointer transition-all',
          active
            ? 'bg-[#eff6ff] text-[#1d4ed8] shadow-[inset_0_0_0_1px_rgba(37,99,235,0.18)]'
            : 'bg-transparent hover:bg-[#f4f5f8] text-[#27272a]'
        )}
      >
        <div className="flex items-center justify-between gap-1.5">
          <div className="flex items-center gap-2 min-w-0">
            {isComp ? (
              <Blocks className={cn('w-3.5 h-3.5 shrink-0', active ? 'text-[#4338ca]' : 'text-[#6366f1]')} />
            ) : (
              <Layers className={cn('w-3.5 h-3.5 shrink-0', active ? 'text-[#2563eb]' : 'text-[#94a3b8]')} />
            )}
            <span className="text-[12.5px] font-medium truncate">{w.name}</span>
          </div>
          <div className="flex items-center gap-0.5 opacity-0 group-hover:opacity-100 transition-opacity">
            <button
              onClick={(e) => {
                e.stopPropagation()
                setFolderPickerWfId((v) => (v === w.id ? null : w.id))
              }}
              className={cn(
                'p-1 rounded hover:bg-white',
                folderPickerWfId === w.id ? 'text-[#2563eb] bg-white' : 'text-[#64748b] hover:text-[#2563eb]'
              )}
              title={tr('移动到分组', 'Move to folder')}
            >
              <Folder className="w-3 h-3" />
            </button>
            <button
              onClick={(e) => {
                e.stopPropagation()
                handleDuplicate(w.id)
              }}
              className="p-1 rounded hover:bg-white text-[#64748b] hover:text-[#18181b]"
              title={tr('复制', 'Duplicate')}
            >
              <Copy className="w-3 h-3" />
            </button>
            <button
              onClick={(e) => {
                e.stopPropagation()
                handleDelete(w.id)
              }}
              className="p-1 rounded hover:bg-[#fef2f2] text-[#64748b] hover:text-[#dc2626]"
              title={tr('删除', 'Delete')}
            >
              <Trash2 className="w-3 h-3" />
            </button>
          </div>
        </div>
        <div className="flex items-center justify-between mt-1 pl-5 text-[10.5px] text-[#94a3b8] gap-1">
          <span className="font-mono tabular-nums">{sc > 0 ? `${sc} ${tr('步','steps')}` : w.script_code?.trim() ? tr('代码流程', 'Script') : tr('0 步', '0 steps')}</span>
          <div className="flex items-center gap-1">
            {refCnt > 0 && (
              <span className="px-1.5 py-0 rounded bg-[#eef2ff] text-[#4338ca] font-mono text-[9.5px]" title={`被 ${refCnt} 个步骤嵌套引用`}>
                引用×{refCnt}
              </span>
            )}
            {w.hotkey && <span className="font-mono text-[#2563eb]">{w.hotkey}</span>}
          </div>
        </div>

        {/* Inline folder picker — expands inside the row so it can never be clipped by the scroll area */}
        {folderPickerWfId === w.id && (
          <div className="mt-2 ml-5 flex flex-wrap items-center gap-1" onClick={(e) => e.stopPropagation()}>
            <FolderChip active={!currentFolder} onClick={() => assignWorkflowToFolder(w.id, '')} label="未分组" />
            {folders.map((f) => (
              <FolderChip
                key={f}
                active={currentFolder === f}
                onClick={() => assignWorkflowToFolder(w.id, f)}
                label={f}
              />
            ))}
            <button
              onClick={() => {
                const name = createFolder({ silent: true })
                assignWorkflowToFolder(w.id, name)
              }}
              className="px-1.5 h-[22px] rounded-md border border-dashed border-[#cbd5e1] text-[10.5px] text-[#64748b] hover:border-[#2563eb] hover:text-[#2563eb] transition"
            >
              ＋ 新分组
            </button>
          </div>
        )}
      </div>
    )
  }

  return (
    <aside
      className="hidden lg:flex relative shrink-0 bg-white border-r border-[#e5e7ef] flex-col"
      style={{ width: leftCollapsed ? 52 : width }}
    >
      {leftCollapsed ? (
        /* Icon rail */
        <div className="flex-1 flex flex-col items-center gap-1 py-2.5 min-h-0">
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                onClick={() => setLeftCollapsed(false)}
                className="p-1.5 rounded-lg text-[#64748b] hover:bg-[#f4f5f8] hover:text-[#18181b] transition"
              >
                <PanelLeftOpen className="w-4 h-4" />
              </button>
            </TooltipTrigger>
            <TooltipContent side="right">{tr('展开流程列表', 'Show workflows')}</TooltipContent>
          </Tooltip>
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                onClick={() => onCreate(false)}
                className="p-1.5 rounded-lg text-[#2563eb] hover:bg-[#eff6ff] transition"
              >
                <Plus className="w-4 h-4" />
              </button>
            </TooltipTrigger>
            <TooltipContent side="right">{tr('新建流程', 'New workflow')}</TooltipContent>
          </Tooltip>
          {onOpenBlueprints && (
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  onClick={onOpenBlueprints}
                  className="p-1.5 rounded-lg text-[#64748b] hover:bg-[#f4f5f8] hover:text-[#2563eb] transition"
                >
                  <BookOpenCheck className="w-4 h-4" />
                </button>
              </TooltipTrigger>
              <TooltipContent side="right">从标准案例导入</TooltipContent>
            </Tooltip>
          )}
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                onClick={onImport}
                className="p-1.5 rounded-lg text-[#64748b] hover:bg-[#f4f5f8] hover:text-[#18181b] transition"
              >
                <Upload className="w-4 h-4" />
              </button>
            </TooltipTrigger>
            <TooltipContent side="right">导入 JSON 流程</TooltipContent>
          </Tooltip>

          <div className="w-6 h-px bg-[#eef0f5] my-1" />

          <div className="flex-1 overflow-y-auto w-full px-1.5 space-y-1">
            {filteredWorkflows.map((w) => {
              const active = activeId === w.id
              const isComp = w.category === '组件流程' || (w.tags || []).includes('组件')
              return (
                <Tooltip key={w.id}>
                  <TooltipTrigger asChild>
                    <button
                      onClick={() => {
                        onNavigate(w.id)
                      }}
                      className={cn(
                        'w-full h-8 rounded-lg flex items-center justify-center transition',
                        active ? 'bg-[#eff6ff] text-[#1d4ed8]' : 'text-[#94a3b8] hover:bg-[#f4f5f8] hover:text-[#18181b]'
                      )}
                    >
                      {isComp ? <Blocks className="w-4 h-4" /> : <Layers className="w-4 h-4" />}
                    </button>
                  </TooltipTrigger>
                  <TooltipContent side="right">{w.name}</TooltipContent>
                </Tooltip>
              )
            })}
          </div>
        </div>
      ) : (
        <>
          <div className="px-3.5 pt-3.5 pb-3 border-b border-[#f0f1f5] space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-semibold tracking-wider text-[#64748b]">{tr('我的流程','Workflows')} ({workflows.length})</span>
              <div className="flex items-center gap-0.5">
                <Tooltip>
                  <TooltipTrigger asChild>
                    <button
                      onClick={() => createFolder()}
                      className="p-1.5 rounded-lg text-[#64748b] hover:bg-[#f4f5f8] hover:text-[#2563eb] transition"
                    >
                      <FolderPlus className="w-3.5 h-3.5" />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent>{tr('新建分组', 'New group')}</TooltipContent>
                </Tooltip>
                {onOpenBlueprints && (
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <button onClick={onOpenBlueprints} className="p-1.5 rounded-lg text-[#64748b] hover:bg-[#f4f5f8] hover:text-[#2563eb] transition">
                        <BookOpenCheck className="w-3.5 h-3.5" />
                      </button>
                    </TooltipTrigger>
                    <TooltipContent>从标准案例导入</TooltipContent>
                  </Tooltip>
                )}
                <Tooltip>
                  <TooltipTrigger asChild>
                    <button onClick={onImport} className="p-1.5 rounded-lg text-[#64748b] hover:bg-[#f4f5f8] hover:text-[#18181b] transition">
                      <Upload className="w-3.5 h-3.5" />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent>导入 JSON 流程</TooltipContent>
                </Tooltip>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <button onClick={() => setLeftCollapsed(true)} className="p-1.5 rounded-lg text-[#64748b] hover:bg-[#f4f5f8] hover:text-[#18181b] transition">
                      <PanelLeftClose className="w-3.5 h-3.5" />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent>收缩为图标</TooltipContent>
                </Tooltip>
              </div>
            </div>
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-[#94a3b8] absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                className="w-full h-8 pl-8 pr-2.5 rounded-xl bg-[#f4f5f8] border border-transparent focus:border-[#2563eb]/40 focus:bg-white text-xs text-[#18181b] placeholder:text-[#94a3b8] focus:outline-none focus:ring-2 focus:ring-[#2563eb]/12 transition"
                placeholder={tr('搜索流程...', 'Find workflow…')}
                value={wfSearch}
                onChange={(e) => setWfSearch(e.target.value)}
              />
            </div>
            <div className="relative">
              <Button
                variant="brand"
                size="sm"
                onClick={(e) => {
                  e.stopPropagation()
                  setCreateMenuOpen((v) => !v)
                }}
                className="w-full rounded-xl"
              >
                <Plus className="w-3.5 h-3.5" /> {tr('新建流程', 'New workflow')}
              </Button>
              {createMenuOpen && (
                <div
                  className="absolute left-0 right-0 z-20 mt-1 rounded-lg border border-[#e5e7ef] bg-white py-1 shadow-lg"
                  onClick={(e) => e.stopPropagation()}
                >
                  <div className="px-2.5 py-1 text-[10px] text-[#94a3b8]">保存到分组</div>
                  <button
                    onClick={() => createInFolder('')}
                    className="w-full px-2.5 py-1 text-left text-[11.5px] text-[#475569] hover:bg-[#f4f5f8]"
                  >
                    未分组
                  </button>
                  {folders.map((f) => (
                    <button
                      key={f}
                      onClick={() => createInFolder(f)}
                      className="w-full px-2.5 py-1 text-left text-[11.5px] text-[#475569] hover:bg-[#f4f5f8] truncate"
                    >
                      {f}
                    </button>
                  ))}
                  <div className="my-1 h-px bg-[#eef0f5]" />
                  <button
                    onClick={() => {
                      setCreateMenuOpen(false)
                      createFolder()
                    }}
                    className="w-full px-2.5 py-1 text-left text-[11.5px] text-[#2563eb] hover:bg-[#f4f5f8]"
                  >
                    + 新建分组…
                  </button>
                </div>
              )}
            </div>
          </div>

          <div className="flex-1 overflow-y-auto px-2.5 py-2 space-y-1.5">
            {groupedWorkflows.map(([folder, items]) => {
              const isUngrouped = folder === UNGROUPED
              if (isUngrouped && items.length === 0) return null
              const collapsed = collapsedFolders.has(folder)
              const isDropTarget = dragOverFolder === folder
              return (
                <div key={folder} className="space-y-1">
                  {(folders.length > 0 || !isUngrouped) && (
                    <div
                      onDragOver={(e) => {
                        e.preventDefault()
                        e.dataTransfer.dropEffect = 'move'
                        if (dragOverFolder !== folder) setDragOverFolder(folder)
                      }}
                      onDragLeave={(e) => {
                        if (!e.currentTarget.contains(e.relatedTarget as Node)) {
                          setDragOverFolder((v) => (v === folder ? null : v))
                        }
                      }}
                      onDrop={(e) => handleDropOnFolder(e, folder)}
                      className={cn(
                        'group/folder flex items-center gap-1 px-1.5 py-1 rounded-lg transition-colors',
                        isDropTarget
                          ? 'bg-[#eff6ff] ring-1 ring-inset ring-[#bfdbfe]'
                          : 'hover:bg-[#f4f5f8]'
                      )}
                    >
                      <button
                        onClick={() =>
                          setCollapsedFolders((prev) => {
                            const next = new Set(prev)
                            if (next.has(folder)) next.delete(folder)
                            else next.add(folder)
                            return next
                          })
                        }
                        className="flex items-center gap-1 min-w-0 flex-1 text-left"
                      >
                        <ChevronDown
                          className={cn('w-3 h-3 text-[#94a3b8] shrink-0 transition-transform', collapsed && '-rotate-90')}
                        />
                        {collapsed ? (
                          <Folder className="w-3.5 h-3.5 text-[#94a3b8] shrink-0" />
                        ) : (
                          <FolderOpen className="w-3.5 h-3.5 text-[#94a3b8] shrink-0" />
                        )}
                        {renamingFolder === folder ? (
                          <input
                            autoFocus
                            defaultValue={folder}
                            onClick={(e) => e.stopPropagation()}
                            onBlur={(e) => renameFolder(folder, e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') renameFolder(folder, (e.target as HTMLInputElement).value)
                              if (e.key === 'Escape') setRenamingFolder(null)
                            }}
                            className="min-w-0 flex-1 h-5 px-1 rounded bg-white border border-[#2563eb]/40 text-[11.5px] text-[#18181b] focus:outline-none"
                          />
                        ) : (
                          <span
                            onDoubleClick={(e) => {
                              e.stopPropagation()
                              if (!isUngrouped) setRenamingFolder(folder)
                            }}
                            className="text-[11.5px] font-medium text-[#475569] truncate"
                            title={isUngrouped ? undefined : '双击重命名'}
                          >
                            {isUngrouped ? '未分组' : folder}
                          </span>
                        )}
                        <span className="text-[10px] text-[#94a3b8] font-mono tabular-nums shrink-0">{items.length}</span>
                      </button>
                      {!isUngrouped && (
                        <button
                          onClick={() => deleteFolder(folder)}
                          className="p-1 rounded opacity-0 group-hover/folder:opacity-100 hover:bg-[#fef2f2] text-[#94a3b8] hover:text-[#dc2626] transition"
                          title="删除分组（流程回到未分组）"
                        >
                          <Trash2 className="w-3 h-3" />
                        </button>
                      )}
                    </div>
                  )}
                  {!collapsed && items.length === 0 && (
                    <div className="ml-2 mr-1 px-2 py-1.5 rounded-lg border border-dashed border-[#e5e7ef] text-[10.5px] text-[#a1a1aa]">
                      拖拽流程到这里
                    </div>
                  )}
                  {!collapsed && items.map(renderWorkflowRow)}
                </div>
              )
            })}
            {groupedWorkflows.length === 0 && (
              <div className="px-2 py-6 text-center text-[11px] text-[#94a3b8]">没有匹配的流程</div>
            )}
          </div>
        </>
      )}

      {/* Width drag handle, same look as the split resizer */}
      {!leftCollapsed && (
        <div
          onMouseDown={onResize}
          title="左右拖拽调整列表宽度"
          className="group/resizer absolute top-0 right-0 bottom-0 w-1.5 cursor-col-resize hover:bg-[#3b82f6]/40 transition-colors flex items-center justify-center z-10"
        >
          <span className="w-[3px] h-9 rounded-full bg-transparent group-hover/resizer:bg-[#2563eb] transition-colors" />
        </div>
      )}
    </aside>
  )
}
