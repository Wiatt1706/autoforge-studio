import { useEffect, useState, type ReactNode } from 'react'
import { Loader2 } from 'lucide-react'

export const message = (e: unknown) => e instanceof Error ? e.message : '请求失败，请稍后重试'

// Keep requests local to the visible view. Key the component by object ID
// when switching entities so a late response never replaces newer content.
export function Resource<T>({ load, children, fallback }: {
  fallback?: ReactNode
  load: (signal: AbortSignal) => Promise<T>
  children: (value: T, reload: () => void) => ReactNode
}) {
  const [data, setData] = useState<T>()
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const reload = () => setRevision(i => i + 1)
  useEffect(() => {
    const ctrl = new AbortController()
    setError('')
    setData(undefined)
    load(ctrl.signal).then(value => {
      if (!ctrl.signal.aborted) setData(value)
    }, e => {
      if (!ctrl.signal.aborted) setError(message(e))
    })
    return () => ctrl.abort()
  }, [revision])
  if (error) return <div role="alert" className="rn-empty">{error}<button onClick={reload}>重试</button>{fallback}</div>
  if (!data) return <div role="status" className="rn-empty"><Loader2 className="animate-spin" />加载中…</div>
  return <>{children(data, reload)}</>
}
