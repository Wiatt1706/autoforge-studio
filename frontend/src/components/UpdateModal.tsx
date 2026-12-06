import React, { useEffect, useState } from 'react'
import { Download, ExternalLink, RefreshCw, ShieldCheck, Sparkles, X, CheckCircle2, AlertTriangle } from 'lucide-react'
import { api } from '../api/client'
import type { UpdateCheckResult, UpdateDownloadProgress } from '../types'
import { dismissVersion } from '../utils/appUpdater'

interface Props {
  info: UpdateCheckResult
  onClose: () => void
  onRecheck: () => Promise<void>
}

function fmtSize(bytes?: number): string {
  if (!bytes || bytes <= 0) return ''
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export const UpdateModal: React.FC<Props> = ({ info, onClose, onRecheck }) => {
  const [prog, setProg] = useState<UpdateDownloadProgress | null>(null)
  const [busy, setBusy] = useState(false)
  const [rechecking, setRechecking] = useState(false)

  useEffect(() => {
    if (!prog || !['downloading', 'verifying', 'launching'].includes(prog.status)) return
    const timer = setInterval(() => {
      api
        .updateProgress()
        .then((p) => {
          setProg(p)
          if (p.status === 'error' || p.status === 'idle') setBusy(false)
        })
        .catch(() => {})
    }, 550)
    return () => clearInterval(timer)
  }, [prog?.status])

  const startUpgrade = async () => {
    if (!info.download_url) return
    setBusy(true)
    try {
      const p = await api.startUpdateInstall({
        download_url: info.download_url,
        filename: info.filename,
        sha256: info.sha256,
        auto_launch: true,
      })
      setProg(p)
    } catch (e: any) {
      setProg({
        status: 'error',
        percent: 0,
        downloaded_bytes: 0,
        total_bytes: 0,
        filename: info.filename || '',
        installer_path: '',
        message: '下载启动失败',
        error: e?.message || '未知错误',
      })
      setBusy(false)
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 bg-black/65 backdrop-blur-md flex items-center justify-center p-4"
      onClick={() => !busy && onClose()}
    >
      <div
        className="w-full max-w-lg rounded-2xl border border-white/[0.12] bg-[#0e1422]/95 backdrop-blur-2xl shadow-glass overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="px-5 py-4 border-b border-white/[0.08] flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-sky-500/15 border border-sky-400/25 flex items-center justify-center">
              <Sparkles className="w-4 h-4 text-sky-400" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-slate-100">
                {info.has_update ? `发现新版本 v${info.latest_version}` : '软件版本与自动更新'}
              </h3>
              <p className="text-[11px] font-mono text-slate-400">
                当前版本 v{info.current_version}
                {info.has_update ? ` → 最新版本 v${info.latest_version}` : ' · 已是最新'}
                {info.size_bytes ? ` · ${fmtSize(info.size_bytes)}` : ''}
              </p>
            </div>
          </div>
          {!busy && (
            <button onClick={onClose} className="af-btn-ghost p-1.5" title="关闭">
              <X className="w-4 h-4" />
            </button>
          )}
        </div>

        {/* Body */}
        <div className="p-5 space-y-4">
          {info.has_update ? (
            <>
              <div className="rounded-xl bg-white/[0.03] border border-white/[0.08] p-3.5 max-h-52 overflow-y-auto">
                <div className="text-[11px] font-medium text-slate-400 mb-1.5">更新内容</div>
                <pre className="text-xs text-slate-200 whitespace-pre-wrap font-sans leading-relaxed m-0">
                  {info.release_notes?.trim() || '包含录制能力优化、稳定性改进与问题修复。'}
                </pre>
              </div>

              <div className="flex items-start gap-2.5 rounded-xl bg-emerald-500/[0.07] border border-emerald-400/20 px-3.5 py-2.5 text-[11.5px] text-emerald-200/90">
                <ShieldCheck className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
                <div>
                  你的所有流程、数据池与加密凭据保存在独立数据目录（<span className="font-mono text-emerald-300/90">{info.data_dir}</span>），一键升级覆盖安装包<strong>不会丢失任何历史数据</strong>。
                </div>
              </div>
            </>
          ) : (
            <div className="rounded-xl bg-white/[0.03] border border-white/[0.08] p-4 flex items-center gap-3">
              <CheckCircle2 className="w-5 h-5 text-emerald-400 shrink-0" />
              <div className="text-xs text-slate-300 space-y-1">
                <div className="font-medium text-slate-100">当前已是最新版本 v{info.current_version}</div>
                <div className="text-slate-400 text-[11px]">
                  {info.error || `自动更新源：github.com/${info.repo}`}
                </div>
              </div>
            </div>
          )}

          {/* Live Download & Verify Progress */}
          {prog && prog.status !== 'idle' && (
            <div className="rounded-xl bg-[#090d16] border border-white/[0.08] p-3.5 space-y-2">
              <div className="flex items-center justify-between text-xs">
                <span className={prog.status === 'error' ? 'text-rose-400' : 'text-sky-300'}>
                  {prog.message || (prog.status === 'downloading' ? '正在下载...' : prog.status)}
                </span>
                <span className="font-mono text-slate-400 tabular-nums">{prog.percent}%</span>
              </div>
              <div className="h-1.5 rounded-full bg-white/[0.07] overflow-hidden">
                <div
                  className={`h-full transition-all duration-300 ${
                    prog.status === 'error'
                      ? 'bg-rose-500'
                      : prog.status === 'launching'
                      ? 'bg-emerald-400'
                      : 'bg-sky-400'
                  }`}
                  style={{ width: `${Math.max(4, prog.percent)}%` }}
                />
              </div>
              {prog.error && (
                <div className="flex items-center gap-1.5 text-[11px] text-rose-300 pt-1">
                  <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                  <span>{prog.error}</span>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="px-5 py-3.5 border-t border-white/[0.08] bg-white/[0.015] flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            {info.has_update && !busy && (
              <button
                onClick={() => {
                  dismissVersion(info.latest_version)
                  onClose()
                }}
                className="af-btn-ghost text-xs text-slate-400"
              >
                跳过此版本
              </button>
            )}
            <button
              disabled={rechecking || busy}
              onClick={async () => {
                setRechecking(true)
                try {
                  await onRecheck()
                } finally {
                  setRechecking(false)
                }
              }}
              className="af-btn-ghost text-xs"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${rechecking ? 'animate-spin' : ''}`} /> 重新检查
            </button>
          </div>

          <div className="flex items-center gap-2">
            {(info.download_url || info.release_page) && (
              <a
                href={info.download_url || info.release_page}
                target="_blank"
                rel="noreferrer"
                className="af-btn-secondary text-xs"
              >
                <ExternalLink className="w-3.5 h-3.5" /> 浏览器下载
              </a>
            )}
            {info.has_update && info.download_url && (
              <button disabled={busy} onClick={startUpgrade} className="af-btn-primary text-xs">
                <Download className="w-3.5 h-3.5" /> {busy ? '下载更新中...' : '立即下载并升级'}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
