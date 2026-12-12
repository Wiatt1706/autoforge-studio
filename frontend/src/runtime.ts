export function resolveClientRoute(path: string, search: string, native: boolean) {
  const match = path.match(/^(\/d\/[^/]+)?\/mobile\/?$/)
  const mobile = native || !!match || new URLSearchParams(search).get('client') === 'mobile'
  const relay = mobile ? path.match(/^\/d\/[^/]+(?=\/|$)/)?.[0] ?? '' : ''
  return { mobile, native, relay }
}

export function isCapacitorNative(): boolean {
  const cap = (window as any).Capacitor
  return !!(cap?.isNativePlatform?.() || cap?.platform === 'android' || cap?.platform === 'ios')
}

export const clientRoute = resolveClientRoute(location.pathname, location.search, isCapacitorNative())
