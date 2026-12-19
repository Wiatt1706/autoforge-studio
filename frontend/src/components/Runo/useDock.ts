import { useLayoutEffect, useRef, useState } from 'react'
import { clamp, dockFrame, dragAnchor, interpolate, physicalRect, type Anchor, type Frame, type Stage } from './geometry'
import { native, type Native } from './desktop'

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
const positionKey = 'runfold.runo.position.v1'
function initialPosition(): Anchor {
  try {
    const pos = JSON.parse(localStorage.getItem(positionKey) || 'null')
    if (Number.isFinite(pos?.x) && Number.isFinite(pos?.y) && pos.x >= 0 && pos.x <= 1 && pos.y >= 0 && pos.y <= 1) {
      return { x: pos.x * innerWidth, y: pos.y * innerHeight }
    }
  } catch { /* Storage may be disabled. */ }
  return { x: innerWidth / 2 + Math.min(484, innerWidth - 28) / 2 - 30, y: innerHeight * .75 }
}

export function useDock(stage: Stage, preferredHeight: number, reduced: boolean) {
  const ref = useRef<HTMLDivElement>(null)
  const frame = useRef<Frame>()
  const [initial] = useState(initialPosition)
  const anchor = useRef(initial)
  const [dragging, setDragging] = useState(false)
  const relayout = useRef<(stage: Stage, height: number, reduced: boolean) => void>()

  useLayoutEffect(() => {
    const dock = ref.current!
    let raf = 0, dragFrame = 0
    let currentStage = stage, currentHeight = preferredHeight
    let drag: { id: number; x: number; y: number; start: Frame } | undefined
    let moved = false
    const draw = (f: Frame) => {
      const previous = frame.current
      frame.current = f
      const css = dock.style
      if (previous?.x !== f.x || previous?.y !== f.y) css.transform = `translate3d(${f.x}px, ${f.y}px, 0)`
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
      const to = dockFrame(currentStage, anchor.current, innerWidth, innerHeight, currentHeight)
      const side = anchor.current.side ?? (anchor.current.x < innerWidth / 2 ? 'left' : 'right')
      if ((!from?.extra || to.extra) && dock.dataset.side !== side) dock.dataset.side = side
      const finish = () => {
        draw(to)
        delete dock.dataset.moving
        if (!to.extra && dock.dataset.side !== side) dock.dataset.side = side
      }
      if (!animate || !from ||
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
      if (e.button || !e.isPrimary || !target.closest('[data-grip]') ||
        target.closest('button:not([data-grip]),textarea,input')) return
      // The native hit region ends immediately at the orb. Capture before the
      // first movement so even a quick flick cannot fall through to the desktop.
      target.closest('[data-grip]')!.setPointerCapture(e.pointerId)
      drag = { id: e.pointerId, x: e.clientX, y: e.clientY, start: frame.current! }
      setDragging(true)
    }
    const move = (e: PointerEvent) => {
      if (!drag || e.pointerId !== drag.id) return
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y
      if (!moved && Math.hypot(dx, dy) < 4) return
      moved = true
      anchor.current = dragAnchor(drag.start, dx, dy, innerWidth, innerHeight, dock.dataset.side === 'right')
      if (!dragFrame) dragFrame = requestAnimationFrame(() => { dragFrame = 0; layout() })
    }
    const end = (event: Event) => {
      if (!drag || event instanceof PointerEvent && event.pointerId !== drag.id) return
      drag = undefined
      setDragging(false)
      if (!moved) return
      try {
        const { x, y } = anchor.current
        localStorage.setItem(positionKey, JSON.stringify({ x: x / innerWidth, y: y / innerHeight }))
      } catch { /* The current session still keeps its position. */ }
    }
    const click = (e: MouseEvent) => {
      if (moved && e.detail) {
        e.stopPropagation()
        e.preventDefault()
      }
      moved = false
    }
    const resize = () => layout()
    relayout.current = (nextStage, height, instant) => {
      currentStage = nextStage
      currentHeight = height
      layout(!drag && !instant)
    }
    const controller = new AbortController()
    const { signal } = controller
    dock.addEventListener('pointerdown', down, { signal })
    window.addEventListener('pointermove', move, { signal })
    window.addEventListener('pointerup', end, { signal })
    window.addEventListener('pointercancel', end, { signal })
    window.addEventListener('blur', end, { signal })
    dock.addEventListener('lostpointercapture', end, { signal })
    dock.addEventListener('click', click, { capture: true, signal })
    window.addEventListener('resize', resize, { signal })
    return () => {
      controller.abort()
      cancelAnimationFrame(raf)
      cancelAnimationFrame(dragFrame)
    }
  }, [])
  useLayoutEffect(() => relayout.current?.(stage, preferredHeight, reduced), [stage, preferredHeight, reduced])
  return { ref, dragging }
}
