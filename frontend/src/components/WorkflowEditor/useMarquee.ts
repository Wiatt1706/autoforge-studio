import { useEffect, useRef, type PointerEvent as ReactPointerEvent } from 'react'

export const DRAG_THRESHOLD = 4
const SCROLL_EDGE = 60

export function scrollAtEdge(container: HTMLElement, cr: DOMRect, y: number) {
  const edge = Math.min(SCROLL_EDGE, cr.height / 4)
  const top = cr.top + edge
  const bottom = cr.bottom - edge
  const distance = y < top ? y - top : y > bottom ? y - bottom : 0
  if (!distance || !edge) return false
  const ratio = Math.min(1, Math.abs(distance) / edge)
  const before = container.scrollTop
  container.scrollTop += Math.sign(distance) * Math.max(1, Math.round(ratio * ratio * 22))
  return container.scrollTop !== before
}

function point(el: HTMLElement, rect: DOMRect, clientX: number, clientY: number) {
  return {
    x: el.scrollLeft + Math.min(Math.max(clientX - rect.left, 0), el.clientWidth),
    y: el.scrollTop + Math.min(Math.max(clientY - rect.top, 0), el.clientHeight),
  }
}

// Snapshot only editable rows, in scroll coordinates. Scrolling never moves the anchor.
function measureRows(host: HTMLElement, rect: DOMRect) {
  const dx = host.scrollLeft - rect.left
  const dy = host.scrollTop - rect.top
  return Array.from(host.querySelectorAll<HTMLElement>('[data-step-id]'), el => {
    const r = el.getBoundingClientRect()
    return { el, id: el.dataset.stepId!, left: r.left + dx, top: r.top + dy, right: r.right + dx, bottom: r.bottom + dy }
  })
}

interface Gesture {
  host: HTMLDivElement
  pointer: number
  startId?: string
  start: { x: number; y: number }
  x: number
  y: number
  additive: boolean
  shift: boolean
  rows?: ReturnType<typeof measureRows>
  picked?: Set<string>
  frame?: number
}

export function useMarquee(enabled: boolean, selected: Set<string>, commit?: (ids: string[]) => void) {
  const gesture = useRef<Gesture | null>(null)
  const box = useRef<HTMLDivElement>(null)
  const count = useRef<HTMLElement>(null)

  function clear() {
    const g = gesture.current
    if (!g) return
    gesture.current = null
    if (g.frame !== undefined) cancelAnimationFrame(g.frame)
    if (g.host.hasPointerCapture(g.pointer)) g.host.releasePointerCapture(g.pointer)
    if (box.current) box.current.hidden = true
    if (count.current) count.current.textContent = String(selected.size)
    g.rows?.forEach(({el}) => el.removeAttribute('data-preview'))
  }

  useEffect(() => {
    if (!enabled) return
    function cancelOnEscape(e: KeyboardEvent) {
      if (e.key !== 'Escape' || !gesture.current) return
      e.preventDefault()
      e.stopPropagation()
      clear()
    }
    window.addEventListener('keydown', cancelOnEscape, true)
    window.addEventListener('blur', clear)
    window.addEventListener('resize', clear)
    return () => {
      window.removeEventListener('keydown', cancelOnEscape, true)
      window.removeEventListener('blur', clear)
      window.removeEventListener('resize', clear)
      clear()
    }
  }, [enabled, selected])

  function update(g: Gesture, scroll: boolean) {
    const rect = g.host.getBoundingClientRect()
    const end = point(g.host, rect, g.x, g.y)
    const width = Math.abs(end.x - g.start.x)
    const height = Math.abs(end.y - g.start.y)
    if (!g.rows && Math.max(width, height) < DRAG_THRESHOLD) return
    g.rows ??= measureRows(g.host, rect)
    const left = Math.min(end.x, g.start.x)
    const top = Math.min(end.y, g.start.y)
    const next = new Set(g.additive ? selected : [])
    for (const row of g.rows) {
      if (row.bottom > top && row.top < top + height && row.right >= left && row.left <= left + width) next.add(row.id)
      const hit = next.has(row.id)
      if ((g.picked ?? selected).has(row.id) !== hit) row.el.dataset.preview = String(hit)
    }
    g.picked = next
    if (count.current) count.current.textContent = String(next.size)
    if (box.current) {
      box.current.hidden = false
      Object.assign(box.current.style, {
        transform: `translate(${left}px, ${top}px)`, width: Math.max(1, width) + 'px', height: Math.max(1, height) + 'px',
      })
    }
    if (scroll && scrollAtEdge(g.host, rect, g.y)) schedule()
  }

  function schedule() {
    const g = gesture.current
    if (!g || g.frame !== undefined) return
    g.frame = requestAnimationFrame(() => {
      g.frame = undefined
      update(g, true)
    })
  }

  function begin(e: ReactPointerEvent<HTMLDivElement>, startId?: string) {
    if (!enabled || !commit || gesture.current) return
    const host = e.currentTarget
    const rect = host.getBoundingClientRect()
    if (e.clientX >= rect.left + host.clientWidth || e.clientY >= rect.top + host.clientHeight) return
    gesture.current = {
      host, pointer: e.pointerId, startId, start: point(host, rect, e.clientX, e.clientY),
      x: e.clientX, y: e.clientY, additive: e.ctrlKey || e.metaKey || e.shiftKey, shift: e.shiftKey,
    }
    host.setPointerCapture(e.pointerId)
    e.preventDefault()
  }

  function move(e: ReactPointerEvent<HTMLDivElement>) {
    const g = gesture.current
    if (!g || g.pointer !== e.pointerId) return
    g.x = e.clientX
    g.y = e.clientY
    schedule()
  }

  function finish(e: ReactPointerEvent<HTMLDivElement>) {
    const g = gesture.current
    if (!g || g.pointer !== e.pointerId) return
    g.x = e.clientX
    g.y = e.clientY
    update(g, false)
    clear()
    if (g.picked) commit?.([...g.picked])
    else if (g.startId) {
      const next = new Set(selected)
      if (g.shift || !next.has(g.startId)) next.add(g.startId)
      else next.delete(g.startId)
      commit?.([...next])
    } else if (!g.additive) commit?.([])
  }

  function cancel(e: ReactPointerEvent<HTMLDivElement>) {
    if (gesture.current?.pointer === e.pointerId) clear()
  }

  return { begin, box, count, handlers: {
    onPointerMove: move, onPointerUp: finish, onPointerCancel: cancel,
    onLostPointerCapture: cancel, onScroll: schedule,
  } }
}
