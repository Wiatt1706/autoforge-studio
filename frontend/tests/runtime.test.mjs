import test from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'vite'

const storage = new Map()
globalThis.localStorage = {
  getItem: key => storage.get(key) ?? null,
  setItem: (key, value) => storage.set(key, value),
  removeItem: key => storage.delete(key),
}
globalThis.window = {}
globalThis.location = new URL('http://localhost/')
const server = await createServer({ configFile: false, optimizeDeps: { noDiscovery: true }, server: { middlewareMode: true, hmr: false } })
const { resolveClientRoute, clientRoute } = await server.ssrLoadModule('/src/runtime.ts')
const connection = await server.ssrLoadModule('/src/api/connection.ts')
await server.close()

test('exact routes, native shell and legacy query select the correct client', () => {
  for (const path of ['/', '/mobile-tools', '/help/mobile', '/d/abc/mobile-old']) {
    assert.equal(resolveClientRoute(path, '', false).mobile, false)
  }
  for (const path of ['/mobile', '/mobile/', '/d/pc_42/mobile']) {
    assert.equal(resolveClientRoute(path, '', false).mobile, true)
  }
  assert.equal(resolveClientRoute('/d/pc_42/mobile', '', false).relay, '/d/pc_42')
  assert.equal(resolveClientRoute('/', '?client=mobile', false).mobile, true)
  assert.equal(resolveClientRoute('/', '', true).mobile, true)
})

test('mobile host and PIN never change the desktop API or media target', () => {
  clientRoute.mobile = true
  connection.setStoredPin('direct')
  connection.saveHostsList([{ id: 'a', baseUrl: 'https://remote/mobile/', pin: '' }])
  connection.setActiveHost('a')
  assert.equal(connection.getStoredPin(), '')
  connection.setStoredPin('paired')
  assert.equal(connection.resolveMediaUrl('/media/test'), 'https://remote/media/test?pin=paired')
  clientRoute.mobile = false
  assert.equal(connection.getStoredPin(), '')
  assert.equal(connection.resolveApiBase(), '')
  assert.equal(connection.resolveMediaUrl('/media/test'), '/media/test')
  clientRoute.mobile = true
  connection.setActiveHost(null)
  assert.equal(connection.getStoredPin(), 'direct')
})
