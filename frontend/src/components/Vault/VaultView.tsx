import React, { useEffect, useState } from 'react'
import { Shield, KeyRound, Plus, Trash2, Sparkles, Save, CheckCircle2, Loader2, Sliders, Copy, AlertTriangle, RefreshCw, Power, Flame } from 'lucide-react'
import { api } from '../../api/client'
import type { EnvCheckResult, GlobalConfig, VariableItem } from '../../types'
import { SimpleSelect } from '../ui/select'

interface Props {
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}

const AI_PRESETS = [
  { label: 'OpenAI (GPT-4o)', base: 'https://api.openai.com/v1', model: 'gpt-4o', vision: 'gpt-4o' },
  { label: 'DeepSeek', base: 'https://api.deepseek.com/v1', model: 'deepseek-chat', vision: 'deepseek-chat' },
  { label: 'Gemini OpenAI 兼容', base: 'https://generativelanguage.googleapis.com/v1beta/openai', model: 'gemini-2.5-flash', vision: 'gemini-2.5-flash' },
  { label: '本地 Ollama', base: 'http://127.0.0.1:11434/v1', model: 'qwen2.5:14b', vision: 'qwen2.5vl:7b' },
]

export const VaultView: React.FC<Props> = ({ onNotify }) => {
  const [vars, setVars] = useState<VariableItem[]>([])
  const [newKey, setNewKey] = useState('')
  const [newVal, setNewVal] = useState('')
  const [newDesc, setNewDesc] = useState('')
  const [newSecret, setNewSecret] = useState(false)

  const [cfg, setCfg] = useState<GlobalConfig | null>(null)
  const [testingAI, setTestingAI] = useState(false)
  const [envInfo, setEnvInfo] = useState<EnvCheckResult | null>(null)
  const [envLoading, setEnvLoading] = useState(false)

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
      onNotify(res.enabled ? '已开启开机托盘静默自启（重启后自动恢复定时与远程网络）' : '已关闭开机自启', 'success')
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

  useEffect(() => {
    loadAll()
  }, [])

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

  const saveGlobalCfg = async () => {
    if (!cfg) return
    try {
      const saved = await api.saveConfig(cfg)
      setCfg(saved)
      onNotify('全局配置与数字员工 AI 底座已保存！', 'success')
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  const testAI = async () => {
    if (!cfg) return
    await saveGlobalCfg()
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

  return (
    <div className="h-full overflow-y-auto p-6 space-y-6">
      {/* System Environment Self-Check, Boot Persistence & Firewall Controls */}
      {envInfo && (
        <div className="af-card p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="text-sm font-semibold text-white flex items-center gap-2">
                <Shield className="w-4 h-4 text-sky-400" /> 本机运行环境自检、开机自启与网络稳定性
                <span className="text-[11px] font-mono text-slate-400">v{envInfo.version}</span>
              </div>
              <div className="text-[11px] text-slate-400 mt-0.5">
                确保任意新装 Windows 电脑零额外依赖开箱即用，重启电脑后自动恢复后台与远程穿透。
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                onClick={() => toggleAutostart(!envInfo.autostart_enabled)}
                className={`af-btn-secondary text-xs py-1.5 px-3 ${
                  envInfo.autostart_enabled ? 'border-emerald-400/40 text-emerald-300 bg-emerald-500/10' : ''
                }`}
              >
                <Power className="w-3.5 h-3.5" /> {envInfo.autostart_enabled ? '开机自启：已开启' : '开启开机托盘自启'}
              </button>
              <button onClick={allowFirewall} className="af-btn-secondary text-xs py-1.5 px-3" title="放行局域网手机连接所需的 18765 端口">
                <Flame className="w-3.5 h-3.5 text-amber-400" /> 放行局域网端口
              </button>
              <button onClick={refreshEnv} disabled={envLoading} className="af-btn-ghost text-xs py-1.5 px-2.5">
                <RefreshCw className={`w-3.5 h-3.5 ${envLoading ? 'animate-spin' : ''}`} /> 刷新体检
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
            {envInfo.checks.map((c) => (
              <div
                key={c.key}
                className={`rounded-xl border px-3 py-2.5 text-xs flex items-start gap-2.5 ${
                  c.ok
                    ? 'bg-emerald-500/[0.05] border-emerald-500/20'
                    : 'bg-amber-500/[0.06] border-amber-500/25'
                }`}
              >
                {c.ok ? (
                  <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
                ) : (
                  <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
                )}
                <div className="min-w-0">
                  <div className="font-medium text-slate-100">{c.label}</div>
                  <div className="text-[11px] text-slate-400 mt-0.5 leading-snug">{c.detail}</div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Global Variables & Encrypted Secrets Vault */}
        <div className="lg:col-span-6 space-y-4">
          <div className="af-card p-5 space-y-4">
            <div className="flex items-center gap-2 text-base font-semibold text-white">
              <Shield className="w-5 h-5 text-emerald-400" /> 全局变量与本地加密凭据库
            </div>
            <p className="text-xs text-slate-400">
              普通变量可在任意步骤用 <code className="text-cyan-300">{'{{变量名}}'}</code> 引用；敏感凭据使用 Fernet 对称加密落盘，通过{' '}
              <code className="text-emerald-300">{'{{secret.密钥名}}'}</code> 或 <code className="text-emerald-300">ctx.secrets['密钥名']</code> 安全读取。
            </p>

            <form onSubmit={addVar} className="space-y-2.5 p-3.5 rounded-xl bg-obsidian-950/70 border border-slate-800">
              <div className="grid grid-cols-2 gap-2">
                <input className="af-input font-mono text-xs" placeholder="变量/凭据 Key（如 erp_password）" value={newKey} onChange={(e) => setNewKey(e.target.value)} required />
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
                <input className="af-input text-xs flex-1" placeholder="备注说明（可选）" value={newDesc} onChange={(e) => setNewDesc(e.target.value)} />
                <label className="flex items-center gap-1.5 text-xs text-emerald-300 shrink-0 cursor-pointer">
                  <input type="checkbox" checked={newSecret} onChange={(e) => setNewSecret(e.target.checked)} /> 加密存储
                </label>
                <button type="submit" className="af-btn-primary text-xs py-1.5 px-3 shrink-0">
                  <Plus className="w-3.5 h-3.5" /> 添加
                </button>
              </div>
            </form>

            <div className="space-y-1.5 max-h-96 overflow-y-auto">
              {vars.length === 0 ? (
                <div className="text-xs text-slate-500 text-center py-6">暂无全局变量或凭据</div>
              ) : (
                vars.map((v) => {
                  const refExpr = v.is_secret ? `{{secret.${v.key}}}` : `{{${v.key}}}`
                  return (
                  <div key={v.key} className="af-subcard p-2.5 flex items-center justify-between gap-3 text-xs">
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        {v.is_secret && <KeyRound className="w-3.5 h-3.5 text-emerald-400 shrink-0" />}
                        <span className="font-mono font-semibold text-sky-300">{v.is_secret ? `secret.${v.key}` : v.key}</span>
                        <span className="font-mono text-slate-400 truncate">= {String(v.value)}</span>
                      </div>
                      {v.description && <div className="text-[11px] text-slate-500 mt-0.5">{v.description}</div>}
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      <button
                        onClick={() => {
                          navigator.clipboard.writeText(refExpr)
                          onNotify(`已复制引用模板 ${refExpr}`, 'success')
                        }}
                        className="af-btn-ghost py-1 px-2 text-[11px]"
                        title={`复制 ${refExpr}`}
                      >
                        <Copy className="w-3 h-3" /> 引用
                      </button>
                      <button
                        onClick={async () => {
                          await api.deleteVariable(v.key)
                          await loadAll()
                        }}
                        className="af-btn-ghost p-1.5 hover:text-rose-400"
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
        </div>

        {/* AI Digital Employee Base & Global Engine Settings */}
        <div className="lg:col-span-6 space-y-5">
          {cfg && (
            <>
              <div className="af-card p-5 space-y-4">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 text-base font-semibold text-white">
                    <Sparkles className="w-5 h-5 text-violet-400" /> AI 数字员工大脑与视觉识图接口
                  </div>
                  <button onClick={testAI} disabled={testingAI} className="af-btn-secondary text-xs border-violet-500/40 text-violet-300">
                    {testingAI ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5" />} 测试连通性
                  </button>
                </div>
                <p className="text-xs text-slate-400">
                  支持任意 OpenAI 兼容协议（OpenAI / DeepSeek / Gemini / 阿里百炼 / 本地 Ollama），为「AI 决策节点」「AI 视觉识图定位」及脚本 <code className="text-violet-300">ctx.ai</code> 赋能。
                </p>

                <div className="flex flex-wrap gap-1.5">
                  {AI_PRESETS.map((p) => (
                    <button
                      key={p.label}
                      type="button"
                      onClick={() => setCfg({ ...cfg, ai_base_url: p.base, ai_model: p.model, ai_vision_model: p.vision })}
                      className="px-2.5 py-1 text-[11px] rounded-lg bg-slate-800 hover:bg-slate-700 text-violet-300"
                    >
                      {p.label}
                    </button>
                  ))}
                </div>

                <div className="space-y-3">
                  <div>
                    <label className="af-label">API Base URL</label>
                    <input className="af-input font-mono text-xs" value={cfg.ai_base_url} onChange={(e) => setCfg({ ...cfg, ai_base_url: e.target.value })} />
                  </div>
                  <div>
                    <label className="af-label">API Key（本地加密存储）</label>
                    <input type="password" className="af-input font-mono text-xs" value={cfg.ai_api_key} onChange={(e) => setCfg({ ...cfg, ai_api_key: e.target.value })} placeholder="sk-..." />
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="af-label">文本推理模型</label>
                      <input className="af-input font-mono text-xs" value={cfg.ai_model} onChange={(e) => setCfg({ ...cfg, ai_model: e.target.value })} />
                    </div>
                    <div>
                      <label className="af-label">多模态视觉模型</label>
                      <input className="af-input font-mono text-xs" value={cfg.ai_vision_model} onChange={(e) => setCfg({ ...cfg, ai_vision_model: e.target.value })} />
                    </div>
                  </div>
                </div>
              </div>

              <div className="af-card p-5 space-y-4">
                <div className="flex items-center gap-2 text-base font-semibold text-white">
                  <Sliders className="w-5 h-5 text-cyan-400" /> 手机客户端安全口令、推送通知与全局热键
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="af-label">全局紧急停止热键</label>
                    <input className="af-input font-mono" value={cfg.emergency_stop_hotkey} onChange={(e) => setCfg({ ...cfg, emergency_stop_hotkey: e.target.value })} />
                  </div>
                  <div>
                    <label className="af-label">手机局域网访问口令 PIN（留空免密）</label>
                    <input className="af-input font-mono" value={cfg.mobile_pin || ''} onChange={(e) => setCfg({ ...cfg, mobile_pin: e.target.value })} placeholder="例如 8866（本机免密，手机需验证）" />
                  </div>
                </div>
                <div className="grid grid-cols-3 gap-2">
                  <div>
                    <label className="af-label">审批手机推送通道</label>
                    <SimpleSelect
                      className="text-xs"
                      value={cfg.notify_webhook_type || 'generic'}
                      onValueChange={(v) => setCfg({ ...cfg, notify_webhook_type: v as any })}
                      options={[
                        { value: 'bark', label: 'iOS Bark 强提醒' },
                        { value: 'feishu', label: '飞书机器人' },
                        { value: 'dingtalk', label: '钉钉机器人' },
                        { value: 'wecom', label: '企业微信机器人' },
                        { value: 'ntfy', label: 'ntfy.sh' },
                        { value: 'generic', label: '通用 Webhook JSON' },
                      ]}
                    />
                  </div>
                  <div className="col-span-2">
                    <label className="af-label">推送通知 URL（遇验证码审批自动响铃推送手机）</label>
                    <input className="af-input font-mono text-xs" value={cfg.notify_webhook_url || ''} onChange={(e) => setCfg({ ...cfg, notify_webhook_url: e.target.value })} placeholder="https://api.day.app/你的Key/ 或 飞书Webhook" />
                  </div>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <div>
                    <label className="af-label">固定公网域名（可选：配置固定隧道或自有域名后，重启永不变换）</label>
                    <input className="af-input font-mono text-xs" value={cfg.public_base_url || ''} onChange={(e) => setCfg({ ...cfg, public_base_url: e.target.value })} placeholder="例如 https://bot.yourdomain.com" />
                  </div>
                  <div>
                    <label className="af-label">Cloudflare 固定隧道 Token（选填 · 免费实现重启域名永不变）</label>
                    <input type="password" className="af-input font-mono text-xs" value={cfg.cloudflare_tunnel_token || ''} onChange={(e) => setCfg({ ...cfg, cloudflare_tunnel_token: e.target.value })} placeholder="eyJhIjoi..." />
                  </div>
                </div>
                <label className="flex items-center gap-2 text-xs text-sky-200 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={Boolean(cfg.auto_start_tunnel)}
                    onChange={(e) => setCfg({ ...cfg, auto_start_tunnel: e.target.checked })}
                  />
                  <span>关机重启电脑后自动恢复 4G/5G 公网穿透并开启断网自动重连守护</span>
                </label>
                <div className="af-subcard p-3.5 space-y-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-sky-300">多用户云端中继服务（Cloud Relay · 4G/5G 零配置直连）</span>
                    {cfg.device_id && <span className="text-[10.5px] font-mono text-slate-400">设备 ID: {cfg.device_id}</span>}
                  </div>
                  <div className="grid grid-cols-2 gap-2.5">
                    <div>
                      <label className="af-label">云端中继 WSS 地址</label>
                      <input
                        className="af-input font-mono text-xs"
                        value={cfg.cloud_relay_url || ''}
                        onChange={(e) => setCfg({ ...cfg, cloud_relay_url: e.target.value })}
                        placeholder="wss://relay.yourdomain.com/ws/device"
                      />
                    </div>
                    <div>
                      <label className="af-label">中继密钥（选填）</label>
                      <input
                        type="password"
                        className="af-input font-mono text-xs"
                        value={cfg.cloud_relay_secret || ''}
                        onChange={(e) => setCfg({ ...cfg, cloud_relay_secret: e.target.value })}
                        placeholder="与服务端 AUTOFORGE_RELAY_SECRET 一致"
                      />
                    </div>
                  </div>
                  <div className="grid grid-cols-2 gap-2.5">
                    <div>
                      <label className="af-label">本机友好名称（显示在手机主机列表）</label>
                      <input
                        className="af-input text-xs"
                        value={cfg.device_name || ''}
                        onChange={(e) => setCfg({ ...cfg, device_name: e.target.value })}
                        placeholder="如：办公室主力机"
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
                </div>
                <div>
                  <label className="af-label">默认浏览器 CDP 地址</label>
                  <input className="af-input font-mono text-xs" value={cfg.default_cdp_url} onChange={(e) => setCfg({ ...cfg, default_cdp_url: e.target.value })} />
                </div>
                <div className="flex justify-end">
                  <button onClick={saveGlobalCfg} className="af-btn-primary text-xs px-5 py-2">
                    <Save className="w-4 h-4" /> 保存全部配置
                  </button>
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
