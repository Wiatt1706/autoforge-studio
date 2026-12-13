export interface ParsedPairing {
  baseUrl: string
  pin: string
  grant?: string
  name: string
}

// Older, standalone desktop QR codes can still be imported.
export const readDesktopQr = (text:string) => /^RFD1:([A-HJ-NP-Z2-9]{20})$/.exec(text.trim())?.[1]

function normalizeHostUrl(raw: string): string {
  let s = raw.trim()
  if (!s) return ''
  if (!/^https?:\/\//i.test(s)) {
    const isPrivateLan =
      /^(192\.168\.|10\.|172\.(1[6-9]|2\d|3[01])\.|127\.|localhost)/i.test(s) ||
      s.includes(':18765')
    if (isPrivateLan && !s.includes(':') && !s.includes('/')) {
      s = `http://${s}:18765`
    } else {
      s = `${isPrivateLan ? 'http://' : 'https://'}${s}`
    }
  }
  return s
}

/**
 * Universal 1-string pairing parser supporting:
 *  1. Full QR/copied URL: `http://192.168.1.3:18765/mobile?pin=809229&name=公司电脑`
 *  2. Compact token: `AF1:<base64url({u, p, n})>`
 *  3. Quick shorthand: `192.168.1.3 809229` or `192.168.1.3:18765#809229`
 *  4. Plain LAN IP or Relay URL: `192.168.1.3` / `https://relay.xxx.com/d/pc_xxxx`
 */
export function parsePairingString(input: string, fallbackName = ''): ParsedPairing | null {
  const text = (input || '').trim()
  if (!text || /^RFD1:/i.test(text)) return null

  // 1. Compact AF1 token
  if (/^AF1:/i.test(text)) {
    try {
      const b64 = text.slice(4).replace(/-/g, '+').replace(/_/g, '/')
      const decoded = decodeURIComponent(escape(atob(b64)))
      const obj = JSON.parse(decoded)
      const u = normalizeHostUrl(String(obj.u || obj.url || ''))
      if (!u) return null
      return {
        baseUrl: u.replace(/\/+$/, '').replace(/\/mobile$/, ''),
        pin: String(obj.p || obj.pin || '').trim(),
        name: String(obj.n || obj.name || fallbackName || '').trim() || u.replace(/^https?:\/\//, '').slice(0, 22),
      }
    } catch {
      // fall through
    }
  }

  // Extract URL if user pasted a multi-word chat message containing a link
  const urlMatch = text.match(/https?:\/\/[^\s"'<>]+/i)
  let rawAddr = urlMatch ? urlMatch[0] : text
  let pin = ''
  let name = fallbackName.trim()

  // Handle shorthand `192.168.1.3 809229` or `192.168.1.3#809229`
  if (!urlMatch) {
    const shortMatch = rawAddr.match(/^([^\s#]+)(?:[\s#]+(\d{4,12}))$/)
    if (shortMatch) {
      rawAddr = shortMatch[1]
      pin = shortMatch[2]
    }
  }

  const normalized = normalizeHostUrl(rawAddr)
  if (!normalized) return null

  try {
    const u = new URL(normalized)
    if (!['http:', 'https:'].includes(u.protocol) || u.username || u.password) return null
    const fragment = new URLSearchParams(u.hash.slice(1))
    const grant = readDesktopQr(fragment.get('desktop') || '')
    const qPin = fragment.get('pin') || u.searchParams.get('pin')
    const qName = u.searchParams.get('name')
    if (qPin && !pin) pin = qPin.trim()
    if (qName && !name) name = qName.trim()
    const cleanBase = `${u.origin}${u.pathname}`.replace(/\/+$/, '').replace(/\/mobile$/, '')
    return {
      baseUrl: cleanBase,
      grant,
      pin,
      name: name || cleanBase.replace(/^https?:\/\//, '').slice(0, 22),
    }
  } catch {
    const cleanBase = normalized.replace(/\/+$/, '').replace(/\/mobile$/, '')
    return {
      baseUrl: cleanBase,
      pin,
      name: name || cleanBase.replace(/^https?:\/\//, '').slice(0, 22),
    }
  }
}

export function buildUniversalPairingLink(mobileUrl: string, deviceName?: string, grant?: string): string {
  if (!mobileUrl) return ''
  try {
    const u = new URL(mobileUrl)
    if (deviceName && !u.searchParams.get('name')) {
      u.searchParams.set('name', deviceName)
    }
    // Fragments stay out of HTTP requests and server logs. Never persist
    // this URL as a host or pass it to the workbench API.
    const fragment = new URLSearchParams()
    const pin = u.searchParams.get('pin')
    if (pin) fragment.set('pin', pin)
    u.searchParams.delete('pin')
    if (grant) fragment.set('desktop', 'RFD1:' + grant)
    u.hash = fragment.toString()
    return u.toString()
  } catch {
    return ''
  }
}
