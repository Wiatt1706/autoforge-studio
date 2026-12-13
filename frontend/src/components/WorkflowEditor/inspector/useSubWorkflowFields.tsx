import { useEffect, useState } from 'react'
import { Plus, ArrowUpRight } from 'lucide-react'
import { api } from '../../../api/client'
import type { ParamPreset } from '../../../types'
import { Button } from '../../ui/button'
import { SimpleSelect } from '../../ui/select'
import { cn } from '../../../lib/utils'
import type { InspectorProps } from '../StepInspector'
import type { StepFields } from './useStepFields'

/** 子流程输入契约的类型标签 —— 与后端 workflow_contract.INPUT_TYPES 对应 */
const SUB_INPUT_TYPE_LABELS: Record<string, string> = {
  string: '文本',
  number: '数字',
  boolean: '布尔',
  json: 'JSON',
  any: '任意',
}

function parseSubArgs(raw: any): Record<string, any> {
  if (!raw) return {}
  if (typeof raw === 'object') return { ...(raw as Record<string, any>) }
  try {
    const obj = JSON.parse(String(raw))
    return obj && typeof obj === 'object' && !Array.isArray(obj) ? obj : {}
  } catch {
    return {}
  }
}

function omitKeys(obj: Record<string, any>, keys: string[]): Record<string, any> {
  const next = { ...obj }
  for (const k of keys) delete next[k]
  return next
}

