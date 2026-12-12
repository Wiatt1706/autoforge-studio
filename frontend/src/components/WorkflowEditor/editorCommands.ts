import { createNewStep, getStepPresentation } from '../../constants/actions'
import type { EditorCommand, WorkflowStep } from '../../types'
import {
  applyDraft, collectContainerIds, countAllSteps, deleteStepInTree, duplicateStepInTree,
  findStepBreadcrumb, findStepInTree, findStepLocation, isDescendantOf, moveStepToLocation, updateStepInTree,
} from './stepTree'

export interface EditorChange {
  base: WorkflowStep[]
  steps: WorkflowStep[]
  focus: string | null
  summary: string[]
  folds: Map<string, boolean>
  history?: 'undo' | 'redo'
  inspect?: boolean
  destructive?: boolean
}

function documentOrder(steps: WorkflowStep[]) {
  const lines: WorkflowStep[] = []
  function walk(list: WorkflowStep[]) {
    for (const step of list) {
      lines.push(step)
      if (step.children?.length) walk(step.children)
      if (step.else_children?.length) walk(step.else_children)
    }
  }
  walk(steps)
  return lines
}

export function editorContext(steps: WorkflowStep[], selectedId: string | null) {
  const lines = documentOrder(steps)
  return { types: lines.map(s => s.type), selected: lines.findIndex(s => s.id === selectedId) + 1 }
}

// Resolve quoted step names on the workstation before building any model request.
// Only references in command position are rewritten. Quoted payload text is preserved.
export function resolveStepNames(prompt: string, steps: WorkflowStep[]) {
  if (!prompt.includes('「')) return prompt
  const lines = documentOrder(steps)
  return prompt.replace(
    /(^|[；;\n])([ \t]*(?:请|帮我|把|将|给|在|选中|定位|禁用|启用|折叠|展开|复制|删除|查看|跳到|移除|重命名|取消|设置|添加)*[ \t]*)「([^」]+)」/g,
    (_, separator: string, prefix: string, name: string) => {
      const matches = lines.flatMap((s, i) => s.name === name ? [i + 1] : [])
      if (!matches.length) throw new Error(`找不到「${name}」，请检查名称或指定行号`)
      if (matches.length > 1) throw new Error(`「${name}」有多个同名步骤，请指定行号（${matches.slice(0, 8).join('、')}）`)
      return `${separator}${prefix}第${matches[0]}行`
    }
  )
}

const labels = {
  select: '定位', expand: '展开', collapse: '折叠', enable: '启用', disable: '禁用',
  break: '设置断点', unbreak: '取消断点', duplicate: '复制', delete: '删除',
}

