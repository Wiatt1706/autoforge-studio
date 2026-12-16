// Share the effect lifecycle across list, diff and performance reads. Deferring one
// turn skips transient selections and React's development-only remount.
export function versionRequest<T>(
  load: (signal: AbortSignal) => Promise<T>,
  ready: (result: T) => void,
  failed: (error: unknown) => void,
) {
  const controller = new AbortController()
  const { signal } = controller
  const timer = window.setTimeout(async () => {
    try {
      const result = await load(signal)
      if (!signal.aborted) ready(result)
    } catch (e) {
      if (!signal.aborted) failed(e)
    }
  }, 0)
  return () => {
    window.clearTimeout(timer)
    controller.abort()
  }
}
