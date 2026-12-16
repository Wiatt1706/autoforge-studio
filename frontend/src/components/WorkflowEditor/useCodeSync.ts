import { useCallback, useEffect, useRef, useState, type Dispatch, type MutableRefObject, type SetStateAction } from 'react'
import { api } from '../../api/client'
import type { Workflow, WorkflowStep } from '../../types'
import type { EditorViewMode } from './WorkflowCommands'

interface UseCodeSyncParams {
  draftRef: MutableRefObject<Workflow | null>
  viewMode: EditorViewMode
  viewModeRef: MutableRefObject<EditorViewMode>
  setViewMode: Dispatch<SetStateAction<EditorViewMode>>
  setDraft: Dispatch<SetStateAction<Workflow | null>>
  setDirty: Dispatch<SetStateAction<boolean>>
  setEditTick: Dispatch<SetStateAction<number>>
  setShowInspector: Dispatch<SetStateAction<boolean>>
  selectedStepId: string | null
  setCodeFocusTick: Dispatch<SetStateAction<number>>
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}

/**
 * Synchronizes visual WorkflowStep trees and Runfold Python SDK script buffers with race-safe version stamps.
 */
export function useCodeSync({
  draftRef,
  viewMode,
  viewModeRef,
  setViewMode,
  setDraft,
  setDirty,
  setEditTick,
  setShowInspector,
  selectedStepId,
  setCodeFocusTick,
  onNotify,
}: UseCodeSyncParams) {
  const [codeText, setCodeText] = useState('')
  const [codeDirty, setCodeDirty] = useState(false)
  const [codeSyncError, setCodeSyncError] = useState<string | null>(null)
  const [codeSyncing, setCodeSyncing] = useState(false)

  const syncVersion = useRef(0)
  const codeSyncTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const stepsToCodeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const clearTimers = useCallback(() => {
    if (codeSyncTimerRef.current) {
      clearTimeout(codeSyncTimerRef.current)
      codeSyncTimerRef.current = null
    }
    if (stepsToCodeTimerRef.current) {
      clearTimeout(stepsToCodeTimerRef.current)
      stepsToCodeTimerRef.current = null
    }
  }, [])

  useEffect(() => () => clearTimers(), [clearTimers])

  const resetForWorkflowChange = useCallback(() => {
    ++syncVersion.current
    clearTimers()
    setCodeSyncing(false)
    setCodeDirty(false)
    setCodeSyncError(null)
  }, [clearTimers])

  const invalidatePending = useCallback(() => {
    ++syncVersion.current
    clearTimers()
  }, [clearTimers])

  const renderCodeForSteps = useCallback(async (steps: WorkflowStep[]) => {
    const version = ++syncVersion.current
    if (stepsToCodeTimerRef.current) {
      clearTimeout(stepsToCodeTimerRef.current)
      stepsToCodeTimerRef.current = null
    }
    try {
      setCodeSyncing(true)
      const res = await api.renderCode(steps)
      if (version !== syncVersion.current) return ''
      setCodeText(res.code)
      setCodeDirty(false)
      setCodeSyncError(null)
      return res.code
    } catch {
      return ''
    } finally {
      if (version === syncVersion.current) setCodeSyncing(false)
    }
  }, [])

  const scheduleCodeRefresh = useCallback(
    (steps: WorkflowStep[]) => {
      if (stepsToCodeTimerRef.current) clearTimeout(stepsToCodeTimerRef.current)
      if (viewModeRef.current !== 'split' && viewModeRef.current !== 'code') return
      stepsToCodeTimerRef.current = setTimeout(() => {
        void renderCodeForSteps(steps)
      }, 180)
    },
    [renderCodeForSteps, viewModeRef]
  )

  const syncCodeIntoDraft = useCallback(
    async (formatCode = false): Promise<Workflow | null> => {
      const cur = draftRef.current
      if (!cur) return null
      if (viewMode === 'steps') return cur
      if (!codeDirty && !codeSyncError && !formatCode) return cur
      if (codeSyncTimerRef.current) {
        clearTimeout(codeSyncTimerRef.current)
        codeSyncTimerRef.current = null
      }
      const version = ++syncVersion.current
      setCodeSyncing(true)
      try {
        const res = await api.syncCode(codeText, cur.steps)
        if (version !== syncVersion.current || draftRef.current !== cur) return null
        if (!res.ok) {
          setCodeSyncError(res.error || 'Python 语法错误')
          onNotify(res.error || '代码存在语法错误，请修正后再继续', 'error')
          return null
        }
        const nextDraft: Workflow = { ...cur, mode: 'steps', steps: res.steps, script_code: codeText }
        if (formatCode) {
          const rendered = await api.renderCode(res.steps)
          if (version !== syncVersion.current || draftRef.current !== cur) return null
          nextDraft.script_code = rendered.code
          setCodeText(rendered.code)
        }
        setDraft(nextDraft)
        setCodeDirty(false)
        setCodeSyncError(null)
        return nextDraft
      } catch (e: unknown) {
        const msg = e instanceof Error ? e.message : String(e)
        onNotify(`代码同步失败: ${msg}`, 'error')
        return null
      } finally {
        setCodeSyncing(false)
      }
    },
    [codeDirty, codeSyncError, codeText, draftRef, onNotify, setDraft, viewMode]
  )

  const handleSwitchView = useCallback(
    async (target: EditorViewMode) => {
      const cur = draftRef.current
      if (!cur || target === viewMode) return
      clearTimers()

      if (viewMode === 'steps') {
        await renderCodeForSteps(cur.steps)
        if (target === 'split') setShowInspector(false)
        setViewMode(target)
        if (selectedStepId) setTimeout(() => setCodeFocusTick((t) => t + 1), 60)
      } else if (target === 'steps') {
        const synced = await syncCodeIntoDraft(false)
        if (!synced) return
        setViewMode('steps')
      } else {
        if (codeDirty) {
          const synced = await syncCodeIntoDraft(false)
          if (!synced) return
        } else if (!codeText.trim() && cur.steps.length) {
          await renderCodeForSteps(cur.steps)
        }
        if (target === 'split') setShowInspector(false)
        setViewMode(target)
        if (selectedStepId) setTimeout(() => setCodeFocusTick((t) => t + 1), 60)
      }
    },
    [clearTimers, codeDirty, codeText, draftRef, renderCodeForSteps, selectedStepId, setCodeFocusTick, setShowInspector, setViewMode, syncCodeIntoDraft, viewMode]
  )

  const handleCodeChange = useCallback(
    (nextCode: string) => {
      if (stepsToCodeTimerRef.current) {
        clearTimeout(stepsToCodeTimerRef.current)
        stepsToCodeTimerRef.current = null
      }
      const version = ++syncVersion.current
      setCodeText(nextCode)
      setCodeDirty(true)
      setDirty(true)
      setEditTick((t) => t + 1)
      if (codeSyncTimerRef.current) clearTimeout(codeSyncTimerRef.current)
      codeSyncTimerRef.current = setTimeout(async () => {
        const cur = draftRef.current
        if (!cur) return
        setCodeSyncing(true)
        try {
          const res = await api.syncCode(nextCode, cur.steps)
          if (version !== syncVersion.current || draftRef.current?.steps !== cur.steps) return
          if (res.ok) {
            setDraft((prev) => (prev && prev.id === cur.id ? { ...prev, steps: res.steps, script_code: nextCode } : prev))
            setCodeDirty(false)
            setCodeSyncError(null)
          } else {
            setCodeSyncError(res.error || 'Python 语法错误')
          }
        } catch {
          // ignore transient typing errors
        } finally {
          setCodeSyncing(false)
        }
      }, 450)
    },
    [draftRef, setDirty, setDraft, setEditTick]
  )

  return {
    codeText,
    setCodeText,
    codeDirty,
    setCodeDirty,
    codeSyncError,
    setCodeSyncError,
    codeSyncing,
    renderCodeForSteps,
    scheduleCodeRefresh,
    syncCodeIntoDraft,
    handleSwitchView,
    handleCodeChange,
    resetForWorkflowChange,
    invalidatePending,
  }
}