// Resolve every line against the original document. Do not mutate the editor until all commands succeed.
export function prepareEdit(base: WorkflowStep[], commands: EditorCommand[]): EditorChange {
  const result: EditorChange = { base, steps: base, focus: null, summary: [], folds: new Map() }
  const lines = documentOrder(base)
  let addedCount = 0
  if (new Set(lines.map(s => s.id)).size !== lines.length) throw new Error('流程存在重复步骤 ID，无法安全定位')
  const at = (n: number) => {
    const step = lines[n - 1]
    const current = step && findStepInTree(result.steps, step.id)
    if (!current) throw new Error(`第 ${n} 行不存在或已被移除，请拆分操作`)
    return current
  }
  const additions = new Map<string, string>()
  for (const command of commands) {
    const [op, n, value] = command
    if (op === 'undo' || op === 'redo') {
      result.history = op
      result.summary.push(op === 'undo' ? '撤销上一次编辑' : '重做上一次编辑')
      continue
    }
    if (op === 'expandAll' || op === 'collapseAll') {
      const ids = collectContainerIds(base)
      for (const id of ids) result.folds.set(id, op === 'collapseAll')
      result.summary.push(`${op === 'collapseAll' ? '折叠' : '展开'}全部分支（${ids.length} 个）`)
      continue
    }
    if (op === 'listBreaks' || op === 'listWaits' || op === 'listDisabled') {
      const matches = lines.flatMap((step, index) => {
        const hit = op === 'listBreaks' ? step.breakpoint : op === 'listDisabled' ? !step.enabled : step.type === 'wait'
        return hit ? [`第 ${index + 1} 行「${step.name}」`] : []
      })
      result.summary.push(`找到 ${matches.length} 步`, ...matches.slice(0, 30))
      if (matches.length > 30) result.summary.push('仅显示前 30 步')
      continue
    }
    if (op === 'unbreakAll') {
      let count = 0
      const clear = (list: WorkflowStep[]): WorkflowStep[] => {
        const before = count
        const next = list.map(s => {
          const children = s.children?.length ? clear(s.children) : s.children
          const else_children = s.else_children?.length ? clear(s.else_children) : s.else_children
          if (s.breakpoint) count++
          return s.breakpoint || children !== s.children || else_children !== s.else_children
            ? { ...s, breakpoint: false, children, else_children } : s
        })
        return count === before ? list : next
      }
      result.steps = clear(base)
      result.summary.push(`清除全部断点（${count} 个）`)
      continue
    }
    if (n === undefined) throw new Error('缺少行号')
    // Deleting a container already removed its descendants in a range deletion.
    if (op === 'delete' && lines[n - 1] && !findStepInTree(result.steps, lines[n - 1].id)) continue
    const step = at(n)
    const { id, params } = step
    const title = `第 ${n} 行「${step.name}」`
    const update = (patch: Partial<WorkflowStep>, description: string) => {
      result.steps = updateStepInTree(result.steps, id, s => ({ ...s, ...patch }))
      result.summary.push(`${title} · ${description}`)
    }
    result.focus = id
    switch (op) {
      case 'select':
        result.inspect = true
        result.summary.push('定位' + title)
        break
      case 'expand': case 'collapse':
        if (getStepPresentation(step.type) !== 'container') throw new Error(title + '没有可折叠的分支')
        result.folds.set(id, op === 'collapse')
        result.summary.push(labels[op] + title)
        break
      case 'break': case 'unbreak': update({ breakpoint: op === 'break' }, labels[op]); break
      case 'enable': case 'disable': update({ enabled: op === 'enable' }, labels[op]); break
      case 'rename': update({ name: value }, '改名为「' + value + '」'); break
      case 'retry': update({ retry_count: value }, `失败重试 ${value} 次`); break
      case 'wait':
        if (step.type !== 'wait') throw new Error(title + '不是等待步骤，可改用「在第 ' + n + ' 行后插入等待 2 秒」')
        update({ params: { ...params, smart_wait: false, ms: value, min_ms: '', max_ms: '' } }, `固定等待 ${value} 毫秒`)
        break
      case 'times':
        if (step.type !== 'loop' || (params.loop_mode || 'times') !== 'times') throw new Error(title + '不是固定次数循环')
        update({ params: { ...params, times: value } }, `循环 ${value} 次`)
        break
      case 'text': case 'log': {
        const allowed = op === 'text' ? ['text_input', 'uia_set_text', 'web_input'] : ['log_message']
        if (!allowed.includes(step.type)) throw new Error(title + '不支持此内容修改')
        update({ params: { ...params, [op === 'text' ? 'text' : 'message']: value } }, '内容改为「' + value + '」')
        break
      }
      case 'insertWait': case 'insertLog': {
        const added = createNewStep(op === 'insertWait' ? 'wait' : 'log_message')
        if (op === 'insertWait') added.params.ms = value
        else added.params.message = value
        result.steps = applyDraft(result.steps, [added], additions.get(id) ?? id, false)
        additions.set(id, added.id)
        result.focus = added.id
        result.summary.push(title + '后插入' + (op === 'insertWait' ? `等待 ${value} 毫秒` : `日志「${value}」`))
        break
      }
      case 'duplicate': {
        addedCount += countAllSteps([step])
        if (addedCount > 500) throw new Error('一次最多复制 500 个步骤，请拆分操作')
        const copy = duplicateStepInTree(result.steps, id)
        if (!copy) throw new Error('复制失败')
        result.steps = copy.steps
        result.focus = copy.newId
        result.summary.push('复制' + title + `（共 ${countAllSteps([step])} 步）`)
        break
      }
      case 'delete':
        result.destructive = true
        result.steps = deleteStepInTree(result.steps, id)
        result.focus = null
        result.summary.push('删除' + title + `（含嵌套共 ${countAllSteps([step])} 步）`)
        break
      case 'before': case 'after': {
        const target = at(value)
        if (isDescendantOf(result.steps, id, target.id)) throw new Error('无法移到自身或自己的分支内')
        const loc = findStepLocation(result.steps, target.id)!
        result.steps = moveStepToLocation(result.steps, id, loc.parentId, loc.branch, loc.index + Number(op === 'after'))
        result.summary.push(`${title} 移到第 ${value} 行「${target.name}」${op === 'after' ? '之后' : '之前'}`)
        break
      }
      default: throw new Error('不支持该操作')
    }
  }
  if (result.focus) {
    const path = findStepBreadcrumb(result.steps, result.focus)
    for (const { step } of path?.slice(0, -1) ?? []) {
      if (!result.folds.has(step.id)) result.folds.set(step.id, false)
    }
  }
  return result
}
