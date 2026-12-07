import React, { useEffect, useMemo, useState } from 'react'
import {
  Shield,
  KeyRound,
  Plus,
  Trash2,
  Sparkles,
  Save,
  CheckCircle2,
  Loader2,
  Copy,
  AlertTriangle,
  RefreshCw,
  Power,
  Flame,
  Smartphone,
  Download,
  ExternalLink,
  Search,
  X,
  ShieldCheck,
  Sliders,
} from 'lucide-react'
import { api } from '../api/client'
import { APP_VERSION, RELEASES_PAGE_URL } from '../constants/release'
import type {
  EnvCheckResult,
  GlobalConfig,
  UpdateCheckResult,
  UpdateDownloadProgress,
  VariableItem,
} from '../types'
import { Button } from './ui/button'
import { Badge } from './ui/badge'
import { Switch } from './ui/switch'
import { SimpleSelect } from './ui/select'
import { cn } from '../lib/utils'

export type SettingsSection = 'general' | 'network' | 'vault' | 'ai' | 'updates'

interface Props {
  open: boolean
  initialSection?: SettingsSection
  updateInfo: UpdateCheckResult | null
  onCheckUpdate: (force?: boolean) => Promise<void>
  onClose: () => void
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}

const AI_PRESETS = [
  { label: 'OpenAI (GPT-4o)', base: 'https://api.openai.com/v1', model: 'gpt-4o', vision: 'gpt-4o' },
  { label: 'DeepSeek', base: 'https://api.deepseek.com/v1', model: 'deepseek-chat', vision: 'deepseek-chat' },
  { label: 'Gemini 兼容', base: 'https://generativelanguage.googleapis.com/v1beta/openai', model: 'gemini-2.5-flash', vision: 'gemini-2.5-flash' },
  { label: '本地 Ollama', base: 'http://127.0.0.1:11434/v1', model: 'qwen2.5:14b', vision: 'qwen2.5vl:7b' },
]

const SECTIONS: { id: SettingsSection; label: string; keywords: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { id: 'general', label: '环境与常规', keywords: '环境 自检 开机自启 防火墙 热键 浏览器 cdp 并发', icon: Sliders },
  { id: 'network', label: '手机远程与推送', keywords: '手机 pin 4g 5g 穿透 tunnel token 域名 中继 bark 飞书 钉钉 推送', icon: Smartphone },
  { id: 'vault', label: '变量与加密凭据', keywords: '变量 密钥 secret 密码 加密 fernet', icon: KeyRound },
  { id: 'ai', label: 'AI 大模型引擎', keywords: 'ai 大模型 openai deepseek gemini ollama 视觉 api key', icon: Sparkles },
  { id: 'updates', label: '软件更新与关于', keywords: '更新 升级 版本 下载 关于', icon: Download },
]

