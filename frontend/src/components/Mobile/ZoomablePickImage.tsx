import { useRef, useState } from 'react'
import { Crosshair, ZoomIn, ZoomOut } from 'lucide-react'

type Props = {
  src: string
  alt: string
  enabled: boolean
  point?: { x: number; y: number }
  onPick: (pt: { x: number; y: number }) => void
}

// Zoomable screenshot picker for `click_point` approvals so tiny targets on
// mobile screens can be inspected and tapped with pixel-accurate coordinates.
export function ZoomablePickImage({ src, alt, enabled, point, onPick }: Props) {
  const [zoom, setZoom] = useState(1)
  const [pan, setPan] = useState({ x: 0, y: 0 })
  const imgRef = useRef<HTMLImageElement>(null)
  const boxRef = useRef<HTMLDivElement>(null)
  const dragRef = useRef<{ id: number; startX: number; startY: number; ox: number; oy: number; moved: boolean } | null>(null)

  const clampPan = (nx: number, ny: number, z: number) => {
    const box = boxRef.current
    if (!box || z <= 1) return { x: 0, y: 0 }
    const maxX = ((z - 1) * box.clientWidth) / 2
    const maxY = ((z - 1) * box.clientHeight) / 2
    return {
      x: Math.max(-maxX, Math.min(maxX, nx)),
      y: Math.max(-maxY, Math.min(maxY, ny)),
    }
  }

  function toggleZoom() {
    if (zoom > 1) {
      setZoom(1)
      setPan({ x: 0, y: 0 })
    } else {
      setZoom(2.2)
    }
  }

  return (
    <div
      ref={boxRef}
      className="relative w-fit max-w-full mx-auto overflow-hidden rounded-lg bg-slate-900/5"
      style={{ touchAction: zoom > 1 ? 'none' : 'manipulation' }}
      onPointerDown={e => {
        if (!enabled) return
        dragRef.current = { id: e.pointerId, startX: e.clientX, startY: e.clientY, ox: pan.x, oy: pan.y, moved: false }
        if (zoom > 1) e.currentTarget.setPointerCapture(e.pointerId)
      }}
      onPointerMove={e => {
        const d = dragRef.current
        if (!d || d.id !== e.pointerId || zoom <= 1) return
        const dx = e.clientX - d.startX
        const dy = e.clientY - d.startY
        if (Math.hypot(dx, dy) > 5) d.moved = true
        if (d.moved) setPan(clampPan(d.ox + dx, d.oy + dy, zoom))
      }}
      onPointerUp={e => {
        const d = dragRef.current
        dragRef.current = null
        if (!d || d.id !== e.pointerId || d.moved || !enabled) return
        const img = imgRef.current
        if (!img) return
        const rect = img.getBoundingClientRect()
        if (rect.width <= 0 || rect.height <= 0) return
        const x = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width))
        const y = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height))
        onPick({ x, y })
      }}
      onPointerCancel={() => { dragRef.current = null }}
    >
      <div
        className="relative origin-center transition-transform duration-100"
        style={{ transform: `translate3d(${pan.x}px, ${pan.y}px, 0) scale(${zoom})` }}
      >
        <img ref={imgRef} src={src} alt={alt} className="max-h-72 rounded-lg block select-none pointer-events-none" />
        {point && (
          <div
            className="absolute w-7 h-7 -ml-3.5 -mt-3.5 rounded-full border-2 border-cyan-300 bg-cyan-400/35 pointer-events-none flex items-center justify-center"
            style={{ left: point.x * 100 + '%', top: point.y * 100 + '%', transform: `scale(${1 / zoom})` }}
          >
            <Crosshair className="w-4 h-4 text-white" />
          </div>
        )}
      </div>
      <button
        type="button"
        aria-label={zoom > 1 ? '还原截图' : '放大截图选点'}
        onPointerDown={e => e.stopPropagation()}
        onClick={e => { e.stopPropagation(); toggleZoom() }}
        className="absolute right-2 bottom-2 flex items-center gap-1 rounded-full bg-slate-900/75 text-white text-[11px] font-medium px-2.5 py-1 backdrop-blur-sm"
      >
        {zoom > 1 ? <><ZoomOut size={12} />1×</> : <><ZoomIn size={12} />放大选点</>}
      </button>
    </div>
  )
}
