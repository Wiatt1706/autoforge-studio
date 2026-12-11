import type {
  ApprovalItem,
  BlueprintCase,
  CDPStatus,
  DashboardStats,
  DataPool,
  EnvCheckResult,
  ExecutionQueueInfo,
  GlobalConfig,
  MobileInfo,
  ParamPreset,
  PickPointResult,
  RunRecord,
  Schedule,
  TemplateAsset,
  UIANode,
  UpdateCheckResult,
  UpdateDownloadProgress,
  VariableItem,
  WindowInfo,
  Workflow,
  WorkflowDiagnosis,
  WorkflowSettings,
  WorkflowStep,
} from '../types'

const PIN_KEY = 'autoforge_mobile_pin'
const HOSTS_KEY = 'autoforge_mobile_hosts'
const ACTIVE_HOST_KEY = 'autoforge_active_host_id'

export interface SavedPCHost {
  id: string
  name: string
  baseUrl: string // e.g. https://relay.yourdomain.com/d/pc_xxxx or http://192.168.1.3:18765
  pin: string
}

export function listSavedHosts(): SavedPCHost[] {
  try {
    const raw = localStorage.getItem(HOSTS_KEY)
    return raw ? JSON.parse(raw) : []
  } catch {
    return []
  }
}

export function saveHostsList(hosts: SavedPCHost[]): void {
  try {
    localStorage.setItem(HOSTS_KEY, JSON.stringify(hosts))
  } catch {}
}

export function getActiveHost(): SavedPCHost | null {
  try {
    const id = localStorage.getItem(ACTIVE_HOST_KEY)
    if (!id) return null
    return listSavedHosts().find((h) => h.id === id) || null
  } catch {
    return null
  }
}

export function setActiveHost(id: string | null): void {
  try {
    if (id) localStorage.setItem(ACTIVE_HOST_KEY, id)
    else localStorage.removeItem(ACTIVE_HOST_KEY)
  } catch {}
}

/**
 * Resolves the effective API/Media base URL cleanly across:
 * 1. Desktop Studio (`""`)
 * 2. Cloud Relay Mobile Web (`/d/pc_xxx/mobile` -> `/d/pc_xxx`)
 * 3. Capacitor Native App / Multi-PC Host Switcher (`https://relay.domain/d/pc_xxx` or `http://192.168.1.3:18765`)
 */
export function resolveApiBase(): string {
  const host = getActiveHost()
  if (host?.baseUrl) {
    return host.baseUrl.replace(/\/+$/, '').replace(/\/mobile$/, '')
  }
  const m = window.location.pathname.match(/^(\/d\/[^/]+)/)
  if (m) return m[1]
  return ''
}

export function resolveMediaUrl(path: string): string {
  const base = resolveApiBase()
  const pin = getStoredPin()
  const full = `${base}${path}`
  if (!pin) return full
  return full + (full.includes('?') ? '&' : '?') + `pin=${encodeURIComponent(pin)}`
}

export function getStoredPin(): string {
  const host = getActiveHost()
  if (host?.pin) return host.pin
  try {
    return localStorage.getItem(PIN_KEY) || ''
  } catch {
    return ''
  }
}

export function setStoredPin(pin: string): void {
  try {
    const clean = pin.trim()
    const activeId = localStorage.getItem(ACTIVE_HOST_KEY)
    if (activeId) {
      const hosts = listSavedHosts()
      let changed = false
      const next = hosts.map((h) => {
        if (h.id === activeId) {
          changed = true
          return { ...h, pin: clean }
        }
        return h
      })
      if (changed) saveHostsList(next)
    }
    if (clean) localStorage.setItem(PIN_KEY, clean)
    else localStorage.removeItem(PIN_KEY)
  } catch {
    // ignore
  }
}

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const pin = getStoredPin()
  const base = resolveApiBase()
  const fullUrl = url.startsWith('http') ? url : `${base}${url}`
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(pin ? { 'X-AutoForge-Pin': pin } : {}),
    ...((init?.headers as Record<string, string>) || {}),
  }
  const res = await fetch(fullUrl, { ...init, headers })
  if (!res.ok) {
    let msg = `请求失败 (${res.status})`
    let pinRequired = false
    try {
      const data = await res.json()
      msg = data.detail || data.error || msg
      pinRequired = !!data.pin_required
    } catch {
      msg = (await res.text()) || msg
    }
    const err: any = new Error(msg)
    err.status = res.status
    err.pinRequired = pinRequired
    throw err
  }
  return res.json()
}

