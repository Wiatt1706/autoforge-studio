import { useEffect, useState } from 'react'
import { AppWindow, LayoutGrid, Plus, RefreshCw, Trash2, X } from 'lucide-react'
import type { RemoteWindowItem } from '../../api/remote'

const PHRASES_KEY = 'runfold_quick_phrases'
const DEFAULT_PHRASES = ['已确认', '请稍候', '谢谢']

function loadPhrases(): string[] {
  try {
    const raw = localStorage.getItem(PHRASES_KEY)
    if (!raw) return DEFAULT_PHRASES
    const list = JSON.parse(raw)
    if (Array.isArray(list)) return list.filter((s): s is string => typeof s === 'string' && !!s.trim()).slice(0, 24)
  } catch { /* ignore */ }
  return DEFAULT_PHRASES
}

function savePhrases(list: string[]) {
  try { localStorage.setItem(PHRASES_KEY, JSON.stringify(list.slice(0, 24))) } catch { /* ignore */ }
}

/** Local-only reusable quick snippets rendered inside the keyboard panel slot. */
export function QuickPhrasesPanel({ onSend, disabled }: { onSend: (text: string) => void; disabled: boolean }) {
  const [items, setItems] = useState<string[]>(loadPhrases)
  const [adding, setAdding] = useState(false)
  const [text, setText] = useState('')

  function add() {
    const value = text.trim()
    if (!value) return
    const next = [value, ...items.filter(i => i !== value)].slice(0, 24)
    setItems(next)
    savePhrases(next)
    setText('')
    setAdding(false)
  }

  function remove(target: string) {
    const next = items.filter(i => i !== target)
    setItems(next)
    savePhrases(next)
  }

  return (
    <div className="rf-phrases">
      {adding ? (
        <div className="rf-phrase-add">
          <input
            value={text}
            placeholder="输入常用短语（仅保存在本机）"
            autoFocus
            onChange={e => setText(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); add() } }}
          />
          <button type="button" className="rf-phrase-save" onClick={add}>保存</button>
          <button type="button" aria-label="取消新增短语" onClick={() => { setAdding(false); setText('') }}><X size={15} /></button>
        </div>
      ) : (
        <div className="rf-phrase-grid">
          {items.map(item => (
            <div key={item} className="rf-phrase-chip">
              <button type="button" disabled={disabled} onClick={() => onSend(item)}>
                <span>{item}</span>
              </button>
              <button type="button" className="rf-phrase-del" aria-label={'删除短语 ' + item} onClick={() => remove(item)}>
                <Trash2 size={12} />
              </button>
            </div>
          ))}
          <button type="button" className="rf-phrase-new" onClick={() => setAdding(true)}>
            <Plus size={14} /><span>新增短语</span>
          </button>
        </div>
      )}
    </div>
  )
}

/** Clean bottom sheet for instant PC window switching without blind Alt+Tab. */
export function WindowSwitcherSheet({
  open,
  shortcuts,
  loadWindows,
  onFocus,
  onClose,
}: {
  open: boolean
  shortcuts: boolean
  loadWindows: () => Promise<RemoteWindowItem[]>
  onFocus: (hwnd: number, showDesktop?: boolean) => Promise<void>
  onClose: () => void
}) {
  const [items, setItems] = useState<RemoteWindowItem[]>([])
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState('')

  async function refresh() {
    setLoading(true)
    setErr('')
    try {
      setItems(await loadWindows())
    } catch (e: any) {
      setErr(e?.message || '未能读取电脑窗口列表')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (open) void refresh()
  }, [open])

  if (!open) return null
  return (
    <>
      <button type="button" className="rf-dock-dismiss" aria-label="关闭窗口切换" onClick={onClose} />
      <section className="rf-window-sheet" aria-label="切换电脑窗口">
        <header>
          <strong><AppWindow size={16} />切换电脑窗口</strong>
          <div>
            {shortcuts && (
              <button type="button" className="rf-win-desk" onClick={() => void onFocus(0, true).finally(onClose)}>
                <LayoutGrid size={13} />显示桌面
              </button>
            )}
            <button type="button" aria-label="刷新窗口列表" disabled={loading} onClick={() => void refresh()}>
              <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
            </button>
            <button type="button" aria-label="关闭" onClick={onClose}><X size={16} /></button>
          </div>
        </header>
        {err ? <p className="rf-win-empty">{err}</p> :
          loading && !items.length ? <p className="rf-win-empty">正在读取电脑窗口…</p> :
          !items.length ? <p className="rf-win-empty">当前没有可切换的窗口</p> : (
            <div className="rf-win-list">
              {items.map(w => (
                <button
                  key={w.hwnd}
                  type="button"
                  data-active={w.foreground || undefined}
                  onClick={() => void onFocus(w.hwnd, false).finally(onClose)}
                >
                  <span className="rf-win-title">{w.title}</span>
                  <small>{w.process}{w.minimized ? ' · 已最小化' : w.foreground ? ' · 当前' : ''}</small>
                </button>
              ))}
            </div>
          )}
      </section>
    </>
  )
}

/** Local zero-traffic snapshot of the live desktop frame as a PNG download. */
export function captureDesktopPng(
  video: HTMLVideoElement | null,
  canvas: HTMLCanvasElement | null,
  streaming: boolean,
): boolean {
  const src = streaming ? canvas : video
  if (!src) return false
  const w = streaming ? (src as HTMLCanvasElement).width : (src as HTMLVideoElement).videoWidth
  const h = streaming ? (src as HTMLCanvasElement).height : (src as HTMLVideoElement).videoHeight
  if (!w || !h) return false
  const out = document.createElement('canvas')
  out.width = w
  out.height = h
  const ctx = out.getContext('2d')
  if (!ctx) return false
  ctx.drawImage(src, 0, 0, w, h)
  out.toBlob(blob => {
    if (!blob) return
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `runfold-${new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19)}.png`
    a.style.display = 'none'
    document.body.appendChild(a)
    a.click()
    window.setTimeout(() => { URL.revokeObjectURL(url); a.remove() }, 1500)
  }, 'image/png')
  return true
}
