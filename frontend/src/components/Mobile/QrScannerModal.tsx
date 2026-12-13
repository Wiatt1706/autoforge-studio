import React, { useEffect, useRef, useState } from 'react'
import jsQR from 'jsqr'
import { Camera, Image as ImageIcon, X } from 'lucide-react'

interface Props {
  control?: boolean
  onDecoded: (text: string) => void
  onClose: () => void
}

export const QrScannerModal: React.FC<Props> = ({ onDecoded, onClose, control=false }) => {
  const decoded = useRef(onDecoded)
  decoded.current = onDecoded
  const videoRef = useRef<HTMLVideoElement | null>(null)
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const fileRef = useRef<HTMLInputElement | null>(null)
  const [camError, setCamError] = useState('')
  const [status, setStatus] = useState('正在打开相机，请对准电脑端配对二维码...')

  useEffect(() => {
    let active = true
    let stream: MediaStream | null = null
    let rafId = 0
    let lastScan = 0

    const stopStream = () => {
      if (rafId) cancelAnimationFrame(rafId)
      if (stream) {
        stream.getTracks().forEach((t) => t.stop())
        stream = null
      }
    }

    const scanLoop = (ts: number) => {
      if (!active) return
      rafId = requestAnimationFrame(scanLoop)
      if (ts - lastScan < 140) return
      lastScan = ts

      const video = videoRef.current
      const canvas = canvasRef.current
      if (!video || !canvas || video.readyState < 2 || video.videoWidth === 0) return

      const maxDim = 640
      const scale = Math.min(1, maxDim / Math.max(video.videoWidth, video.videoHeight))
      const w = Math.max(1, Math.round(video.videoWidth * scale))
      const h = Math.max(1, Math.round(video.videoHeight * scale))
      if (canvas.width !== w) canvas.width = w
      if (canvas.height !== h) canvas.height = h
      const ctx = canvas.getContext('2d', { willReadFrequently: true })
      if (!ctx) return
      ctx.drawImage(video, 0, 0, w, h)
      const imgData = ctx.getImageData(0, 0, w, h)
      const code = jsQR(imgData.data, w, h, { inversionAttempts: 'dontInvert' })
      if (code?.data) {
        active = false
        stopStream()
        decoded.current(code.data)
      }
    }

    async function startCamera() {
      if (!navigator.mediaDevices?.getUserMedia) {
        setCamError('当前环境不支持直接调用摄像头，可点击下方「从相册识别二维码」或粘贴配对链接。')
        return
      }
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } },
          audio: false,
        })
        if (!active) {
          stopStream()
          return
        }
        if (videoRef.current) {
          videoRef.current.srcObject = stream
          await videoRef.current.play().catch(() => {})
          setStatus(control?'请扫描电脑生成的远程桌面授权码':'请扫描电脑「连接手机」里的连接码')
          rafId = requestAnimationFrame(scanLoop)
        }
      } catch (e: any) {
        setCamError(`相机启动失败（${e?.name || '权限未开启'}），请允许相机权限，或点击下方从相册选择二维码图片。`)
      }
    }

    startCamera()
    return () => {
      active = false
      stopStream()
    }
  }, [control])

  const decodeFromImage = async (file: File) => {
    setCamError('')
    setStatus('正在识别图片中的二维码...')
    try {
      const url = URL.createObjectURL(file)
      const img = new Image()
      await new Promise<void>((resolve, reject) => {
        img.onload = () => resolve()
        img.onerror = () => reject(new Error('图片读取失败'))
        img.src = url
      })
      const maxDim = 1024
      const scale = Math.min(1, maxDim / Math.max(img.width, img.height))
      const w = Math.max(1, Math.round(img.width * scale))
      const h = Math.max(1, Math.round(img.height * scale))
      const canvas = document.createElement('canvas')
      canvas.width = w
      canvas.height = h
      const ctx = canvas.getContext('2d')
      if (!ctx) throw new Error('画布不可用')
      ctx.drawImage(img, 0, 0, w, h)
      URL.revokeObjectURL(url)
      const data = ctx.getImageData(0, 0, w, h)
      const code = jsQR(data.data, w, h, { inversionAttempts: 'attemptBoth' })
      if (code?.data) {
        onDecoded(code.data)
      } else {
        setCamError('未在所选图片中检测到有效二维码，请确认二维码清晰完整。')
      }
    } catch {
      setCamError('图片解码失败，请重试或直接粘贴配对链接。')
    }
  }

  return (
    <div className="af-dark-surface fixed inset-0 z-[60] bg-black/90 backdrop-blur-xl flex flex-col">
      <div className="px-4 py-3.5 flex items-center justify-between border-b border-white/10">
        <div className="flex items-center gap-2 text-sm font-semibold text-white">
          <Camera className="w-4 h-4 text-sky-400" /> {control?'扫描桌面授权码':'扫码连接电脑'}
        </div>
        <button aria-label="关闭扫码" onClick={onClose} className="af-btn-ghost p-1.5 text-slate-300">
          <X className="w-5 h-5" />
        </button>
      </div>

      <div className="flex-1 relative flex items-center justify-center overflow-hidden bg-black">
        <video ref={videoRef} playsInline muted className="w-full h-full object-cover" />
        <canvas ref={canvasRef} className="hidden" />

        {/* Frosted viewfinder frame */}
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
          <div className="w-60 h-60 rounded-3xl border-2 border-sky-400/90 shadow-[0_0_0_9999px_rgba(3,7,18,0.58)] relative">
            <span className="absolute -top-0.5 -left-0.5 w-6 h-6 border-t-4 border-l-4 border-sky-300 rounded-tl-2xl" />
            <span className="absolute -top-0.5 -right-0.5 w-6 h-6 border-t-4 border-r-4 border-sky-300 rounded-tr-2xl" />
            <span className="absolute -bottom-0.5 -left-0.5 w-6 h-6 border-b-4 border-l-4 border-sky-300 rounded-bl-2xl" />
            <span className="absolute -bottom-0.5 -right-0.5 w-6 h-6 border-b-4 border-r-4 border-sky-300 rounded-br-2xl" />
          </div>
        </div>
      </div>

      <div className="p-4 bg-[#0b101c]/95 border-t border-white/10 space-y-3 pb-[max(1rem,env(safe-area-inset-bottom))]">
        {camError ? (
          <div className="text-xs text-amber-300 bg-amber-500/10 border border-amber-400/25 rounded-xl px-3 py-2 text-center">
            {camError}
          </div>
        ) : (
          <div className="text-xs text-slate-300 text-center">{status}</div>
        )}
        <input
          ref={fileRef}
          type="file"
          accept="image/*"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0]
            if (f) decodeFromImage(f)
            e.target.value = ''
          }}
        />
        <div className="grid grid-cols-2 gap-2.5">
          <button onClick={() => fileRef.current?.click()} className="af-btn-secondary py-2.5 text-xs justify-center">
            <ImageIcon className="w-4 h-4 text-sky-400" /> 从相册选二维码
          </button>
          <button onClick={onClose} className="af-btn-ghost py-2.5 text-xs justify-center border border-white/10">
            {control?'手动输入配对码':'粘贴连接链接'}
          </button>
        </div>
      </div>
    </div>
  )
}