function fmtSize(bytes?: number): string {
  if (!bytes || bytes <= 0) return ''
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export const SettingsModal: React.FC<Props> = ({
  open,
  initialSection = 'general',
  updateInfo,
  onCheckUpdate,
  onClose,
  onNotify,
}) => {
  const [section, setSection] = useState<SettingsSection>(initialSection)
  const [query, setQuery] = useState('')

  const [vars, setVars] = useState<VariableItem[]>([])
  const [newKey, setNewKey] = useState('')
  const [newVal, setNewVal] = useState('')
  const [newDesc, setNewDesc] = useState('')
  const [newSecret, setNewSecret] = useState(false)

  const [cfg, setCfg] = useState<GlobalConfig | null>(null)
  const [saving, setSaving] = useState(false)
  const [testingAI, setTestingAI] = useState(false)
  const [envInfo, setEnvInfo] = useState<EnvCheckResult | null>(null)
  const [envLoading, setEnvLoading] = useState(false)

  // Software update live download progress
  const [checkingUpdate, setCheckingUpdate] = useState(false)
  const [prog, setProg] = useState<UpdateDownloadProgress | null>(null)
  const [upgrading, setUpgrading] = useState(false)

  useEffect(() => {
    if (open) setSection(initialSection)
  }, [open, initialSection])

  const loadAll = async () => {
    try {
      const [v, c, env] = await Promise.all([
        api.listVariables(),
        api.getConfig(),
        api.envCheck().catch(() => null),
      ])
      setVars(v)
      setCfg(c)
      if (env) setEnvInfo(env)
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  useEffect(() => {
    if (open) loadAll()
  }, [open])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !upgrading) onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, upgrading, onClose])

  useEffect(() => {
    if (!prog || !['downloading', 'verifying', 'launching'].includes(prog.status)) return
    const timer = setInterval(() => {
      api
        .updateProgress()
        .then((p) => {
          setProg(p)
          if (p.status === 'error' || p.status === 'idle') setUpgrading(false)
        })
        .catch(() => {})
    }, 550)
    return () => clearInterval(timer)
  }, [prog?.status])

  const visibleSections = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return SECTIONS
    return SECTIONS.filter((s) => s.label.toLowerCase().includes(q) || s.keywords.includes(q))
  }, [query])

  if (!open) return null

  const refreshEnv = async () => {
    setEnvLoading(true)
    try {
      setEnvInfo(await api.envCheck())
    } finally {
      setEnvLoading(false)
    }
  }

  const toggleAutostart = async (next: boolean) => {
    try {
      const res = await api.setAutostart(next)
      onNotify(res.enabled ? '已开启开机托盘静默自启' : '已关闭开机自启', 'success')
      await refreshEnv()
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  const allowFirewall = async () => {
    try {
      const res = await api.allowLanFirewall()
      onNotify(res.detail, res.ok ? 'success' : 'warn')
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  const addVar = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!newKey.trim()) return
    try {
      await api.upsertVariable({ key: newKey.trim(), value: newVal, description: newDesc, is_secret: newSecret })
      setNewKey('')
      setNewVal('')
      setNewDesc('')
      await loadAll()
      onNotify(`已保存${newSecret ? '加密凭据' : '全局变量'}：${newKey}`, 'success')
    } catch (err: any) {
      onNotify(err.message, 'error')
    }
  }

  const saveGlobalCfg = async (closeAfter = false) => {
    if (!cfg) {
      if (closeAfter) onClose()
      return
    }
    setSaving(true)
    try {
      const saved = await api.saveConfig(cfg)
      setCfg(saved)
      onNotify('系统设置已保存生效', 'success')
      if (closeAfter) onClose()
    } catch (e: any) {
      onNotify(e.message, 'error')
    } finally {
      setSaving(false)
    }
  }

  const testAI = async () => {
    if (!cfg) return
    await saveGlobalCfg(false)
    setTestingAI(true)
    try {
      const res = await api.testAI()
      if (res.ok) onNotify(`大模型连通成功！返回：${res.reply}`, 'success')
      else onNotify(`连通失败: ${res.error}`, 'error')
    } catch (e: any) {
      onNotify(e.message, 'error')
    } finally {
      setTestingAI(false)
    }
  }

  const startUpgrade = async () => {
    if (!updateInfo?.download_url) return
    setUpgrading(true)
    try {
      const p = await api.startUpdateInstall({
        download_url: updateInfo.download_url,
        filename: updateInfo.filename,
        sha256: updateInfo.sha256,
        auto_launch: true,
      })
      setProg(p)
    } catch (e: any) {
      setProg({
        status: 'error',
        percent: 0,
        downloaded_bytes: 0,
        total_bytes: 0,
        filename: updateInfo.filename || '',
        installer_path: '',
        message: '下载启动失败',
        error: e?.message || '未知错误',
      })
      setUpgrading(false)
    }
  }

  const activeSecMeta = SECTIONS.find((s) => s.id === section) || SECTIONS[0]

  return (
    <div
      className="fixed inset-0 z-50 bg-slate-900/35 backdrop-blur-sm flex items-center justify-center p-4"
      onClick={() => !upgrading && onClose()}
    >
      <div
        className="w-[920px] max-w-[95vw] h-[640px] max-h-[88vh] rounded-2xl border border-[#e4e4e7] bg-white shadow-[0_24px_64px_-12px_rgba(0,0,0,0.2)] flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Main IDEA Split Body */}
        <div className="flex-1 flex min-h-0">
          {/* Left IDEA Category Tree */}
          <aside className="w-56 shrink-0 border-r border-[#e4e4e7] bg-[#fafafa] flex flex-col">
            <div className="p-3 border-b border-[#e4e4e7]">
              <div className="text-[13px] font-semibold text-[#18181b] mb-2 px-1">系统设置</div>
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-[#a1a1aa] absolute left-2.5 top-1/2 -translate-y-1/2" />
                <input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="搜索设置..."
                  className="w-full h-8 pl-8 pr-2.5 rounded-lg border border-[#e4e4e7] bg-white text-xs text-[#18181b] placeholder:text-[#a1a1aa] focus:outline-none focus:border-[#1a73e8]"
                />
              </div>
            </div>

            <nav className="flex-1 overflow-y-auto p-2 space-y-0.5">
              {visibleSections.map((item) => {
                const Icon = item.icon
                const active = section === item.id
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setSection(item.id)}
                    className={cn(
                      'w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-[13px] font-medium transition-colors text-left',
                      active
                        ? 'bg-[#eff6ff] text-[#1d4ed8]'
                        : 'text-[#3f3f46] hover:bg-[#f4f4f5] hover:text-[#18181b]'
                    )}
                  >
                    <Icon className={cn('w-4 h-4 shrink-0', active ? 'text-[#1d4ed8]' : 'text-[#71717a]')} />
                    <span className="truncate flex-1">{item.label}</span>
                    {item.id === 'updates' && updateInfo?.has_update && (
                      <span className="w-2 h-2 rounded-full bg-[#1a73e8] shrink-0" />
                    )}
                  </button>
                )
              })}
            </nav>

            <div className="px-3.5 py-2.5 border-t border-[#e4e4e7] text-[11px] font-mono text-[#71717a] flex items-center justify-between">
              <span>AutoForge v{APP_VERSION}</span>
              <kbd className="af-kbd">Ctrl+,</kbd>
            </div>
          </aside>

          {/* Right Settings Content Pane */}
          <div className="flex-1 flex flex-col min-w-0 bg-white">
            {/* Breadcrumb Header */}
            <div className="h-12 px-6 border-b border-[#f4f4f5] flex items-center justify-between shrink-0">
              <div className="flex items-center gap-2 text-sm">
                <span className="text-[#71717a]">设置</span>
                <span className="text-[#d4d4d8]">/</span>
                <span className="font-semibold text-[#18181b]">{activeSecMeta.label}</span>
              </div>
              {!upgrading && (
                <button
                  type="button"
                  onClick={onClose}
                  className="p-1.5 rounded-lg text-[#71717a] hover:bg-[#f4f4f5] hover:text-[#18181b] transition"
                >
                  <X className="w-4 h-4" />
                </button>
              )}
            </div>

            {/* Scrollable Section Body */}
            <div className="flex-1 overflow-y-auto px-6 py-5 space-y-5">
              {/* SECTION 1: General & Environment */}
              {section === 'general' && (
                <>
                  {envInfo && (
                    <div className="space-y-3">
                      <div className="flex items-center justify-between gap-2">
                        <div>
                          <div className="text-[13.5px] font-semibold text-[#18181b]">本机环境自检与开机自启</div>
                          <div className="text-xs text-[#71717a] mt-0.5">检查本机浏览器、离线 OCR、远程穿透与开机恢复状态</div>
                        </div>
                        <div className="flex items-center gap-1.5">
                          <Button variant="outline" size="xs" onClick={allowFirewall}>
                            <Flame className="w-3.5 h-3.5 text-[#d97706]" /> 放行局域网端口
                          </Button>
                          <Button variant="ghost" size="xs" onClick={refreshEnv} disabled={envLoading}>
                            <RefreshCw className={cn('w-3.5 h-3.5', envLoading && 'animate-spin')} /> 刷新
                          </Button>
                        </div>
                      </div>

                      <div className="p-3.5 rounded-xl bg-[#fafafa] border border-[#e4e4e7] flex items-center justify-between gap-3">
                        <div className="flex items-center gap-2.5">
                          <Power className={cn('w-4 h-4', envInfo.autostart_enabled ? 'text-[#16a34a]' : 'text-[#71717a]')} />
                          <div>
                            <div className="text-xs font-medium text-[#18181b]">开机静默托盘自启</div>
                            <div className="text-[11px] text-[#71717a]">重启电脑后自动在托盘恢复定时任务与远程连接</div>
                          </div>
                        </div>
                        <Switch checked={!!envInfo.autostart_enabled} onCheckedChange={toggleAutostart} />
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                        {envInfo.checks.map((c) => (
                          <div
                            key={c.key}
                            className={cn(
                              'rounded-xl border px-3 py-2.5 text-xs flex items-start gap-2.5',
                              c.ok ? 'bg-[#f0fdf4]/70 border-[#bbf7d0]' : 'bg-[#fffbeb] border-[#fde68a]'
                            )}
                          >
                            {c.ok ? (
                              <CheckCircle2 className="w-4 h-4 text-[#16a34a] shrink-0 mt-0.5" />
                            ) : (
                              <AlertTriangle className="w-4 h-4 text-[#d97706] shrink-0 mt-0.5" />
                            )}
                            <div className="min-w-0">
                              <div className="font-medium text-[#18181b]">{c.label}</div>
                              <div className="text-[11px] text-[#52525b] mt-0.5 leading-snug">{c.detail}</div>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {cfg && (
                    <div className="pt-4 border-t border-[#f4f4f5] space-y-3.5">
                      <div className="text-[13.5px] font-semibold text-[#18181b]">执行引擎常规参数</div>
                      <div className="grid grid-cols-2 gap-3">
                        <div>
                          <label className="af-label">全局紧急停止热键</label>
                          <input
                            className="af-input font-mono text-xs"
                            value={cfg.emergency_stop_hotkey}
                            onChange={(e) => setCfg({ ...cfg, emergency_stop_hotkey: e.target.value })}
                          />
                        </div>
                        <div>
                          <label className="af-label">最大后台安全并发任务数</label>
                          <input
                            type="number"
                            min={1}
                            max={16}
                            className="af-input font-mono text-xs"
                            value={cfg.max_background_workers ?? 4}
                            onChange={(e) => setCfg({ ...cfg, max_background_workers: Number(e.target.value) })}
                          />
                        </div>
                      </div>
                      <div>
                        <label className="af-label">默认浏览器 CDP 调试地址</label>
                        <input
                          className="af-input font-mono text-xs"
                          value={cfg.default_cdp_url}
                          onChange={(e) => setCfg({ ...cfg, default_cdp_url: e.target.value })}
                        />
                      </div>
                    </div>
                  )}
                </>
              )}

              {/* SECTION 2: Mobile Network & Push */}
              {section === 'network' && cfg && (
                <div className="space-y-4">
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="af-label">本机友好名称（显示在手机端）</label>
                      <input
                        className="af-input text-xs"
                        value={cfg.device_name || ''}
                        onChange={(e) => setCfg({ ...cfg, device_name: e.target.value })}
                        placeholder="如：办公室主力机"
                      />
                    </div>
                    <div>
                      <label className="af-label">手机访问口令 PIN（留空免密）</label>
                      <input
                        className="af-input font-mono text-xs"
                        value={cfg.mobile_pin || ''}
                        onChange={(e) => setCfg({ ...cfg, mobile_pin: e.target.value })}
                        placeholder="6 位数字口令"
                      />
                    </div>
                  </div>

                  <div className="p-3.5 rounded-xl bg-[#fafafa] border border-[#e4e4e7] flex items-center justify-between gap-3">
                    <div>
                      <div className="text-xs font-medium text-[#18181b]">重启电脑自动恢复 4G/5G 公网穿透</div>
                      <div className="text-[11px] text-[#71717a] mt-0.5">开启后断网/休眠唤醒也会在后台自动重连守护</div>
                    </div>
                    <Switch
                      checked={Boolean(cfg.auto_start_tunnel)}
                      onCheckedChange={(v) => setCfg({ ...cfg, auto_start_tunnel: v })}
                    />
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="af-label">固定公网域名（可选）</label>
                      <input
                        className="af-input font-mono text-xs"
                        value={cfg.public_base_url || ''}
                        onChange={(e) => setCfg({ ...cfg, public_base_url: e.target.value })}
                        placeholder="https://bot.yourdomain.com"
                      />
                    </div>
                    <div>
                      <label className="af-label">Cloudflare 固定隧道 Token（选填）</label>
                      <input
                        type="password"
                        className="af-input font-mono text-xs"
                        value={cfg.cloudflare_tunnel_token || ''}
                        onChange={(e) => setCfg({ ...cfg, cloudflare_tunnel_token: e.target.value })}
                        placeholder="eyJhIjoi..."
                      />
                    </div>
                  </div>

                  <div className="pt-3 border-t border-[#f4f4f5] space-y-3">
                    <div className="text-xs font-semibold text-[#18181b]">审批强提醒推送通道</div>
                    <div className="grid grid-cols-3 gap-2.5">
                      <div>
                        <label className="af-label">通道类型</label>
                        <SimpleSelect
                          className="h-9 text-xs"
                          value={cfg.notify_webhook_type || 'generic'}
                          onValueChange={(v) => setCfg({ ...cfg, notify_webhook_type: v as any })}
                          options={[
                            { value: 'bark', label: 'iOS Bark' },
                            { value: 'feishu', label: '飞书机器人' },
                            { value: 'dingtalk', label: '钉钉机器人' },
                            { value: 'wecom', label: '企业微信' },
                            { value: 'ntfy', label: 'ntfy.sh' },
                            { value: 'generic', label: '通用 Webhook' },
                          ]}
                        />
                      </div>
                      <div className="col-span-2">
                        <label className="af-label">推送地址 URL</label>
                        <input
                          className="af-input font-mono text-xs"
                          value={cfg.notify_webhook_url || ''}
                          onChange={(e) => setCfg({ ...cfg, notify_webhook_url: e.target.value })}
                          placeholder="https://api.day.app/你的Key/"
                        />
                      </div>
                    </div>
                  </div>

                  <div className="pt-3 border-t border-[#f4f4f5] space-y-2.5">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold text-[#18181b]">云端中继服务（Cloud Relay · 可选）</span>
                      {cfg.device_id && <Badge variant="outline" className="font-mono">设备码 {cfg.device_id}</Badge>}
                    </div>
                    <div className="grid grid-cols-2 gap-2.5">
                      <input
                        className="af-input font-mono text-xs"
                        value={cfg.cloud_relay_url || ''}
                        onChange={(e) => setCfg({ ...cfg, cloud_relay_url: e.target.value })}
                        placeholder="wss://relay.yourdomain.com/ws/device"
                      />
                      <input
                        type="password"
                        className="af-input font-mono text-xs"
                        value={cfg.cloud_relay_secret || ''}
                        onChange={(e) => setCfg({ ...cfg, cloud_relay_secret: e.target.value })}
                        placeholder="中继密钥（选填）"
                      />
                    </div>
                  </div>
                </div>
              )}

              {/* SECTION 3: Vault Variables & Secrets */}
              {section === 'vault' && (
                <div className="space-y-4">
                  <p className="text-xs text-[#52525b] leading-relaxed">
                    普通变量在步骤中用 <code className="px-1.5 py-0.5 rounded bg-[#eff6ff] text-[#1d4ed8] font-mono">{'{{变量名}}'}</code> 引用；加密凭据使用 Fernet 加密存储，通过{' '}
                    <code className="px-1.5 py-0.5 rounded bg-[#f0fdf4] text-[#15803d] font-mono">{'{{secret.密钥名}}'}</code> 安全读取。
                  </p>

                  <form onSubmit={addVar} className="space-y-2.5 p-3.5 rounded-xl bg-[#fafafa] border border-[#e4e4e7]">
                    <div className="grid grid-cols-2 gap-2">
                      <input
                        className="af-input font-mono text-xs"
                        placeholder="Key（如 erp_password）"
                        value={newKey}
                        onChange={(e) => setNewKey(e.target.value)}
                        required
                      />
                      <input
                        type={newSecret ? 'password' : 'text'}
                        className="af-input font-mono text-xs"
                        placeholder="值 Value"
                        value={newVal}
                        onChange={(e) => setNewVal(e.target.value)}
                        required
                      />
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <input
                        className="af-input text-xs flex-1"
                        placeholder="备注说明（选填）"
                        value={newDesc}
                        onChange={(e) => setNewDesc(e.target.value)}
                      />
                      <label className="flex items-center gap-2 text-xs text-[#15803d] shrink-0 cursor-pointer px-1">
                        <Switch checked={newSecret} onCheckedChange={setNewSecret} /> 加密存储
                      </label>
                      <Button type="submit" variant="brand" size="sm">
                        <Plus className="w-3.5 h-3.5" /> 添加
                      </Button>
                    </div>
                  </form>

                  <div className="space-y-1.5">
                    {vars.length === 0 ? (
                      <div className="text-xs text-[#a1a1aa] text-center py-8 border border-dashed border-[#e4e4e7] rounded-xl">
                        暂无全局变量或加密凭据
                      </div>
                    ) : (
                      vars.map((v) => {
                        const refExpr = v.is_secret ? `{{secret.${v.key}}}` : `{{${v.key}}}`
                        return (
                          <div
                            key={v.key}
                            className="p-2.5 rounded-xl bg-[#fafafa] border border-[#e4e4e7] flex items-center justify-between gap-3 text-xs"
                          >
                            <div className="min-w-0">
                              <div className="flex items-center gap-1.5">
                                {v.is_secret && <KeyRound className="w-3.5 h-3.5 text-[#16a34a] shrink-0" />}
                                <span className="font-mono font-semibold text-[#1d4ed8]">
                                  {v.is_secret ? `secret.${v.key}` : v.key}
                                </span>
                                <span className="font-mono text-[#52525b] truncate">= {String(v.value)}</span>
                              </div>
                              {v.description && <div className="text-[11px] text-[#71717a] mt-0.5">{v.description}</div>}
                            </div>
                            <div className="flex items-center gap-1 shrink-0">
                              <Button
                                variant="ghost"
                                size="xs"
                                onClick={() => {
                                  navigator.clipboard.writeText(refExpr)
                                  onNotify(`已复制引用 ${refExpr}`, 'success')
                                }}
                              >
                                <Copy className="w-3 h-3" /> 复制引用
                              </Button>
                              <button
                                onClick={async () => {
                                  await api.deleteVariable(v.key)
                                  await loadAll()
                                }}
                                className="p-1.5 rounded-md text-[#71717a] hover:text-[#dc2626] hover:bg-[#fef2f2]"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          </div>
                        )
                      })
                    )}
                  </div>
                </div>
              )}

              {/* SECTION 4: AI Engine */}
              {section === 'ai' && cfg && (
                <div className="space-y-4">
                  <div className="flex items-center justify-between">
                    <p className="text-xs text-[#52525b]">支持 OpenAI / DeepSeek / Gemini / 本地 Ollama 等兼容协议</p>
                    <Button variant="outline" size="xs" onClick={testAI} disabled={testingAI}>
                      {testingAI ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5 text-[#16a34a]" />}
                      测试连通性
                    </Button>
                  </div>

                  <div className="flex flex-wrap gap-1.5">
                    {AI_PRESETS.map((p) => (
                      <button
                        key={p.label}
                        type="button"
                        onClick={() => setCfg({ ...cfg, ai_base_url: p.base, ai_model: p.model, ai_vision_model: p.vision })}
                        className="px-3 py-1 rounded-full border border-[#e4e4e7] bg-[#fafafa] hover:bg-[#eff6ff] hover:border-[#bfdbfe] hover:text-[#1d4ed8] text-xs text-[#3f3f46] transition"
                      >
                        {p.label}
                      </button>
                    ))}
                  </div>

                  <div className="space-y-3">
                    <div>
                      <label className="af-label">API Base URL</label>
                      <input
                        className="af-input font-mono text-xs"
                        value={cfg.ai_base_url}
                        onChange={(e) => setCfg({ ...cfg, ai_base_url: e.target.value })}
                      />
                    </div>
                    <div>
                      <label className="af-label">API Key（本地加密存储）</label>
                      <input
                        type="password"
                        className="af-input font-mono text-xs"
                        value={cfg.ai_api_key}
                        onChange={(e) => setCfg({ ...cfg, ai_api_key: e.target.value })}
                        placeholder="sk-..."
                      />
                    </div>
                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <label className="af-label">文本推理模型</label>
                        <input
                          className="af-input font-mono text-xs"
                          value={cfg.ai_model}
                          onChange={(e) => setCfg({ ...cfg, ai_model: e.target.value })}
                        />
                      </div>
                      <div>
                        <label className="af-label">多模态视觉模型</label>
                        <input
                          className="af-input font-mono text-xs"
                          value={cfg.ai_vision_model}
                          onChange={(e) => setCfg({ ...cfg, ai_vision_model: e.target.value })}
                        />
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {/* SECTION 5: Software Updates & About (moved cleanly out of top bar!) */}
              {section === 'updates' && (
                <div className="space-y-4">
                  <div className="p-4 rounded-xl bg-[#fafafa] border border-[#e4e4e7] flex items-center justify-between gap-3">
                    <div className="space-y-1">
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-semibold text-[#18181b]">AutoForge Studio</span>
                        <Badge variant="blue" className="font-mono">v{updateInfo?.current_version || APP_VERSION}</Badge>
                        {updateInfo?.has_update ? (
                          <Badge variant="emerald">发现新版 v{updateInfo.latest_version}</Badge>
                        ) : (
                          <Badge variant="outline">已是最新</Badge>
                        )}
                      </div>
                      <div className="text-xs text-[#71717a]">
                        桌面与网页自动化数字员工工作台 · 支持 Windows 一键增量覆盖升级
                      </div>
                    </div>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={checkingUpdate || upgrading}
                      onClick={async () => {
                        setCheckingUpdate(true)
                        try {
                          await onCheckUpdate(true)
                        } finally {
                          setCheckingUpdate(false)
                        }
                      }}
                    >
                      <RefreshCw className={cn('w-3.5 h-3.5', checkingUpdate && 'animate-spin')} />
                      {checkingUpdate ? '检测中...' : '检查更新'}
                    </Button>
                  </div>

                  {updateInfo?.has_update && (
                    <div className="p-4 rounded-xl border border-[#bfdbfe] bg-[#eff6ff]/50 space-y-3">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-semibold text-[#1d4ed8]">
                          新版本 v{updateInfo.latest_version} 更新内容
                          {updateInfo.size_bytes ? ` · ${fmtSize(updateInfo.size_bytes)}` : ''}
                        </span>
                        {updateInfo.download_url && (
                          <Button variant="brand" size="sm" disabled={upgrading} onClick={startUpgrade}>
                            <Download className="w-3.5 h-3.5" />
                            {upgrading ? '升级处理中...' : '一键下载并安装升级'}
                          </Button>
                        )}
                      </div>
                      <pre className="text-xs text-[#27272a] whitespace-pre-wrap font-sans leading-relaxed bg-white p-3 rounded-lg border border-[#e4e4e7] max-h-40 overflow-y-auto m-0">
                        {updateInfo.release_notes?.trim() || '包含录制能力优化、稳定性改进与问题修复。'}
                      </pre>
                    </div>
                  )}

                  {prog && prog.status !== 'idle' && (
                    <div className="rounded-xl bg-[#fafafa] border border-[#e4e4e7] p-3.5 space-y-2">
                      <div className="flex items-center justify-between text-xs">
                        <span className={prog.status === 'error' ? 'text-[#dc2626]' : 'text-[#1d4ed8]'}>
                          {prog.message || prog.status}
                        </span>
                        <span className="font-mono text-[#71717a] tabular-nums">{prog.percent}%</span>
                      </div>
                      <div className="h-1.5 rounded-full bg-[#e4e4e7] overflow-hidden">
                        <div
                          className={cn('h-full transition-all duration-300', prog.status === 'error' ? 'bg-[#dc2626]' : 'bg-[#1a73e8]')}
                          style={{ width: `${Math.max(4, Math.min(100, prog.percent || 0))}%` }}
                        />
                      </div>
                      {prog.error && <div className="text-[11px] text-[#dc2626]">{prog.error}</div>}
                    </div>
                  )}

                  <div className="flex items-start gap-2.5 rounded-xl bg-[#f0fdf4] border border-[#bbf7d0] px-3.5 py-2.5 text-xs text-[#15803d]">
                    <ShieldCheck className="w-4 h-4 text-[#16a34a] shrink-0 mt-0.5" />
                    <div>
                      你的全部流程、数据池与加密凭据独立存放在数据目录（<span className="font-mono">{updateInfo?.data_dir || '本地 data 目录'}</span>），升级覆盖安装不会丢失任何数据。
                    </div>
                  </div>

                  <div className="flex items-center gap-3 text-xs pt-1">
                    <a
                      href={updateInfo?.release_page || RELEASES_PAGE_URL}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-[#1d4ed8] hover:underline"
                    >
                      <ExternalLink className="w-3.5 h-3.5" /> 前往 GitHub Releases 手动下载
                    </a>
                    <a
                      href="https://autoforge-studio-website.vercel.app"
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-[#52525b] hover:text-[#18181b] hover:underline"
                    >
                      <ExternalLink className="w-3.5 h-3.5" /> 访问官方网站
                    </a>
                  </div>
                </div>
              )}
            </div>

            {/* IDEA-style Modal Footer */}
            <div className="px-6 py-3 border-t border-[#e4e4e7] bg-[#fafafa] flex items-center justify-between gap-2 shrink-0">
              <span className="text-[11px] text-[#71717a]">提示：按 ESC 关闭，任意页面按 Ctrl+, 可随时唤起设置</span>
              <div className="flex items-center gap-2">
                <Button variant="outline" size="sm" onClick={onClose} disabled={upgrading}>
                  关闭
                </Button>
                {section !== 'updates' && section !== 'vault' && (
                  <Button variant="brand" size="sm" onClick={() => saveGlobalCfg(true)} disabled={saving}>
                    {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
                    保存并生效
                  </Button>
                )}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
