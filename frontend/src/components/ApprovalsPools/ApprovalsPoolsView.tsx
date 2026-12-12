import { useState } from 'react'
import { CheckCheck, Smartphone, Trash2 } from 'lucide-react'
import { api } from '../../api/client'
import { t } from '../../locale'
import type { ApprovalItem, DataPool } from '../../types'
import { Pools } from './Pools'

export interface Props {
  subTab: 'approvals' | 'pools'
  approvals: ApprovalItem[]
  pools: DataPool[]
  onRefresh: () => Promise<void>
  onOpenMobileModal: () => void
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}
const kinds = {
  confirm: t('确认', 'Confirmation'),
  choice: t('选择', 'Choice'),
  click_point: t('标记位置', 'Mark location'),
  text_input: t('输入', 'Text input'),
}
const states = {
  pending: t('待处理', 'Pending'),
  approved: t('已提交', 'Approved'),
  rejected: t('已拒绝', 'Rejected'),
  cancelled: t('已取消', 'Cancelled'),
  timeout: t('已超时', 'Timed out'),
}
const due = (a: ApprovalItem) =>
  a.timeout_sec > 0 ? Date.parse(a.created_at.replace(' ', 'T')) + a.timeout_sec * 1000 : Infinity

export function ApprovalsPoolsView(props: Props) {
  return (
    <div className="ops">
      <div className="wrap">{props.subTab === 'pools' ? <Pools {...props} /> : <Inbox {...props} />}</div>
    </div>
  )
}

function Inbox({ approvals, onOpenMobileModal, onRefresh, onNotify }: Props) {
  const [history, setHistory] = useState(false)
  const [query, search] = useState('')
  const [kind, filter] = useState('')
  const [busy, setBusy] = useState('')
  const pending = approvals.filter((a) => a.status === 'pending').length
  const rows = approvals.filter(
    (a) =>
      (a.status === 'pending') !== history &&
      (!kind || kind === a.approval_type) &&
      [a.title, a.workflow_name, a.step_name, a.prompt, a.run_id]
        .join(' ')
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  )
  if (!history) rows.sort((a, b) => due(a) - due(b))
  async function act(id: string, fn: () => Promise<unknown>) {
    if (busy) return
    setBusy(id)
    try {
      await fn()
      await onRefresh()
    } catch (e) {
      onNotify(String(e), 'error')
    } finally {
      setBusy('')
    }
  }
  return (
    <>
      <div className="bar">
        <div>
          <h2>{t('人工协助', 'Human review')}</h2>
          <p>
            {t(
              '优先处理即将到期的请求。手机与电脑同步处理结果。',
              'Earliest deadlines first. Responses sync across devices.',
            )}
          </p>
        </div>
        <div className="tools">
          <button
            disabled={!!busy}
            onClick={() =>
              act('demo', async () => {
                await api.createDemoApproval()
                setHistory(false)
                search('')
                filter('')
              })
            }
          >
            {t('创建测试请求', 'Create test request')}
          </button>
          <button className="primary" onClick={onOpenMobileModal}>
            <Smartphone />
            {t('配对手机', 'Pair phone')}
          </button>
        </div>
      </div>
      <div className="tools">
        <button aria-pressed={!history} onClick={() => setHistory(false)}>
          {states.pending} · {pending}
        </button>
        <button aria-pressed={history} onClick={() => setHistory(true)}>
          {t('最近处理', 'Recent history')} · {approvals.length - pending}
        </button>
        <input
          className="grow"
          placeholder={t('搜索流程、步骤、内容或运行 ID', 'Search workflow, step, prompt or run ID')}
          value={query}
          onChange={(e) => search(e.target.value)}
        />
        <select aria-label={t('请求类型', 'Request type')} value={kind} onChange={(e) => filter(e.target.value)}>
          <option value="">{t('全部类型', 'All types')}</option>
          {Object.entries(kinds).map(([k, v]) => (
            <option value={k} key={k}>
              {v}
            </option>
          ))}
        </select>
        <button onClick={() => act('refresh', async () => {})} disabled={!!busy}>
          {t('刷新', 'Refresh')}
        </button>
      </div>
      {!rows.length && (
        <div className="card empty">
          <CheckCheck />
          {query || kind
            ? t('没有匹配的请求', 'No matching requests')
            : history
              ? t('暂无处理记录', 'No recent history')
              : t(
                  '没有待处理的请求。流程需要你确认时，会在这里显示。',
                  'All caught up. Requests will appear when a workflow needs you.',
                )}
        </div>
      )}
      {rows.map((a) => (
        <Review key={a.id} a={a} disabled={!!busy} submit={(fn) => act(a.id, fn)} />
      ))}
    </>
  )
}

