import { useEffect, useRef, type MutableRefObject, type RefObject } from 'react'

type Props = {
  active: boolean
  streaming: boolean
  videoRef: RefObject<HTMLVideoElement>
  canvasRef: RefObject<HTMLCanvasElement>
  pointRef: MutableRefObject<{ x: number; y: number }>
  pictureWidth: number
}

const SIZE = 88
const ZOOM = 2.6

// Local zero-bandwidth precision magnifier rendered only while actively
// dragging in fine-precision mode so small targets are effortless to hit.
export function PointerLoupe({ active, streaming, videoRef, canvasRef, pointRef, pictureWidth }: Props) {
  const outRef = useRef<HTMLCanvasElement>(null)

  useEffect(() => {
    if (!active) return
    let raf = 0
    const draw = () => {
      raf = 0
      const target = outRef.current
      const src = streaming ? canvasRef.current : videoRef.current
      if (!target || !src) return
      const sw = streaming ? (src as HTMLCanvasElement).width : (src as HTMLVideoElement).videoWidth
      const sh = streaming ? (src as HTMLCanvasElement).height : (src as HTMLVideoElement).videoHeight
      if (sw > 0 && sh > 0) {
        const ctx = target.getContext('2d')
        if (ctx) {
          const dpr = Math.min(2, window.devicePixelRatio || 1)
          const px = Math.round(SIZE * dpr)
          if (target.width !== px || target.height !== px) {
            target.width = px
            target.height = px
          }
          const pt = pointRef.current
          // Convert the on-screen lens diameter back to source pixels at the current zoom.
          const sampleW = SIZE * sw / (ZOOM * Math.max(1, pictureWidth))
          const sampleH = sampleW
          const cx = pt.x * sw
          const cy = pt.y * sh
          const sx = cx - sampleW / 2
          const sy = cy - sampleH / 2
          ctx.clearRect(0, 0, px, px)
          ctx.fillStyle = '#0f172a'
          ctx.fillRect(0, 0, px, px)
          ctx.imageSmoothingEnabled = true
          ctx.drawImage(src, sx, sy, sampleW, sampleH, 0, 0, px, px)
        }
      }
      raf = requestAnimationFrame(draw)
    }
    raf = requestAnimationFrame(draw)
    return () => {
      if (raf) cancelAnimationFrame(raf)
    }
  }, [active, streaming, videoRef, canvasRef, pointRef, pictureWidth])

  if (!active) return null
  return (
    <div className="rf-loupe" aria-hidden="true">
      <canvas ref={outRef} />
      <span className="rf-loupe-cross" />
    </div>
  )
}
