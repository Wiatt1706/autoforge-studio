import { t as tr } from '../../locale'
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
          {tr('复制定位', 'Copy locator')}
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
    onNotify(tr('请左键点击屏幕任意位置（右键或 ESC 取消）', `Click a screen position. Right-click or press Esc to cancel.`), 'info')
    try {
      const res = await api.pickPoint()
      if (!res.cancelled) {
        setPicked(res)
        onNotify(tr(`已拾取 (${res.x}, ${res.y})`, `Picked (${res.x}, ${res.y})`), 'success')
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
    const name = prompt(tr('给新模板起个名字（可留空自动命名）：', `Name this image template or leave blank for an automatic name`)) || ''
    setBusy('crop')
    onNotify(tr('请拖拽框选目标区域，ESC 取消', `Drag to select an area. Press Esc to cancel.`), 'info')
    try {
      const res = await api.cropRegion(true, name)
      if (!res.cancelled) {
        await refreshTemplates()
        onNotify(tr(`模板已保存：${res.filename}`, `Template saved · ${res.filename}`), 'success')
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
      onNotify(res.found ? tr(`匹配成功！在屏幕找到 ${res.matches.length} 处`, `Found ${res.matches.length} matches`) : tr('当前屏幕上未匹配到该模板', `No matches on screen`), res.found ? 'success' : 'warn')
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
      onNotify(tr(`RapidOCR 识别完成：共检测到 ${res.count} 段屏幕文字`, `RapidOCR found ${res.count} text regions`), 'success')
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
      onNotify(st.connected ? tr(`${channel.toUpperCase()} CDP 已成功连接！`, `${channel.toUpperCase()} connected`) : tr('浏览器已启动，请稍候点击刷新', `Browser started. Refresh in a moment.`), st.connected ? 'success' : 'warn')
    } catch (e: any) {
      onNotify(e.message, 'error')
    } finally {
      setBusy('')
    }
  }

  const pickWebEl = async (tabIdx?: number) => {
    setBusy('webpick')
    onNotify(tr('请切换到 CDP 浏览器窗口，点击页面上任意元素（ESC 取消）', `Switch to the browser and select an element. Press Esc to cancel.`), 'info')
    try {
      const res = await api.pickWebElement(cdpUrl, tabIdx)
      if (!res.cancelled) {
        setWebPicked(res)
        navigator.clipboard.writeText(res.selector)
        onNotify(tr(`已拾取并复制选择器：${res.selector}`, `Selector copied · ${res.selector}`), 'success')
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
            { id: 'uia', label: tr('屏幕与控件','Controls'), icon: Monitor },
            { id: 'templates', label: `${tr('图像模板','Images')} (${templates.length})`, icon: Crop },
            { id: 'ocr', label: tr('文字识别','OCR'), icon: ScanText },
            { id: 'browser', label: tr('浏览器','Browser'), icon: Globe },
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
                  <span className="text-sm font-semibold text-white">{tr('屏幕取点', 'Screen coordinates')}</span>
                  <button onClick={runPickPoint} disabled={!!busy} className="af-btn-primary text-xs">
                    {busy === 'pick' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Crosshair className="w-3.5 h-3.5" />}
                    {tr('开始取点', 'Pick a point')}
                  </button>
                </div>
                {picked && !picked.cancelled && (
                  <div className="p-3 rounded-lg bg-obsidian-950 border border-cyan-500/30 font-mono text-xs space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className="text-cyan-300">{tr('绝对坐标', 'Absolute')}: ({picked.x}, {picked.y})</span>
                      <span className="flex items-center gap-1.5">
                        <span className="w-3.5 h-3.5 rounded border border-slate-600 inline-block" style={{ background: picked.hex }} />
                        {picked.hex}
                      </span>
                    </div>
                    {picked.window && (
                      <div className="text-slate-300">
                        {tr('窗口', 'Window')}: [{picked.window.process}] {picked.window.title} · {tr('相对', 'Relative')}({picked.rel_x}, {picked.rel_y})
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
                  <span className="text-sm font-semibold text-white">{tr('运行中桌面窗口', 'Open windows')} ({windows.length})</span>
                  <button onClick={refreshWindows} className="af-btn-secondary text-xs py-1 px-2">
                    <RefreshCw className="w-3.5 h-3.5" /> {tr('刷新', 'Refresh')}
                  </button>
                </div>
                <div className="relative">
                  <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2" />
                  <input
                    className="af-input pl-8 py-1 text-xs"
                    placeholder={tr('按窗口标题或进程名筛选...', 'Filter by title or process')}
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
                        {busy === `uia_${w.hwnd}` ? <Loader2 className="w-3 h-3 animate-spin" /> : tr('探测控件树', `Inspect controls`)}
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            <div className="lg:col-span-7 af-card p-4 flex flex-col min-h-[520px]">
              <div className="text-sm font-semibold text-white mb-2">{tr('Windows UI Automation 控件树浏览', 'Windows UI Automation tree')}</div>
              <div className="flex-1 overflow-auto bg-obsidian-950/80 rounded-xl border border-slate-800 p-2">
                {uiaTree ? (
                  <UIATreeBranch
                    node={uiaTree}
                    onCopy={(n) => {
                      const snippet = `ctx.uia.click_control(control_name=${JSON.stringify(n.name)}, automation_id=${JSON.stringify(n.automation_id)}, control_type=${JSON.stringify(n.control_type)})`
                      navigator.clipboard.writeText(snippet)
                      onNotify(tr('已复制 UIA 定位代码到剪贴板！', `UIA locator copied`), 'success')
                    }}
                  />
                ) : (
                  <div className="h-full flex items-center justify-center text-slate-500 text-xs">
                    {tr('点击左侧任意窗口的「探测控件树」查看其内部按钮、输入框与 AutomationId', 'Choose Inspect controls on an open window to see its buttons, fields and Automation IDs.')}
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {subTab === 'templates' && (
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <div className="text-sm text-slate-400">{tr('管理 OpenCV 图像匹配模板：支持全屏框选截图与实时屏幕查找测试', 'Capture an image template and use OpenCV to find it on screen.')}</div>
              <button onClick={cropNewTemplate} disabled={!!busy} className="af-btn-primary text-xs">
                {busy === 'crop' ? <Loader2 className="w-4 h-4 animate-spin" /> : <Crop className="w-4 h-4" />}
                {tr('框选屏幕新建模板', 'Capture template')}
              </button>
            </div>

            {matchResult && (
              <div className="af-card p-3.5 border-cyan-500/40 text-xs font-mono">
                <span className="text-cyan-300 font-semibold">{tr('模板「', 'Template ')}{matchResult.tpl}{tr('」测试结果：', ' results')}</span>
                {matchResult.matches.length === 0 ? (
                  <span className="text-rose-400">{tr('未在当前屏幕找到匹配项', 'No matches on screen')}</span>
                ) : (
                  <span>
                    {tr('找到', 'Matches ')} {matchResult.matches.length} {tr('处', '')} — {tr('最佳匹配：', 'Best match ')}({matchResult.matches[0].cx}, {matchResult.matches[0].cy}){tr('，相似度', ' · Similarity ')}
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
                      <Search className="w-3 h-3 text-cyan-400" /> {tr('测试匹配', 'Find matches')}
                    </button>
                    <button
                      onClick={async () => {
                        await api.deleteTemplate(t.id)
                        await refreshTemplates()
                        onNotify(tr('模板已删除', `Template deleted`), 'info')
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
                placeholder={tr('可选：限定窗口标题关键词（留空识别全屏）', 'Optional window title. Leave blank for full screen.')}
                value={ocrWindow}
                onChange={(e) => setOcrWindow(e.target.value)}
              />
              <button onClick={runOCRScan} disabled={!!busy} className="af-btn-primary text-xs">
                {busy === 'ocr' ? <Loader2 className="w-4 h-4 animate-spin" /> : <ScanText className="w-4 h-4" />}
                {tr('立即执行 RapidOCR 屏幕扫描', 'Scan with RapidOCR')}
              </button>
              <span className="text-xs text-slate-400">{tr('本地离线高精度中英文引擎 · 首次加载模型约需 2 秒', 'Offline English and Chinese recognition. First launch may take a few seconds.')}</span>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
              <div className="lg:col-span-7 af-card p-3">
                <div className="text-xs font-semibold text-slate-400 mb-2">{tr('捕获画面预览', 'Screen preview')}</div>
                {ocrPreview ? (
                  <img src={ocrPreview} alt="ocr preview" className="w-full rounded-lg border border-slate-800" />
                ) : (
                  <div className="h-72 flex items-center justify-center text-slate-500 text-xs">{tr('点击上方扫描按钮开始 OCR 识别', 'Scan the screen to recognize text')}</div>
                )}
              </div>
              <div className="lg:col-span-5 af-card p-3.5 flex flex-col max-h-[520px] space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-slate-300">{tr('识别结果', 'Results')} ({ocrItems.length})</span>
                  <input
                    className="af-input py-1 text-[11px] max-w-[160px]"
                    placeholder={tr('筛选识别文字...', 'Filter text')}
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
                          {tr('中心', 'Center')} ({it.cx}, {it.cy}) · {tr('置信度', 'Confidence')} {(it.confidence * 100).toFixed(0)}%
                        </div>
                      </div>
                      <button
                        onClick={() => {
                          navigator.clipboard.writeText(`ctx.ocr.click_text(${JSON.stringify(it.text)})`)
                          onNotify(tr('已复制 OCR 点击代码！', `Click code copied`), 'success')
                        }}
                        className="p-1 text-slate-400 hover:text-cyan-300"
                        title={tr('复制点击代码', 'Copy click code')}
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
                    <Chrome className="w-5 h-5 text-cyan-400" /> {tr('本机真实浏览器中心', 'Local browser')}
                  </h3>
                  <p className="text-xs text-slate-400 mt-1">
                    {tr('以调试端口启动 Chrome/Edge 后，你在里面登录的任何网站（微信网页版、企业后台、电商/社媒、CRM 等）都能被 Runfold 直接复用登录态无缝操控！', 'Launch a dedicated Chrome or Edge session, then open the page you want to automate.')}
                  </p>
                </div>
                <span
                  className={`px-3 py-1 rounded-full text-xs font-medium border ${
                    cdpStatus?.connected
                      ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300'
                      : 'bg-slate-800 border-slate-700 text-slate-400'
                  }`}
                >
                  {cdpStatus?.connected ? tr(`● 已连接 (${cdpStatus.browser})`, `● Connected (${cdpStatus.browser})`) : tr('○ 未检测到调试端口', `○ Disconnected`)}
                </span>
              </div>

              <div className="flex items-center gap-2 flex-wrap">
                <input className="af-input max-w-xs font-mono text-xs" value={cdpUrl} onChange={(e) => setCdpUrl(e.target.value)} />
                <button onClick={refreshCDP} className="af-btn-secondary text-xs">
                  <RefreshCw className="w-3.5 h-3.5" /> {tr('检测状态', 'Check connection')}
                </button>
                <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={fullscreen} onChange={e => setFullscreen(e.target.checked)}/>{tr('启动时全屏', 'Start fullscreen')}</label>
                <button onClick={() => launchCDPBrowser('chrome')} disabled={!!busy} className="af-btn-primary text-xs">
                  {busy === 'cdp_chrome' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Chrome className="w-3.5 h-3.5" />}
                  {tr('启动', 'Launch')} Chrome
                </button>
                <button onClick={() => launchCDPBrowser('msedge')} disabled={!!busy} className="af-btn-secondary text-xs">
                  {tr('启动', 'Launch')} Edge
                </button>
              </div>
            </div>

            {cdpStatus?.connected && (
              <div className="af-card p-5 space-y-3">
                <div className="flex items-center justify-between">
                  <h4 className="text-sm font-semibold text-white">{tr('已打开的浏览器标签页', 'Open tabs')} ({cdpStatus.tabs.length})</h4>
                  <button onClick={() => pickWebEl()} disabled={!!busy} className="af-btn-primary text-xs">
                    {busy === 'webpick' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Crosshair className="w-3.5 h-3.5" />}
                    {tr('在当前页交互拾取网页元素', 'Pick from active tab')}
                  </button>
                </div>
                <div className="space-y-2">
                  {cdpStatus.tabs.map((tab, idx) => (
                    <div key={tab.id} className="p-3 rounded-lg bg-obsidian-950/70 border border-slate-800 flex items-center justify-between gap-3">
                      <div className="min-w-0">
                        <div className="text-xs font-medium text-slate-100 truncate">{tab.title || tr('无标题标签页', `Untitled tab`)}</div>
                        <div className="text-[11px] font-mono text-slate-500 truncate">{tab.url}</div>
                      </div>
                      <button onClick={() => pickWebEl(idx)} className="af-btn-secondary text-xs py-1 px-2.5 shrink-0">
                        {tr('拾取此页元素', 'Pick element')}
                      </button>
                    </div>
                  ))}
                </div>

                {webPicked && !webPicked.cancelled && (
                  <div className="p-3.5 rounded-lg bg-indigo-950/40 border border-indigo-500/40 font-mono text-xs space-y-1">
                    <div className="flex items-center gap-1.5 text-emerald-400 font-sans font-semibold">
                      <CheckCircle2 className="w-4 h-4" /> {tr('已捕获网页元素（选择器已自动复制）', 'Selector copied')}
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
