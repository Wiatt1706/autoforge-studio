import { clientRoute } from '../runtime'

export function isRelayEndpoint(baseUrl: string) {
  return /\/d\/[^/?#]+\/?$/.test(baseUrl)
}

// The launch URL is scrubbed before mounting React. Hand its one-time
// authorization to the lazy mobile bundle once, including under StrictMode.
let invitation=''
export function setInvitation(code:string){invitation=code}
export function takeInvitation(){
  const code=invitation
  invitation=''
  return code
}

const PIN_KEY = 'autoforge_mobile_pin' + clientRoute.relay
const HOSTS_KEY = 'autoforge_mobile_hosts'
const ACTIVE_HOST_KEY = 'autoforge_active_host_id' + clientRoute.relay
// Another PWA tab may select a different computer. Keep requests and remote
// control bound to the computer selected in this tab until it switches.
let selectedHost: SavedPCHost | null | undefined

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
  if (selectedHost) selectedHost = hosts.find(host => host.id === selectedHost?.id) ?? null
  try {
    localStorage.setItem(HOSTS_KEY, JSON.stringify(hosts))
  } catch {}
}

export function getActiveHost(): SavedPCHost | null {
  if (!clientRoute.mobile) return null
  if (selectedHost !== undefined) return selectedHost
  try {
    const id = localStorage.getItem(ACTIVE_HOST_KEY)
    if (!id) return null
    return listSavedHosts().find((h) => h.id === id) || null
  } catch {
    return null
  }
}

export function setActiveHost(id: string | null, host?: SavedPCHost): void {
  if (!clientRoute.mobile) return
  selectedHost = host ?? (id ? listSavedHosts().find(item => item.id === id) ?? null : null)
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
  return clientRoute.relay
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
  if (!clientRoute.mobile) return ''
  if (host) return host.pin || ''
  return getBrowserPin()
}

export function getBrowserPin(): string {
  try {
    return localStorage.getItem(PIN_KEY) || ''
  } catch {
    return ''
  }
}

export function setBrowserPin(pin: string): void {
  try {
    if (pin) localStorage.setItem(PIN_KEY, pin)
    else localStorage.removeItem(PIN_KEY)
  } catch {}
}

export function setStoredPin(pin: string): void {
  if (!clientRoute.mobile) return
  try {
    const clean = pin.trim()
    const activeId = getActiveHost()?.id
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
      if (changed) return saveHostsList(next)
    }
    setBrowserPin(clean)
  } catch {
    // ignore
  }
}
