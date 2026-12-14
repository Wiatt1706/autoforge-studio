import { useRef, useState } from 'react'
import { t } from '../../locale'

export type Toast = (message: string, ok?: boolean) => void
export type DeviceActions = ReturnType<typeof useDeviceActions>

// Scope in-flight writes by device even when two PCs use the same workflow ID.
// Never replay a write on reconnect, including when its response was lost.
export function useDeviceActions(id: string | undefined, enabled: boolean, reload: (id: string) => Promise<void>, toast: Toast) {
  const outstanding = useRef(new Map<string, Set<string>>())
  const [, rerender] = useState(0)
  const sending = outstanding.current.get(id ?? '') ?? new Set<string>()
  const refresh = () => id !== undefined ? reload(id) : undefined
  async function submit(key: string, action: (signal: AbortSignal) => Promise<void>) {
    if (!enabled || id === undefined) return
    const active = outstanding.current.get(id) ?? new Set<string>()
    if (active.has(key)) return
    active.add(key)
    outstanding.current.set(id, active)
    rerender(n => n+1)
    try {
      await action(AbortSignal.timeout(15000))
    } catch (error: any) {
      const uncertain = !error.status || error.status >= 500
      toast(uncertain ? t('未收到确认，请先核对电脑状态，避免重复提交。','No confirmation. Check the PC before retrying.') : error.message, false)
    } finally {
      await refresh()
      active.delete(key)
      if (!active.size) outstanding.current.delete(id)
      rerender(n => n+1)
    }
  }
  return {enabled, sending, submit, refresh, toast}
}