function Review({
  a,
  disabled,
  submit,
}: {
  a: ApprovalItem
  disabled: boolean
  submit: (fn: () => Promise<unknown>) => void
}) {
  const [text, setText] = useState('')
  const [point, setPoint] = useState<{ click_norm_x: number; click_norm_y: number }>()
  const kind = a.approval_type
  const open = a.status === 'pending'
  const marking = open && kind === 'click_point'
  const deadline = due(a)
  function resolve(approved: boolean) {
    const data = kind === 'choice' ? { choice: text } : kind === 'text_input' ? { text } : point
    submit(() => api.resolveApproval(a.id, { approved, ...(approved ? data : {}) }))
  }
  return (
    <div className="card stack">
      <div className="bar">
        <div className="tools">
          <span className={'badge ' + (open ? 'info' : a.status === 'approved' ? 'ok' : '')}>
            {open ? kinds[kind] : states[a.status]}
          </span>
          <small>{[a.workflow_name, a.step_name].filter(Boolean).join(' / ')}</small>
        </div>
        <small>
          {open && Number.isFinite(deadline)
            ? t('截止 ', 'Due ') + new Date(deadline).toLocaleString()
            : a.resolved_at || a.created_at}
        </small>
      </div>
      <div>
        <h3>{a.title}</h3>
        <p className="whitespace-pre-wrap">{a.prompt}</p>
      </div>
      {open && a.screenshot_filename && (
        <div>
          {marking && (
            <p>{t('点击截图标记位置，再确认提交。', 'Click the screenshot to mark a point, then submit.')}</p>
          )}
          <div style={{ position: 'relative', width: 'fit-content', maxWidth: '100%' }}>
            <img
              loading="lazy"
              alt={a.title}
              style={{
                display: 'block',
                maxWidth: '100%',
                maxHeight: '45vh',
                cursor: marking ? 'crosshair' : 'default',
              }}
              src={'/media/approvals/' + encodeURIComponent(a.screenshot_filename)}
              onClick={(e) => {
                if (!marking || !e.currentTarget.naturalWidth) return
                const r = e.currentTarget.getBoundingClientRect()
                setPoint({
                  click_norm_x: (e.clientX - r.left) / r.width,
                  click_norm_y: (e.clientY - r.top) / r.height,
                })
              }}
            />
            {point && (
              <span
                style={{
                  position: 'absolute',
                  pointerEvents: 'none',
                  top: point.click_norm_y * 100 + '%',
                  left: point.click_norm_x * 100 + '%',
                  transform: 'translate(-50%,-50%)',
                  borderRadius: '50%',
                  background: '#e22d59',
                  border: '2px solid white',
                  width: 16,
                  height: 16,
                }}
              />
            )}
          </div>
        </div>
      )}
      {open && kind === 'text_input' && (
        <input
          value={text}
          placeholder={t('输入回复', 'Enter a response')}
          onChange={(e) => setText(e.target.value)}
        />
      )}
      {open && kind === 'choice' && (
        <div className="tools">
          {a.options.map((o) => (
            <button key={o} aria-pressed={text === o} onClick={() => setText(o)}>
              {o}
            </button>
          ))}
        </div>
      )}
      {!open && a.response_text && (
        <details>
          <summary>{t('查看回复', 'View response')}</summary>
          <pre>{a.response_text}</pre>
        </details>
      )}
      <div className="bar">
        <small>{a.run_id}</small>
        {open ? (
          <div className="tools">
            <button
              disabled={disabled}
              className="danger"
              onClick={() => {
                if (confirm(t('拒绝这条请求？', 'Reject this request?'))) resolve(false)
              }}
            >
              {t('拒绝', 'Reject')}
            </button>
            <button
              className="primary"
              disabled={disabled || (marking ? !point : kind !== 'confirm' && !text.trim())}
              onClick={() => resolve(true)}
            >
              {t('确认提交', 'Approve')}
            </button>
          </div>
        ) : (
          <button
            className="danger"
            disabled={disabled}
            onClick={() => {
              if (confirm(t('删除这条记录？', 'Delete this record?'))) submit(() => api.deleteApproval(a.id))
            }}
          >
            <Trash2 />
            {t('删除', 'Delete')}
          </button>
        )}
      </div>
    </div>
  )
}