export function useSubWorkflowFields(
  fields: StepFields | null, { allWorkflows, onOpenSubWorkflow, onCreateSubWorkflow }: InspectorProps,
) {
  // call_workflow: 传参预设 / 原始 JSON 开关
  const [subPresets, setSubPresets] = useState<ParamPreset[]>([])
  const [subPresetName, setSubPresetName] = useState('')
  const [subArgsRaw, setSubArgsRaw] = useState(false)

  const step = fields?.step
  const subWorkflowId = step?.type === 'call_workflow' ? String((step.params as any)?.workflow_id || '') : ''
  useEffect(() => {
    if (!subWorkflowId) {
      setSubPresets([])
      return
    }
    let cancelled = false
    api
      .listParamPresets(subWorkflowId)
      .then((list) => {
        if (!cancelled) setSubPresets(list)
      })
      .catch(() => {
        if (!cancelled) setSubPresets([])
      })
    return () => {
      cancelled = true
    }
  }, [subWorkflowId])

  if (!fields || step?.type !== 'call_workflow') return null
  const { p, updateParam, workflow, onNotify } = fields
  const subWorkflow = allWorkflows.find(w => w.id === p.workflow_id)
  const subInputs = subWorkflow?.inputs || []
  const subOutputs = subWorkflow?.outputs || []
  const subArgs = parseSubArgs(p.variables)
  const declaredInputKeys = new Set(subInputs.map((i) => i.key))
  const extraArgKeys = Object.keys(subArgs).filter((k) => !declaredInputKeys.has(k))

  const setSubArg = (key: string, value: any) => {
    const next = { ...subArgs }
    if (value === '' || value === null || value === undefined) delete next[key]
    else next[key] = value
    updateParam('variables', JSON.stringify(next, null, 2))
  }

  const applySubPreset = (presetId: string) => {
    const preset = subPresets.find((x) => x.id === presetId)
    if (!preset) return
    updateParam('variables', JSON.stringify({ ...subArgs, ...(preset.values || {}) }, null, 2))
    onNotify(`已应用预设「${preset.name}」，可继续局部修改`, 'info')
  }

  const saveSubPreset = async () => {
    const name = subPresetName.trim()
    if (!name) {
      onNotify('请先填写预设名称', 'warn')
      return
    }
    try {
      await api.createParamPreset({ name, target_workflow_id: subWorkflowId, values: subArgs })
      setSubPresetName('')
      setSubPresets(await api.listParamPresets(subWorkflowId))
      onNotify(`已保存预设「${name}」`, 'success')
    } catch (e: any) {
      onNotify(`保存预设失败: ${e.message}`, 'error')
    }
  }

  const removeSubPreset = async (presetId: string) => {
    try {
      await api.deleteParamPreset(presetId)
      setSubPresets(await api.listParamPresets(subWorkflowId))
    } catch (e: any) {
      onNotify(`删除预设失败: ${e.message}`, 'error')
    }
  }

  return (
    <div className="space-y-3">
      <div>
        <label className="af-label">子流程</label>
        <SimpleSelect
          className="text-xs"
          value={p.workflow_id || ''}
          onValueChange={(v) => updateParam('workflow_id', v)}
          options={[
            { value: '', label: '-- 选择 --' },
            ...allWorkflows.filter((w) => w.id !== workflow.id).map((w) => ({ value: w.id, label: w.name })),
          ]}
        />
        <div className="flex gap-2 mt-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="flex-1 text-xs"
            disabled={!subWorkflowId || !onOpenSubWorkflow}
            onClick={() => onOpenSubWorkflow?.(subWorkflowId)}
          >
            <ArrowUpRight className="w-3.5 h-3.5" /> 进入子流程编排
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="flex-1 text-xs"
            disabled={!onCreateSubWorkflow}
            onClick={() => onCreateSubWorkflow?.(step.id)}
          >
            <Plus className="w-3.5 h-3.5" /> 新建组件并绑定
          </Button>
        </div>
      </div>

      {subWorkflow && subInputs.length > 0 && (
        <div className="space-y-2">
          <div className="text-[11px] text-[#64748b] leading-relaxed">
            该子流程已声明输入契约：<b>只接收下列参数</b>，与父流程变量彻底隔离。子流程内用{' '}
            <code className="font-mono">{'{{in.参数名}}'}</code> 读取。
          </div>
          {subInputs.map((inp) => {
            const val = subArgs[inp.key]
            const isTpl = typeof val === 'string' && val.includes('{{')
            const missing = inp.required && (val === undefined || val === null || String(val).trim() === '')
            const shown = val === undefined || val === null ? '' : typeof val === 'object' ? JSON.stringify(val) : String(val)
            const defaultText =
              inp.default !== undefined && inp.default !== null
                ? `默认 ${typeof inp.default === 'object' ? JSON.stringify(inp.default) : String(inp.default)}`
                : inp.required
                  ? '必填'
                  : '留空则不传'
            return (
              <div key={inp.key} className="space-y-1">
                <label className="af-label flex items-center gap-1">
                  <span className="font-mono">{inp.key}</span>
                  {inp.required && <span className="text-rose-500">*</span>}
                  <span className="text-[10px] text-[#94a3b8]">{SUB_INPUT_TYPE_LABELS[inp.type] || '任意'}</span>
                </label>
                {inp.type === 'boolean' && !isTpl ? (
                  <SimpleSelect
                    className="text-xs"
                    value={val === undefined || val === null ? '' : String(Boolean(val))}
                    onValueChange={(v) => setSubArg(inp.key, v === '' ? '' : v === 'true')}
                    options={[
                      { value: '', label: `未设置（${defaultText}）` },
                      { value: 'true', label: '是 (true)' },
                      { value: 'false', label: '否 (false)' },
                    ]}
                  />
                ) : (
                  <input
                    className={cn('af-input font-mono text-xs', missing && 'border-rose-400')}
                    value={shown}
                    placeholder={defaultText}
                    onChange={(e) => setSubArg(inp.key, e.target.value)}
                  />
                )}
                {inp.desc && <div className="text-[10.5px] text-[#94a3b8]">{inp.desc}</div>}
              </div>
            )
          })}
          {extraArgKeys.length > 0 && (
            <div className="text-[11px] text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-2 py-1.5">
              子流程未声明这些参数，运行时会被忽略：{extraArgKeys.join('、')}
              <button
                type="button"
                className="ml-2 underline"
                onClick={() => updateParam('variables', JSON.stringify(omitKeys(subArgs, extraArgKeys), null, 2))}
              >
                移除
              </button>
            </div>
          )}
        </div>
      )}

      {subWorkflow && subInputs.length === 0 && (
        <div className="text-[11px] text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-2 py-1.5 leading-relaxed">
          未指定输入，将继承父流程的全部变量。
        </div>
      )}

      {(subInputs.length === 0 || subArgsRaw) && (
        <div>
          <label className="af-label">传参 JSON</label>
          <textarea
            rows={3}
            className="af-input font-mono text-xs"
            value={typeof p.variables === 'string' ? p.variables : JSON.stringify(p.variables || {}, null, 2)}
            onChange={(e) => updateParam('variables', e.target.value)}
          />
        </div>
      )}
      {subInputs.length > 0 && (
        <button type="button" className="text-[11px] text-[#64748b] underline" onClick={() => setSubArgsRaw(!subArgsRaw)}>
          {subArgsRaw ? '收起原始 JSON' : '编辑原始 JSON（高级）'}
        </button>
      )}

      <div>
        <label className="af-label">返回值存入变量（可选）</label>
        <input
          className="af-input font-mono text-xs"
          value={p.save_to ?? ''}
          placeholder="留空则按契约平铺回当前流程"
          onChange={(e) => updateParam('save_to', e.target.value)}
        />
        {subOutputs.length > 0 && (
          <div className="text-[10.5px] text-[#94a3b8] mt-1">
            返回变量 · {subOutputs.map((o) => o.key).join('、')}
          </div>
        )}
      </div>

      {subWorkflowId && (
        <div className="space-y-2 pt-2 border-t border-[#f0f1f5]">
          <label className="af-label">传参预设（多个主流程复用同一份参数）</label>
          {subPresets.length > 0 && (
            <SimpleSelect
              className="text-xs"
              value=""
              onValueChange={(v) => applySubPreset(v)}
              options={[{ value: '', label: '-- 选择预设以应用 --' }, ...subPresets.map((x) => ({ value: x.id, label: x.name }))]}
            />
          )}
          <div className="flex items-center gap-2">
            <input
              className="af-input text-xs flex-1"
              placeholder="把当前传参存为预设，填写名称"
              value={subPresetName}
              onChange={(e) => setSubPresetName(e.target.value)}
            />
            <Button variant="outline" size="sm" onClick={saveSubPreset}>
              保存预设
            </Button>
          </div>
          {subPresets.length > 0 && (
            <div className="flex flex-wrap gap-1">
              {subPresets.map((x) => (
                <span key={x.id} className="inline-flex items-center gap-1 text-[10.5px] px-1.5 py-0.5 rounded bg-[#f1f5f9] text-[#475569]">
                  {x.name}
                  <button type="button" className="text-rose-500" onClick={() => removeSubPreset(x.id)}>
                    ×
                  </button>
                </span>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
