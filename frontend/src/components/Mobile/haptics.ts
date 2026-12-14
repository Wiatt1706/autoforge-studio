import { isCapacitorNative } from '../../runtime'

let lastTick = 0

function plugin() {
  return isCapacitorNative() ? (window as any).Capacitor?.Plugins?.Haptics : null
}

function vibrate(ms: number) {
  try {
    if (!document.hidden && typeof navigator?.vibrate === 'function') navigator.vibrate(ms)
  } catch { /* Not supported or blocked */ }
}

/** Crisp scroll-detent tick, rate-limited so fast flicks feel smooth rather than buzzed. */
export function hapticTick() {
  if (document.hidden) return
  const now = performance.now()
  if (now - lastTick < 32) return
  lastTick = now
  const h = plugin()
  if (h?.selectionChanged) {
    void h.selectionChanged().catch(() => {})
    return
  }
  vibrate(6)
}

/** Light tactile confirmation for clicks and mode toggles. */
export function hapticTap() {
  if (document.hidden) return
  const h = plugin()
  if (h?.impact) {
    void h.impact({ style: 'LIGHT' }).catch(() => {})
    return
  }
  vibrate(10)
}

/** Unmistakable confirmation when a long-press locks drag mode. */
export function hapticLock() {
  if (document.hidden) return
  const h = plugin()
  if (h?.impact) {
    void h.impact({ style: 'MEDIUM' }).catch(() => {})
    return
  }
  vibrate(18)
}

/** Soft confirmation for clipboard sync or file transfer completion. */
export function hapticSuccess() {
  if (document.hidden) return
  const h = plugin()
  if (h?.notification) {
    void h.notification({ type: 'SUCCESS' }).catch(() => {})
    return
  }
  vibrate(12)
}

/** Distinct subtle double-pulse when a remote click waits on network recovery. */
export function hapticBlocked() {
  if (document.hidden) return
  const h = plugin()
  if (h?.notification) {
    void h.notification({ type: 'WARNING' }).catch(() => {})
    return
  }
  try {
    if (!document.hidden && typeof navigator?.vibrate === 'function') navigator.vibrate([12, 36, 12])
  } catch { /* Not supported */ }
}
