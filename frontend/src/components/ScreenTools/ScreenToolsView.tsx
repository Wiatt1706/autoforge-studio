import React, { useEffect, useState } from 'react'
import {
  Crosshair,
  Crop,
  RefreshCw,
  Monitor,
  ScanText,
  Globe,
  Chrome,
  Trash2,
  Search,
  Copy,
  Loader2,
  CheckCircle2,
  ChevronRight,
  ChevronDown,
} from 'lucide-react'
import { api } from '../../api/client'
import type { CDPStatus, PickPointResult, TemplateAsset, UIANode, WindowInfo } from '../../types'

interface Props {
  onNotify: (msg: string, level?: 'info' | 'success' | 'warn' | 'error') => void
}

const UIATreeBranch: React.FC<{ node: UIANode; depth?: number; onCopy: (n: UIANode) => void }> = ({ node, depth = 0, onCopy }) => {
  const [open, setOpen] = useState(depth < 2)
  const hasKids = (node.children?.length || 0) > 0
  return (
    <div>
      <div
        className="flex items-center gap-1.5 py-1 px-2 rounded hover:bg-slate-800/80 text-xs font-mono cursor-pointer group"
        style={{ paddingLeft: `${depth * 14 + 8}px` }}
        onClick={() => setOpen(!open)}
      >
        {hasKids ? (
          open ? <ChevronDown className="w-3 h-3 text-slate-500 shrink-0" /> : <ChevronRight className="w-3 h-3 text-slate-500 shrink-0" />
        ) : (
          <span className="w-3 shrink-0" />
        )}
        <span className="text-cyan-400 shrink-0">{node.control_type}</span>
        {node.name && <span className="text-slate-100 truncate">"{node.name}"</span>}
        {node.automation_id && <span className="text-violet-300 text-[11px] shrink-0">#{node.automation_id}</span>}
        <span className="text-slate-500 text-[10px] ml-auto shrink-0">
          ({node.cx},{node.cy})
        </span>
        <button
          onClick={(e) => {
            e.stopPropagation()
            onCopy(node)
          }}
          className="opacity-0 group-hover:opacity-100 px-1.5 py-0.5 rounded bg-cyan-500/20 text-cyan-300 text-[10px]"
        >
          复制定位
        </button>
      </div>
      {open && hasKids && node.children!.map((ch, i) => <UIATreeBranch key={i} node={ch} depth={depth + 1} onCopy={onCopy} />)}
    </div>
  )
}

export const ScreenToolsView: React.FC<Props> = ({ onNotify }) => {
  const [subTab, setSubTab] = useState<'uia' | 'templates' | 'ocr' | 'browser'>('uia')
  const [windows, setWindows] = useState<WindowInfo[]>([])
  const [picked, setPicked] = useState<PickPointResult | null>(null)
  const [uiaTree, setUiaTree] = useState<UIANode | null>(null)
  const [templates, setTemplates] = useState<TemplateAsset[]>([])
  const [matchResult, setMatchResult] = useState<{ tpl: string; matches: any[] } | null>(null)
  const [ocrWindow, setOcrWindow] = useState('')
  const [ocrItems, setOcrItems] = useState<any[]>([])
  const [ocrPreview, setOcrPreview] = useState<string>('')
  const [fullscreen, setFullscreen] = useState(false)
  const [cdpUrl, setCdpUrl] = useState('http://127.0.0.1:9222')
  const [cdpStatus, setCdpStatus] = useState<CDPStatus | null>(null)
  const [webPicked, setWebPicked] = useState<any>(null)
  const [winQuery, setWinQuery] = useState('')
  const [ocrQuery, setOcrQuery] = useState('')
  const [busy, setBusy] = useState('')

  const refreshWindows = async () => {
    try {
      setWindows(await api.listWindows())
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  const refreshTemplates = async () => {
    try {
      setTemplates(await api.listTemplates())
    } catch (e: any) {
      onNotify(e.message, 'error')
    }
  }

  const refreshCDP = async () => {
    try {
      setCdpStatus(await api.cdpStatus(cdpUrl))
    } catch {
      setCdpStatus({ connected: false, cdp_url: cdpUrl, tabs: [] })
    }
  }

  useEffect(() => {
    refreshWindows()
    refreshTemplates()
    refreshCDP()
  }, [])

  const runPickPoint = async () => {
    setBusy('pick')
    onNotify('请左键点击屏幕任意位置（右键或 ESC 取消）', 'info')
    try {
      const res = await api.pickPoint()
      if (!res.cancelled) {
        setPicked(res)
        onNotify(`已拾取 (${res.x}, ${res.y})`, 'success')
      }
    } catch (e: any) {
      onNotify(e.message, 'error')
    } finally {
      setBusy('')
    }
  }

  const inspectWindow = async (hwnd: number) => {
    setBusy(`uia_${hwnd}`)
    try {
      const tree = await api.inspectUIATree(hwnd, 4)
      setUiaTree(tree)
    } catch (e: any) {
      onNotify(e.message, 'error')
    } finally {
      setBusy('')
    }
  }

  const cropNewTemplate = async () => {
    const name = prompt('给新模板起个名字（可留空自动命名）：') || ''
    setBusy('crop')
    onNotify('请拖拽框选目标区域，ESC 取消', 'info')
    try {
      const res = await api.cropRegion(true, name)
      if (!res.cancelled) {
        await refreshTemplates()
        onNotify(`模板已保存：${res.filename}`, 'success')
      }
    } catch (e: any) {
      onNotify(e.message, 'error')
    } finally {
      setBusy('')
    }
  }

  const testMatchTemplate = async (tpl: TemplateAsset) => {
    setBusy(`match_${tpl.id}`)
    try {
      const res = await api.testImageMatch({ template: tpl.filename, confidence: 0.8 })
      setMatchResult({ tpl: tpl.name, matches: res.matches })
      onNotify(res.found ? `匹配成功！在屏幕找到 ${res.matches.length} 处` : '当前屏幕上未匹配到该模板', res.found ? 'success' : 'warn')
    } catch (e: any) {
      onNotify(e.message, 'error')
    } finally {
      setBusy('')
    }
  }

  const runOCRScan = async () => {
    setBusy('ocr')
    try {
      const [snap, res] = await Promise.all([api.screenPreview(ocrWindow), api.ocrScan({ window_title: ocrWindow })])
      setOcrPreview(snap.data_url)
      setOcrItems(res.items)
      onNotify(`RapidOCR 识别完成：共检测到 ${res.count} 段屏幕文字`, 'success')
    } catch (e: any) {
      onNotify(e.message, 'error')
    } finally {
      setBusy('')
    }
  }

  const launchCDPBrowser = async (channel: 'chrome' | 'msedge') => {
    setBusy(`cdp_${channel}`)
    try {
      const st = await api.launchCDP({ fullscreen, channel, port: 9222, use_dedicated_profile: true })
      setCdpStatus(st)
      onNotify(st.connected ? `${channel.toUpperCase()} CDP 已成功连接！` : '浏览器已启动，请稍候点击刷新', st.connected ? 'success' : 'warn')
    } catch (e: any) {
      onNotify(e.message, 'error')
    } finally {
      setBusy('')
    }
  }

  const pickWebEl = async (tabIdx?: number) => {
    setBusy('webpick')
    onNotify('请切换到 CDP 浏览器窗口，点击页面上任意元素（ESC 取消）', 'info')
    try {
      const res = await api.pickWebElement(cdpUrl, tabIdx)
      if (!res.cancelled) {
        setWebPicked(res)
        navigator.clipboard.writeText(res.selector)
        onNotify(`已拾取并复制选择器：${res.selector}`, 'success')
      }
    } catch (e: any) {
      onNotify(e.message, 'error')
    } finally {
      setBusy('')
    }
  }

  return (
    <div className="h-full flex flex-col overflow-hidden">
      {/* Sub-Tabs — Google Material 3 Segmented Glass */}
      <div className="px-3 sm:px-6 py-3 border-b border-white/[0.06] flex items-center justify-between gap-3 flex-wrap">
        <div className="af-segmented studio-tool-tabs">
          {[
            { id: 'uia', label: '屏幕与控件', icon: Monitor },
            { id: 'templates', label: `图像模板 (${templates.length})`, icon: Crop },
            { id: 'ocr', label: '文字识别', icon: ScanText },
            { id: 'browser', label: '浏览器', icon: Globe },
          ].map((t) => {
            const Icon = t.icon
            return (
              <button
                key={t.id}
                onClick={() => setSubTab(t.id as any)}
                className={`af-segmented-item shrink-0 ${subTab === t.id ? 'af-segmented-item-active' : ''}`}
              >
                <Icon className="w-3.5 h-3.5" /> {t.label}
              </button>
            )
          })}
        </div>
      </div>

      {/* Tab Content */}
      <div className="flex-1 overflow-y-auto p-3 sm:p-6">
        {subTab === 'uia' && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
            <div className="lg:col-span-5 space-y-4">
              <div className="af-card p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-sm font-semibold text-white">屏幕取点</span>
                  <button onClick={runPickPoint} disabled={!!busy} className="af-btn-primary text-xs">
                    {busy === 'pick' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Crosshair className="w-3.5 h-3.5" />}
                    开始取点
                  </button>
                </div>
                {picked && !picked.cancelled && (
                  <div className="p-3 rounded-lg bg-obsidian-950 border border-cyan-500/30 font-mono text-xs space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className="text-cyan-300">绝对坐标: ({picked.x}, {picked.y})</span>
                      <span className="flex items-center gap-1.5">
                        <span className="w-3.5 h-3.5 rounded border border-slate-600 inline-block" style={{ background: picked.hex }} />
                        {picked.hex}
                      </span>
                    </div>
                    {picked.window && (
                      <div className="text-slate-300">
                        窗口: [{picked.window.process}] {picked.window.title} · 相对({picked.rel_x}, {picked.rel_y})
                      </div>
                    )}
                    {picked.uia?.control_type && (
                      <div className="text-violet-300">
                        UIA: {picked.uia.control_type} | Name="{picked.uia.name}" | Id="{picked.uia.automation_id}"
                      </div>
                    )}
                  </div>
                )}
              </div>

              <div className="af-card p-4 space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-semibold text-white">运行中桌面窗口 ({windows.length})</span>
                  <button onClick={refreshWindows} className="af-btn-secondary text-xs py-1 px-2">
                    <RefreshCw className="w-3.5 h-3.5" /> 刷新
                  </button>
                </div>
                <div className="relative">
                  <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2" />
                  <input
                    className="af-input pl-8 py-1 text-xs"
                    placeholder="按窗口标题或进程名筛选..."
                    value={winQuery}
                    onChange={(e) => setWinQuery(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5 max-h-[400px] overflow-y-auto">
                  {windows
                    .filter(
                      (w) =>
                        !winQuery.trim() ||
                        w.title.toLowerCase().includes(winQuery.trim().toLowerCase()) ||
                        w.process.toLowerCase().includes(winQuery.trim().toLowerCase())
                    )
                    .map((w) => (
                    <div key={w.hwnd} className="af-subcard p-2.5 flex items-center justify-between gap-2">
                      <div className="min-w-0">
                        <div className="text-xs font-medium text-slate-200 truncate">{w.title}</div>
                        <div className="text-[10px] font-mono text-slate-500">
                          {w.process} · {w.rect.width}×{w.rect.height}
                        </div>
                      </div>
                      <button
                        onClick={() => inspectWindow(w.hwnd)}
                        disabled={busy === `uia_${w.hwnd}`}
                        className="af-btn-secondary text-[11px] py-1 px-2 shrink-0"
                      >
                        {busy === `uia_${w.hwnd}` ? <Loader2 className="w-3 h-3 animate-spin" /> : '探测控件树'}
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            <div className="lg:col-span-7 af-card p-4 flex flex-col min-h-[520px]">
              <div className="text-sm font-semibold text-white mb-2">Windows UI Automation 控件树浏览</div>
              <div className="flex-1 overflow-auto bg-obsidian-950/80 rounded-xl border border-slate-800 p-2">
                {uiaTree ? (
                  <UIATreeBranch
                    node={uiaTree}
                    onCopy={(n) => {
                      const snippet = `ctx.uia.click_control(control_name=${JSON.stringify(n.name)}, automation_id=${JSON.stringify(n.automation_id)}, control_type=${JSON.stringify(n.control_type)})`
                      navigator.clipboard.writeText(snippet)
                      onNotify('已复制 UIA 定位代码到剪贴板！', 'success')
                    }}
                  />
                ) : (
                  <div className="h-full flex items-center justify-center text-slate-500 text-xs">
                    点击左侧任意窗口的「探测控件树」查看其内部按钮、输入框与 AutomationId
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {subTab === 'templates' && (
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <div className="text-sm text-slate-400">管理 OpenCV 图像匹配模板：支持全屏框选截图与实时屏幕查找测试</div>
              <button onClick={cropNewTemplate} disabled={!!busy} className="af-btn-primary text-xs">
                {busy === 'crop' ? <Loader2 className="w-4 h-4 animate-spin" /> : <Crop className="w-4 h-4" />}
                框选屏幕新建模板
              </button>
            </div>

            {matchResult && (
              <div className="af-card p-3.5 border-cyan-500/40 text-xs font-mono">
                <span className="text-cyan-300 font-semibold">模板「{matchResult.tpl}」测试结果：</span>
                {matchResult.matches.length === 0 ? (
                  <span className="text-rose-400">未在当前屏幕找到匹配项</span>
                ) : (
                  <span>
                    找到 {matchResult.matches.length} 处 — 最佳匹配：({matchResult.matches[0].cx}, {matchResult.matches[0].cy})，相似度{' '}
                    {(matchResult.matches[0].confidence * 100).toFixed(1)}%
                  </span>
                )}
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
              {templates.map((t) => (
                <div key={t.id} className="af-card p-3 flex flex-col gap-2.5">
                  <div className="h-28 bg-obsidian-950 rounded-lg border border-slate-800 flex items-center justify-center p-2 overflow-hidden">
                    <img src={`/media/templates/${t.filename}`} alt={t.name} className="max-h-full max-w-full object-contain" />
                  </div>
                  <div>
                    <div className="text-xs font-semibold text-white truncate">{t.name}</div>
                    <div className="text-[11px] font-mono text-slate-500">
                      {t.width}×{t.height} · {t.filename}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 mt-auto">
                    <button onClick={() => testMatchTemplate(t)} className="af-btn-secondary flex-1 text-xs py-1">
                      <Search className="w-3 h-3 text-cyan-400" /> 测试匹配
                    </button>
                    <button
                      onClick={async () => {
                        await api.deleteTemplate(t.id)
                        await refreshTemplates()
                        onNotify('模板已删除', 'info')
                      }}
                      className="p-1.5 rounded-lg text-slate-400 hover:text-rose-400 hover:bg-rose-950/40"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {subTab === 'ocr' && (
          <div className="space-y-4">
            <div className="af-card p-4 flex items-center gap-3 flex-wrap">
              <input
                className="af-input max-w-sm text-xs"
                placeholder="可选：限定窗口标题关键词（留空识别全屏）"
                value={ocrWindow}
                onChange={(e) => setOcrWindow(e.target.value)}
              />
              <button onClick={runOCRScan} disabled={!!busy} className="af-btn-primary text-xs">
                {busy === 'ocr' ? <Loader2 className="w-4 h-4 animate-spin" /> : <ScanText className="w-4 h-4" />}
                立即执行 RapidOCR 屏幕扫描
              </button>
              <span className="text-xs text-slate-400">本地离线高精度中英文引擎 · 首次加载模型约需 2 秒</span>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
              <div className="lg:col-span-7 af-card p-3">
                <div className="text-xs font-semibold text-slate-400 mb-2">捕获画面预览</div>
                {ocrPreview ? (
                  <img src={ocrPreview} alt="ocr preview" className="w-full rounded-lg border border-slate-800" />
                ) : (
                  <div className="h-72 flex items-center justify-center text-slate-500 text-xs">点击上方扫描按钮开始 OCR 识别</div>
                )}
              </div>
              <div className="lg:col-span-5 af-card p-3.5 flex flex-col max-h-[520px] space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-slate-300">识别结果 ({ocrItems.length})</span>
                  <input
                    className="af-input py-1 text-[11px] max-w-[160px]"
                    placeholder="筛选识别文字..."
                    value={ocrQuery}
                    onChange={(e) => setOcrQuery(e.target.value)}
                  />
                </div>
                <div className="flex-1 overflow-y-auto space-y-1.5">
                  {ocrItems
                    .filter((it) => !ocrQuery.trim() || String(it.text).toLowerCase().includes(ocrQuery.trim().toLowerCase()))
                    .map((it, i) => (
                    <div key={i} className="af-subcard p-2 flex items-center justify-between gap-2 text-xs">
                      <div className="min-w-0">
                        <div className="text-slate-100 truncate">{it.text}</div>
                        <div className="text-[10px] font-mono text-slate-500">
                          中心 ({it.cx}, {it.cy}) · 置信度 {(it.confidence * 100).toFixed(0)}%
                        </div>
                      </div>
                      <button
                        onClick={() => {
                          navigator.clipboard.writeText(`ctx.ocr.click_text(${JSON.stringify(it.text)})`)
                          onNotify('已复制 OCR 点击代码！', 'success')
                        }}
                        className="p-1 text-slate-400 hover:text-cyan-300"
                        title="复制点击代码"
                      >
                        <Copy className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}

        {subTab === 'browser' && (
          <div className="space-y-5 max-w-4xl">
            <div className="af-card p-5 space-y-4">
              <div className="flex items-center justify-between gap-3 flex-wrap">
                <div>
                  <h3 className="text-base font-semibold text-white flex items-center gap-2">
                    <Chrome className="w-5 h-5 text-cyan-400" /> 本机真实浏览器中心
                  </h3>
                  <p className="text-xs text-slate-400 mt-1">
                    以调试端口启动 Chrome/Edge 后，你在里面登录的任何网站（微信网页版、企业后台、电商/社媒、CRM 等）都能被 Runfold 直接复用登录态无缝操控！
                  </p>
                </div>
                <span
                  className={`px-3 py-1 rounded-full text-xs font-medium border ${
                    cdpStatus?.connected
                      ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300'
                      : 'bg-slate-800 border-slate-700 text-slate-400'
                  }`}
                >
                  {cdpStatus?.connected ? `● 已连接 (${cdpStatus.browser})` : '○ 未检测到调试端口'}
                </span>
              </div>

              <div className="flex items-center gap-2 flex-wrap">
                <input className="af-input max-w-xs font-mono text-xs" value={cdpUrl} onChange={(e) => setCdpUrl(e.target.value)} />
                <button onClick={refreshCDP} className="af-btn-secondary text-xs">
                  <RefreshCw className="w-3.5 h-3.5" /> 检测状态
                </button>
                <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={fullscreen} onChange={e => setFullscreen(e.target.checked)}/>启动时全屏</label>
                <button onClick={() => launchCDPBrowser('chrome')} disabled={!!busy} className="af-btn-primary text-xs">
                  {busy === 'cdp_chrome' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Chrome className="w-3.5 h-3.5" />}
                  启动 Chrome
                </button>
                <button onClick={() => launchCDPBrowser('msedge')} disabled={!!busy} className="af-btn-secondary text-xs">
                  启动 Edge
                </button>
              </div>
            </div>

            {cdpStatus?.connected && (
              <div className="af-card p-5 space-y-3">
                <div className="flex items-center justify-between">
                  <h4 className="text-sm font-semibold text-white">已打开的浏览器标签页 ({cdpStatus.tabs.length})</h4>
                  <button onClick={() => pickWebEl()} disabled={!!busy} className="af-btn-primary text-xs">
                    {busy === 'webpick' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Crosshair className="w-3.5 h-3.5" />}
                    在当前页交互拾取网页元素
                  </button>
                </div>
                <div className="space-y-2">
                  {cdpStatus.tabs.map((tab, idx) => (
                    <div key={tab.id} className="p-3 rounded-lg bg-obsidian-950/70 border border-slate-800 flex items-center justify-between gap-3">
                      <div className="min-w-0">
                        <div className="text-xs font-medium text-slate-100 truncate">{tab.title || '无标题标签页'}</div>
                        <div className="text-[11px] font-mono text-slate-500 truncate">{tab.url}</div>
                      </div>
                      <button onClick={() => pickWebEl(idx)} className="af-btn-secondary text-xs py-1 px-2.5 shrink-0">
                        拾取此页元素
                      </button>
                    </div>
                  ))}
                </div>

                {webPicked && !webPicked.cancelled && (
                  <div className="p-3.5 rounded-lg bg-indigo-950/40 border border-indigo-500/40 font-mono text-xs space-y-1">
                    <div className="flex items-center gap-1.5 text-emerald-400 font-sans font-semibold">
                      <CheckCircle2 className="w-4 h-4" /> 已捕获网页元素（选择器已自动复制）
                    </div>
                    <div className="text-cyan-300">Selector: {webPicked.selector}</div>
                    <div className="text-slate-400">Tag: &lt;{webPicked.tag}&gt; · Text: "{webPicked.text}"</div>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
