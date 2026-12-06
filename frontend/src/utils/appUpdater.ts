import {
  APP_VERSION,
  EDGE_UPDATE_API,
  GITHUB_RELEASES_API,
  LATEST_MANIFEST_URL,
  RELEASES_PAGE_URL,
} from '../constants/release'

const DISMISSED_KEY = 'autoforge_dismissed_update_ver'

export interface MobileUpdateInfo {
  currentVersion: string
  latestVersion: string
  hasUpdate: boolean
  notes: string
  releasedAt: string
  apkUrl: string
  apkFilename: string
  apkSizeBytes: number
  releasePage: string
  status: 'ok' | 'no_release' | 'offline'
  error?: string
}

export function parseSemver(v: string): [number, number, number] {
  const clean = (v || '').trim().replace(/^[vV]/, '')
  const m = clean.match(/^(\d+)(?:\.(\d+))?(?:\.(\d+))?/)
  if (!m) return [0, 0, 0]
  return [Number(m[1] || 0), Number(m[2] || 0), Number(m[3] || 0)]
}

export function isNewerVersion(remote: string, local: string = APP_VERSION): boolean {
  const r = parseSemver(remote)
  const l = parseSemver(local)
  for (let i = 0; i < 3; i++) {
    if (r[i] > l[i]) return true
    if (r[i] < l[i]) return false
  }
  return false
}

export function getDismissedVersion(): string {
  try {
    return localStorage.getItem(DISMISSED_KEY) || ''
  } catch {
    return ''
  }
}

export function dismissVersion(ver: string): void {
  try {
    localStorage.setItem(DISMISSED_KEY, ver)
  } catch {}
}

/**
 * Checks directly against GitHub Releases API (and latest.json fallback) from the phone.
 * Works over 4G/5G/Wi-Fi even when the user's private PC is offline!
 */
export async function checkMobileAppUpdate(): Promise<MobileUpdateInfo> {
  const base: MobileUpdateInfo = {
    currentVersion: APP_VERSION,
    latestVersion: APP_VERSION,
    hasUpdate: false,
    notes: '',
    releasedAt: '',
    apkUrl: '',
    apkFilename: '',
    apkSizeBytes: 0,
    releasePage: RELEASES_PAGE_URL,
    status: 'no_release',
  }

  // 1. Primary: Vercel Edge cached /api/latest (fast in China, CORS-ready, zero GitHub 60/hr rate limit!)
  try {
    const res = await fetch(EDGE_UPDATE_API)
    if (res.ok) {
      const m = await res.json()
      const ver = String(m?.version || '').replace(/^[vV]/, '')
      if (ver && m?.ready !== false) {
        return {
          ...base,
          latestVersion: ver,
          hasUpdate: isNewerVersion(ver, APP_VERSION),
          notes: String(m?.notes || ''),
          releasedAt: String(m?.released_at || ''),
          apkUrl: String(m?.android?.url || ''),
          apkFilename: String(m?.android?.filename || `AutoForge-Companion-${ver}.apk`),
          apkSizeBytes: Number(m?.android?.size_bytes || 0),
          releasePage: String(m?.release_page || RELEASES_PAGE_URL),
          status: 'ok',
        }
      }
    }
  } catch {
    // Fallback below
  }

  // 2. Fallback: GitHub Releases REST API (CORS-enabled natively by api.github.com)
  try {
    const res = await fetch(GITHUB_RELEASES_API, {
      headers: { Accept: 'application/vnd.github+json' },
    })
    if (res.ok) {
      const rel = await res.json()
      const tag = String(rel?.tag_name || '').replace(/^[vV]/, '')
      if (tag) {
        const assets: any[] = Array.isArray(rel?.assets) ? rel.assets : []
        const apk = assets.find((a) => String(a?.name || '').toLowerCase().endsWith('.apk'))
        return {
          ...base,
          latestVersion: tag,
          hasUpdate: isNewerVersion(tag, APP_VERSION),
          notes: String(rel?.body || ''),
          releasedAt: String(rel?.published_at || ''),
          apkUrl: String(apk?.browser_download_url || ''),
          apkFilename: String(apk?.name || `AutoForge-Companion-${tag}.apk`),
          apkSizeBytes: Number(apk?.size || 0),
          releasePage: String(rel?.html_url || RELEASES_PAGE_URL),
          status: 'ok',
        }
      }
    }
  } catch {
    // Fallback below
  }

  // 2. Fallback to latest.json
  try {
    const res = await fetch(LATEST_MANIFEST_URL)
    if (res.ok) {
      const m = await res.json()
      const ver = String(m?.version || '').replace(/^[vV]/, '')
      if (ver) {
        return {
          ...base,
          latestVersion: ver,
          hasUpdate: isNewerVersion(ver, APP_VERSION),
          notes: String(m?.notes || ''),
          releasedAt: String(m?.released_at || ''),
          apkUrl: String(m?.android?.url || ''),
          apkFilename: String(m?.android?.filename || `AutoForge-Companion-${ver}.apk`),
          apkSizeBytes: Number(m?.android?.size_bytes || 0),
          status: 'ok',
        }
      }
    }
  } catch (e: any) {
    return { ...base, status: 'offline', error: String(e?.message || '网络连接失败') }
  }

  return base
}
