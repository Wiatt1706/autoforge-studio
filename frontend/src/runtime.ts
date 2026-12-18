export function resolveClientRoute(path: string, search: string, native: boolean) {
  const match = path.match(/^(\/d\/[^/]+)?\/mobile\/?$/)
  const qs = new URLSearchParams(search)
  const mobile = native || !!match || qs.get('client') === 'mobile'
  const relay = mobile ? path.match(/^\/d\/[^/]+(?=\/|$)/)?.[0] ?? '' : ''
  const spotlight = !mobile && qs.get('spotlight') === '1'
  const hud = !mobile && !spotlight && qs.get('hud') === '1'
  const runo = !mobile && !spotlight && !hud && qs.get('runo') === '1'
  return { mobile, native, relay, spotlight, hud, runo }
}

export function isCapacitorNative(): boolean {
  const cap = (window as any).Capacitor
  return !!(cap?.isNativePlatform?.() || cap?.platform === 'android' || cap?.platform === 'ios')
}

export const clientRoute = resolveClientRoute(location.pathname, location.search, isCapacitorNative())