export interface RunOptions {
  variables?: Record<string, any>
  step_ids?: string[]
  debug_mode?: boolean
  pause_on_error?: boolean
  start_from_step_id?: string | null
  stop_after_step_id?: string | null
  then_record?: boolean
  record_options?: Record<string, any>
}

export interface RecorderStartOptions {
  record_delays?: boolean
  min_delay_ms?: number
  delay_mode?: 'wait_step' | 'inline'
  auto_window_activate?: boolean
  use_relative_coords?: boolean
  capture_thumbnails?: boolean
  ignore_studio?: boolean
  show_pill?: boolean
  target_workflow_id?: string | null
  insert_after_step_id?: string | null
}

export const api = {
  // Workflows
  listWorkflows: () => req<Workflow[]>('/api/workflows'),
  getWorkflow: (id: string) => req<Workflow>(`/api/workflows/${id}`),
  createWorkflow: (data: Partial<Workflow>) =>
    req<Workflow>('/api/workflows', { method: 'POST', body: JSON.stringify(data) }),
  updateWorkflow: (id: string, data: Partial<Workflow>) =>
    req<Workflow>(`/api/workflows/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteWorkflow: (id: string) => req<{ ok: boolean }>(`/api/workflows/${id}`, { method: 'DELETE' }),
  duplicateWorkflow: (id: string) => req<Workflow>(`/api/workflows/${id}/duplicate`, { method: 'POST' }),
  // 子流程传参预设（跨主流程复用同一份传参）
  listParamPresets: (targetWorkflowId = '') =>
    req<ParamPreset[]>(`/api/param-presets?target_workflow_id=${encodeURIComponent(targetWorkflowId)}`),
  createParamPreset: (data: Partial<ParamPreset>) =>
    req<ParamPreset>('/api/param-presets', { method: 'POST', body: JSON.stringify(data) }),
  updateParamPreset: (id: string, data: Partial<ParamPreset>) =>
    req<ParamPreset>(`/api/param-presets/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteParamPreset: (id: string) => req<{ ok: boolean }>(`/api/param-presets/${id}`, { method: 'DELETE' }),
  runWorkflow: (id: string, opts: RunOptions = {}) =>
    req<{ run_id: string }>(`/api/workflows/${id}/run`, {
      method: 'POST',
      body: JSON.stringify(opts),
    }),
  toPython: (id: string) => req<{ code: string }>(`/api/workflows/${id}/to-python`, { method: 'POST' }),
  renderCode: (steps: WorkflowStep[]) =>
    req<{ code: string }>('/api/workflows/render-code', {
      method: 'POST',
      body: JSON.stringify({ steps }),
    }),
  syncCode: (code: string, existing_steps: WorkflowStep[] = []) =>
    req<{ ok: boolean; steps: WorkflowStep[]; error?: string | null; line?: number | null }>('/api/workflows/sync-code', {
      method: 'POST',
      body: JSON.stringify({ code, existing_steps }),
    }),
  testSingleStep: (step: WorkflowStep, variables: Record<string, any>, settings: WorkflowSettings) =>
    req<{ ok: boolean; duration_ms: number; result?: any; error?: string; logs: any[] }>('/api/workflows/test-step', {
      method: 'POST',
      body: JSON.stringify({ step, variables, settings }),
    }),
  diagnoseDraft: (wf: Partial<Workflow>, workflowId = '') =>
    req<WorkflowDiagnosis>(`/api/workflows/diagnose?workflow_id=${encodeURIComponent(workflowId)}`, {
      method: 'POST',
      body: JSON.stringify({
        name: wf.name || 'draft',
        description: wf.description || '',
        category: wf.category || '自定义',
        tags: wf.tags || [],
        mode: wf.mode || 'steps',
        steps: wf.steps || [],
        script_code: wf.script_code || '',
        variables: wf.variables || {},
        settings: wf.settings,
      }),
    }),

  // Runs, Queue & Live Debugger Controls
  listRuns: (limit = 60, workflowId?: string) =>
    req<RunRecord[]>(`/api/runs?limit=${limit}${workflowId ? `&workflow_id=${workflowId}` : ''}`),
  getRun: (id: string) => req<RunRecord>(`/api/runs/${id}`),
  deleteRun: (id: string) => req<{ ok: boolean }>(`/api/runs/${id}`, { method: 'DELETE' }),
  stopRun: (id: string) => req<{ ok: boolean }>(`/api/runs/${id}/stop`, { method: 'POST' }),
  pauseRun: (id: string) => req<{ ok: boolean }>(`/api/runs/${id}/pause`, { method: 'POST' }),
  resumeRun: (id: string) => req<{ ok: boolean }>(`/api/runs/${id}/resume`, { method: 'POST' }),
  stepOverRun: (id: string) => req<{ ok: boolean }>(`/api/runs/${id}/step-over`, { method: 'POST' }),
  retryStepRun: (id: string) => req<{ ok: boolean }>(`/api/runs/${id}/retry-step`, { method: 'POST' }),
  skipStepRun: (id: string) => req<{ ok: boolean }>(`/api/runs/${id}/skip-step`, { method: 'POST' }),
  takeoverRecordRun: (id: string) => req<{ ok: boolean }>(`/api/runs/${id}/takeover-record`, { method: 'POST' }),
  restoreStudioForRun: (id: string) => req<{ ok: boolean }>(`/api/runs/${id}/restore-studio`, { method: 'POST' }),
  getQueue: () => req<ExecutionQueueInfo>('/api/runs/queue'),
  cancelQueuedRun: (id: string) => req<{ ok: boolean }>(`/api/runs/${id}/cancel-queue`, { method: 'POST' }),
  boostQueuedRun: (id: string) => req<{ ok: boolean }>(`/api/runs/${id}/boost-priority`, { method: 'POST' }),
  stopAllRuns: () => req<{ stopped: number }>('/api/runs/stop-all', { method: 'POST' }),
  getStats: () => req<DashboardStats>('/api/runs/stats'),

  // Human-in-the-Loop Approvals
  listApprovals: (status?: string) => req<ApprovalItem[]>(`/api/approvals${status ? `?status=${status}` : ''}`),
  resolveApproval: (
    id: string,
    payload: {
      approved?: boolean
      text?: string
      choice?: string
      click_norm_x?: number
      click_norm_y?: number
      extra_vars?: Record<string, any>
    }
  ) => req<ApprovalItem>(`/api/approvals/${id}/resolve`, { method: 'POST', body: JSON.stringify(payload) }),
  deleteApproval: (id: string) => req<{ ok: boolean }>(`/api/approvals/${id}`, { method: 'DELETE' }),
  createDemoApproval: () => req<ApprovalItem>('/api/approvals/test-demo', { method: 'POST' }),

  // Consumable & Cycle Data Pools
  listPools: () => req<DataPool[]>('/api/pools'),
  getPool: (id: string) => req<DataPool>(`/api/pools/${encodeURIComponent(id)}`),
  createPool: (data: { name: string; description?: string; mode?: string; initial_items?: any[] }) =>
    req<DataPool>('/api/pools', { method: 'POST', body: JSON.stringify(data) }),
  updatePool: (id: string, data: { name?: string; description?: string; mode?: string }) =>
    req<DataPool>(`/api/pools/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(data) }),
  deletePool: (id: string) => req<{ ok: boolean }>(`/api/pools/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  pushPoolItems: (id: string, payload: { items?: any[]; bulk_text?: string; parse_json_lines?: boolean }) =>
    req<{ added: number; pool: DataPool }>(`/api/pools/${encodeURIComponent(id)}/push`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  popPoolItem: (id: string) => req<{ empty: boolean; item: any }>(`/api/pools/${encodeURIComponent(id)}/pop`, { method: 'POST' }),
  resetPool: (id: string) => req<DataPool>(`/api/pools/${encodeURIComponent(id)}/reset`, { method: 'POST' }),
  clearPoolConsumed: (id: string) => req<DataPool>(`/api/pools/${encodeURIComponent(id)}/clear-consumed`, { method: 'POST' }),
  deletePoolItem: (itemId: string) => req<{ ok: boolean }>(`/api/pools/items/${itemId}`, { method: 'DELETE' }),

  // Schedules
  listSchedules: () => req<Schedule[]>('/api/schedules'),
  createSchedule: (data: Partial<Schedule>) =>
    req<Schedule>('/api/schedules', { method: 'POST', body: JSON.stringify(data) }),
  updateSchedule: (id: string, data: Partial<Schedule>) =>
    req<Schedule>(`/api/schedules/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteSchedule: (id: string) => req<{ ok: boolean }>(`/api/schedules/${id}`, { method: 'DELETE' }),
  cronPreview: (cron_expr: string, count = 5) =>
    req<{ valid: boolean; next_times: string[]; error?: string }>('/api/schedules/cron-preview', {
      method: 'POST',
      body: JSON.stringify({ cron_expr, count }),
    }),

  // Native Tools, Recorder, Floating Toolbox & Mobile Info
  pickPoint: (opts?: { window_title?: string; hwnd?: number; process_pattern?: string; auto_hide_studio?: boolean }) =>
    req<PickPointResult>('/api/tools/pick-point', {
      method: 'POST',
      body: JSON.stringify(opts || {}),
    }),
  pickDesktopControl: (opts?: { window_title?: string; hwnd?: number; process_pattern?: string; auto_hide_studio?: boolean }) =>
    req<PickPointResult>('/api/tools/pick-control', {
      method: 'POST',
      body: JSON.stringify(opts || {}),
    }),
  cropRegion: (
    save_as_template = true,
    name = '',
    opts?: { window_title?: string; hwnd?: number; auto_hide_studio?: boolean }
  ) =>
    req<any>('/api/tools/crop-region', {
      method: 'POST',
      body: JSON.stringify({ save_as_template, name, ...(opts || {}) }),
    }),
  recorderStatus: () => req<any>('/api/tools/recorder/status'),
  recorderStart: (opts: RecorderStartOptions = {}) =>
    req<any>('/api/tools/recorder/start', { method: 'POST', body: JSON.stringify(opts) }),
  recorderPause: () => req<any>('/api/tools/recorder/pause', { method: 'POST' }),
  recorderResume: () => req<any>('/api/tools/recorder/resume', { method: 'POST' }),
  recorderScope: (branch: 'main' | 'then' | 'else', step_id = '', label = '') =>
    req<any>('/api/tools/recorder/scope', {
      method: 'POST',
      body: JSON.stringify({ branch, step_id, label }),
    }),
  recorderStop: (discard = false) =>
    req<{ recording: boolean; steps: WorkflowStep[]; step_count: number; workflow?: Workflow }>(
      `/api/tools/recorder/stop?discard=${discard}`,
      { method: 'POST' }
    ),
  health: () => req<{ status: string; version: string; desktop_interactive?: boolean; visible_windows?: number; is_admin?: boolean }>('/api/health'),
  toolboxOpen: (workflow_id = '') =>
    req<{ open: boolean }>('/api/tools/toolbox/open', { method: 'POST', body: JSON.stringify({ workflow_id }) }),
  toolboxClose: () => req<{ open: boolean }>('/api/tools/toolbox/close', { method: 'POST' }),
  mobileInfo: () => req<MobileInfo>('/api/tools/mobile-info'),
  tunnelStart: () => req<{ running: boolean; public_url: string; mobile_info: MobileInfo }>('/api/tools/tunnel/start', { method: 'POST' }),
  tunnelStop: () => req<{ running: boolean; public_url: string; mobile_info: MobileInfo }>('/api/tools/tunnel/stop', { method: 'POST' }),
  relayConnect: (relay_url?: string, secret?: string) =>
    req<any>('/api/tools/relay/connect', { method: 'POST', body: JSON.stringify({ relay_url, secret }) }),
  relayDisconnect: () => req<any>('/api/tools/relay/disconnect', { method: 'POST' }),

  listWindows: () => req<WindowInfo[]>('/api/tools/windows'),
  inspectUIATree: (hwnd: number, maxDepth = 4) => req<UIANode>(`/api/tools/uia/tree/${hwnd}?max_depth=${maxDepth}`),
  screenPreview: (windowTitle = '') =>
    req<{ data_url: string; orig_width: number; orig_height: number; offset_x: number; offset_y: number; scale: number }>(
      `/api/tools/screen-preview?window_title=${encodeURIComponent(windowTitle)}`
    ),
  testImageMatch: (payload: { template: string; confidence: number; window_title?: string; grayscale?: boolean; multi_scale?: boolean }) =>
    req<{ found: boolean; matches: any[] }>('/api/tools/vision/match-test', { method: 'POST', body: JSON.stringify(payload) }),
  ocrScan: (payload: { window_title?: string; min_confidence?: number }) =>
    req<{ count: number; items: any[] }>('/api/tools/vision/ocr-scan', { method: 'POST', body: JSON.stringify(payload) }),
  cdpStatus: (cdp_url = 'http://127.0.0.1:9222') =>
    req<CDPStatus>(`/api/tools/browser/cdp-status?cdp_url=${encodeURIComponent(cdp_url)}`),
  launchCDP: (payload: { channel?: string; port?: number; use_dedicated_profile?: boolean; start_url?: string }) =>
    req<CDPStatus>('/api/tools/browser/launch-cdp', { method: 'POST', body: JSON.stringify(payload) }),
  pickWebElement: (cdp_url = 'http://127.0.0.1:9222', tab_index?: number) =>
    req<any>('/api/tools/browser/pick-element', { method: 'POST', body: JSON.stringify({ cdp_url, tab_index }) }),
  verifyWebSelector: (payload: {
    cdp_url?: string
    tab_index?: number | null
    selector: string
    parent_selector?: string
    parent_index?: number | null
  }) =>
    req<{
      ok: boolean
      reason?: string
      matched: number
      visible?: boolean
      clickable?: boolean
      in_viewport?: boolean
      occluder?: string
      tag?: string
      text?: string
      scope?: string
    }>('/api/tools/browser/verify-selector', { method: 'POST', body: JSON.stringify(payload) }),
  detectionReport: (cdp_url = 'http://127.0.0.1:9222', tab_index?: number) =>
    req<{
      score: number
      risks: string[]
      signals: Record<string, any>
      mode?: string
      human_level?: string
      stealth_level?: string
    }>('/api/tools/browser/detection-report', { method: 'POST', body: JSON.stringify({ cdp_url, tab_index }) }),
  pickSimilarWebElements: (cdp_url = 'http://127.0.0.1:9222', tab_index?: number) =>
    req<{
      cancelled: boolean
      selector?: string
      count?: number
      sample_texts?: string[]
      url?: string
      title?: string
    }>('/api/tools/browser/pick-similar', { method: 'POST', body: JSON.stringify({ cdp_url, tab_index }) }),
  previewListItems: (payload: Record<string, any>) =>
    req<{
      ok: boolean
      count: number
      pass_count?: number
      filtered_count?: number
      samples?: string[]
      first_xy?: number[] | null
      items?: Array<{
        index: number
        text?: string
        href?: string
        id?: string
        name?: string
        attrs?: Record<string, string>
        pass?: boolean
      }>
      highlighted?: boolean
      filter_desc?: string
      tab?: { index: number; url: string; title: string }
      detail?: string
    }>('/api/tools/list/preview', { method: 'POST', body: JSON.stringify(payload) }),

  listBrowserTabs: (cdp_url = 'http://127.0.0.1:9222') =>
    req<{ ok: boolean; tabs: Array<{ index: number; title: string; url: string; active: boolean }>; count: number; detail?: string }>(
      `/api/tools/browser/tabs?cdp_url=${encodeURIComponent(cdp_url)}`
    ),

  pickListWeb: (payload: {
    cdp_url?: string
    tab_index?: number | null
    tab_match?: string
    mode?: 'items' | 'inner'
    selector?: string
  }) =>
    req<{
      cancelled: boolean
      mode?: string
      selector?: string
      count?: number
      empty_count?: number
      inner_selector?: string
      inner_count?: number
      missing_count?: number
      sample_texts?: string[]
      items?: Array<{ index: number; text: string; href: string; did: string; attrs: Record<string, string> }>
      url?: string
      title?: string
      tab?: { index: number; url: string; title: string }
    }>('/api/tools/list/pick-web', { method: 'POST', body: JSON.stringify(payload) }),

  pickListDesktop: (payload: { window_title?: string; hwnd?: number; process_pattern?: string; auto_hide_studio?: boolean }) =>
    req<{
      cancelled: boolean
      error?: string
      control_type?: string
      class_name?: string
      automation_id?: string
      container?: { control_type?: string; class_name?: string; automation_id?: string }
      item_rect?: Record<string, number>
      count?: number
      samples?: Array<{ text: string; name: string; control_type: string; automation_id: string; rect: Record<string, number> }>
      rects?: Array<Record<string, number>>
      window?: { hwnd: number; title: string }
    }>('/api/tools/list/pick-desktop', { method: 'POST', body: JSON.stringify(payload) }),

  // Vault & Global Config
  listVariables: () => req<VariableItem[]>('/api/vault/variables'),

  // Standard Blueprint Cases Gallery
  listBlueprints: () => req<BlueprintCase[]>('/api/blueprints'),
  installBlueprint: (id: string) =>
    req<{ workflow: Workflow; pool_created: boolean; pool_name: string }>(`/api/blueprints/${encodeURIComponent(id)}/install`, {
      method: 'POST',
    }),
  installAllBlueprints: () =>
    req<{ installed: any[]; skipped: string[]; count: number }>('/api/blueprints/install-all', {
      method: 'POST',
    }),
  upsertVariable: (item: VariableItem) =>
    req<VariableItem>('/api/vault/variables', { method: 'POST', body: JSON.stringify(item) }),
  deleteVariable: (key: string) => req<{ ok: boolean }>(`/api/vault/variables/${encodeURIComponent(key)}`, { method: 'DELETE' }),
  listTemplates: () => req<TemplateAsset[]>('/api/vault/templates'),
  uploadTemplate: async (file: File, name: string) => {
    const fd = new FormData()
    fd.append('file', file)
    fd.append('name', name)
    const res = await fetch('/api/vault/templates/upload', { method: 'POST', body: fd })
    if (!res.ok) throw new Error('上传失败')
    return res.json() as Promise<TemplateAsset>
  },
  deleteTemplate: (id: string) => req<{ ok: boolean }>(`/api/vault/templates/${id}`, { method: 'DELETE' }),
  getConfig: () => req<GlobalConfig>('/api/vault/config'),
  saveConfig: (cfg: GlobalConfig) => req<GlobalConfig>('/api/vault/config', { method: 'PUT', body: JSON.stringify(cfg) }),
  testAI: () => req<{ ok: boolean; reply?: string; error?: string }>('/api/vault/config/test-ai', { method: 'POST' }),
  checkUpdate: (force = false) => req<UpdateCheckResult>(`/api/updates/check?force=${force ? 'true' : 'false'}`),
  updateProgress: () => req<UpdateDownloadProgress>('/api/updates/progress'),
  startUpdateInstall: (payload: { download_url?: string; filename?: string; sha256?: string; auto_launch?: boolean }) =>
    req<UpdateDownloadProgress>('/api/updates/download-and-install', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  envCheck: () => req<EnvCheckResult>('/api/tools/env-check'),
  setAutostart: (enabled: boolean) =>
    req<{ enabled: boolean; command?: string }>('/api/tools/autostart', {
      method: 'POST',
      body: JSON.stringify({ enabled }),
    }),
  allowLanFirewall: () => req<{ ok: boolean; detail: string }>('/api/tools/firewall/allow-lan', { method: 'POST' }),
}

export function createEventSocket(onEvent: (evt: { type: string; data: any }) => void): WebSocket {
  const pin = getStoredPin()
  const qs = pin ? `?pin=${encodeURIComponent(pin)}` : ''
  const base = resolveApiBase()
  let wsUrl = ''
  if (base.startsWith('http://') || base.startsWith('https://')) {
    wsUrl = base.replace(/^http/, 'ws') + `/ws/events${qs}`
  } else {
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    wsUrl = `${proto}//${window.location.host}${base}/ws/events${qs}`
  }
  const ws = new WebSocket(wsUrl)
  ws.onmessage = (ev) => {
    try {
      const parsed = JSON.parse(ev.data)
      onEvent(parsed)
    } catch {
      // ignore
    }
  }
  return ws
}
