import { useLayoutEffect, useRef } from 'react'
import { clamp, dockFrame, interpolate, physicalRect, type Anchor, type Frame, type Stage } from './geometry'

type Native = { invoke: (cmd: 'clip' | 'quit', args?: { rect: number[] }) => Promise<void> }
export const native = (window as Window & { __TAURI__?: { core?: Native } }).__TAURI__?.core

// Only one IPC call in flight. Replace any intermediate pending frame with the
// latest one, including the final frame if the animation has already stopped.
function clipper(bridge: Native) {
  let pending: number[] | undefined
  let busy = false
  let last = ''
  return async (frame: Frame) => {
    pending = physicalRect(frame, window.devicePixelRatio)
    if (busy) return
    busy = true
    try {
      while (pending) {
        const rect = pending
        pending = undefined
        const key = rect.join()
        if (key === last) continue
        await bridge.invoke('clip', { rect })
        last = key
      }
    } catch (error) {
      console.error('Runo window clipping failed', error)
      await bridge.invoke('quit')
    } finally {
      busy = false
    }
  }
}

const clip = native && clipper(native)
const motion = matchMedia('(prefers-reduced-motion: reduce)')

export function useDock(stage: Stage, preferredHeight: number) {
  const ref = useRef<HTMLDivElement>(null)
  const frame = useRef<Frame>()
  const anchor = useRef<Anchor>({
    x: innerWidth / 2 + Math.min(484, innerWidth - 28) / 2 - 30, y: innerHeight * .75,
  })

  useLayoutEffect(() => {
    const dock = ref.current!
    let raf = 0
    let drag: { id: number; x: number; y: number; start: Frame } | undefined
    let moved = false
    const draw = (f: Frame) => {
      const previous = frame.current
      frame.current = f
      const css = dock.style
      css.transform = `translate3d(${f.x}px, ${f.y}px, 0)`
      if (previous?.width !== f.width) css.width = f.width + 'px'
      if (previous?.height !== f.height) css.height = f.height + 'px'
      if (previous?.progress !== f.progress) css.setProperty('--p', String(f.progress))
      if (previous?.open !== f.open) css.setProperty('--open', String(f.open))
      if (previous?.extra !== f.extra) css.setProperty('--extra', f.extra + 'px')
      void clip?.(f)
    }
    const layout = (animate = false) => {
      cancelAnimationFrame(raf)
      const from = frame.current
      const to = dockFrame(stage, anchor.current, innerWidth, innerHeight, preferredHeight)
      if (!from?.extra || to.extra) dock.dataset.side = anchor.current.x < innerWidth / 2 ? 'left' : 'right'
      const finish = () => {
        draw(to)
        delete dock.dataset.moving
        if (!to.extra) dock.dataset.side = anchor.current.x < innerWidth / 2 ? 'left' : 'right'
      }
      if (!animate || !from || motion.matches ||
        (Object.keys(to) as (keyof Frame)[]).every(k => to[k] === from[k])) return finish()
      dock.dataset.moving = 'true'
      const duration = from.width === to.width && from.height !== to.height ? 330
        : from.progress || to.progress ? 510 : 460
      const start = performance.now()
      const tick = (now: number) => {
        const t = clamp((now - start) / duration, 0, 1)
        if (t === 1) return finish()
        draw(interpolate(from, to, t))
        raf = requestAnimationFrame(tick)
      }
      raf = requestAnimationFrame(tick)
    }
    const down = (e: PointerEvent) => {
      moved = false
      const target = e.target as HTMLElement
      if (e.button || !e.isPrimary || !target.closest('[data-grip]') || target.closest('button:not([data-grip])')) return
      drag = { id: e.pointerId, x: e.clientX, y: e.clientY, start: frame.current! }
    }
    const move = (e: PointerEvent) => {
      if (!drag || e.pointerId !== drag.id) return
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y
      if (!moved && Math.hypot(dx, dy) < 4) return
      if (!moved) dock.setPointerCapture(e.pointerId)
      moved = true
      const { start } = drag
      const x = clamp(start.x + dx, 14, innerWidth - start.width - 14)
      const y = clamp(start.y + dy, 14, innerHeight - start.height - 14)
      if (stage === 'editor' || stage === 'inspector') {
        anchor.current.panel = { x: x + (dock.dataset.side === 'left' ? 0 : start.extra), y }
      } else {
        anchor.current = { x: x + (x + start.width / 2 < innerWidth / 2 ? 30 : start.width - 30),
          y: y + start.height - 30, panel: stage === 'panel' ? { x, y } : undefined }
      }
      cancelAnimationFrame(raf)
      raf = requestAnimationFrame(() => layout())
    }
    const end = () => { drag = undefined }
    const click = (e: MouseEvent) => {
      if (moved && e.detail) {
        e.stopPropagation()
        e.preventDefault()
      }
      moved = false
    }
    const resize = () => layout()
    layout(true)
    const controller = new AbortController()
    const { signal } = controller
    dock.addEventListener('pointerdown', down, { signal })
    window.addEventListener('pointermove', move, { signal })
    window.addEventListener('pointerup', end, { signal })
    window.addEventListener('pointercancel', end, { signal })
    dock.addEventListener('click', click, { capture: true, signal })
    window.addEventListener('resize', resize, { signal })
    motion.addEventListener('change', resize, { signal })
    return () => {
      controller.abort()
      cancelAnimationFrame(raf)
    }
  }, [stage, preferredHeight])
  return ref
}
