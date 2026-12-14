import { useEffect, useState } from 'react'
import { AlertCircle, ChevronDown, Clock, Terminal } from 'lucide-react'
import type { ActiveRunInfo, ApprovalItem, RunLogEntry } from '../../types'

type Props = {
  run?: ActiveRunInfo
  approval?: ApprovalItem
  logs?: RunLogEntry[]
}

function formatCountdown(expiresAt?: number | null): string {
  if (!expiresAt) return ''
  const left = Math.max(0, Math.floor(expiresAt - Date.now() / 1000))
  const m = Math.floor(left / 60)
  const s = left % 60
  return `${m}:${String(s).padStart(2, '0')}`
}

// Collapsible contextual pill shown only during workflow assistance/approval
// takeover. Collapsed by default after inspection so the canvas stays clean.
export function AssistCapsule({ run, approval, logs }: Props) {
  const [open, setOpen] = useState(false)
  const [countdown, setCountdown] = useState(() => formatCountdown(run?.assistance?.expires_at))
  const expiresAt = run?.assistance?.expires_at

  useEffect(() => {
    if (!expiresAt) {
      setCountdown('')
      return
    }
    setCountdown(formatCountdown(expiresAt))
    const timer = window.setInterval(() => setCountdown(formatCountdown(expiresAt)), 1000)
    return () => clearInterval(timer)
  }, [expiresAt])

  if (!run && !approval) return null
  const title = approval?.title || run?.workflow_name || '人工接管'
  const step = run?.current_step_name || approval?.step_name || ''
  const detail = approval?.prompt || run?.assistance?.message || ''
  const recent = (logs || []).slice(-3).reverse()

  return (
    <div className="rf-assist-capsule" onPointerDown={e => e.stopPropagation()}>
      <button
        type="button"
        className="rf-assist-pill"
        aria-expanded={open}
        aria-label="接管任务详情"
        onClick={() => setOpen(v => !v)}
      >
        <AlertCircle size={13} className="shrink-0" />
        <span>{title}</span>
        {countdown && <time><Clock size={11} />{countdown}</time>}
        <ChevronDown size={13} className={open ? 'rotate-180 transition-transform' : 'transition-transform'} />
      </button>
      {open && (
        <div className="rf-assist-card" role="region" aria-label="当前接管上下文">
          <div className="rf-assist-meta">
            <strong>{title}</strong>
            {step && <small>步骤：{step}</small>}
          </div>
          {detail && <p>{detail}</p>}
          {recent.length > 0 && (
            <div className="rf-assist-logs">
              <div><Terminal size={11} />最近日志</div>
              {recent.map((log, i) => (
                <code key={i} data-level={log.level}>
                  {log.timestamp.slice(0, 8)} {log.message}
                </code>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
