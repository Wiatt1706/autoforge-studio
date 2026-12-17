import test from 'node:test'
import assert from 'node:assert/strict'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

globalThis.window = {}
globalThis.location = new URL('http://localhost/?lang=zh')
globalThis.document = { documentElement: {} }

const server = await createServer({
  configFile: false,
  esbuild: { jsx: 'automatic' },
  optimizeDeps: { noDiscovery: true },
  server: { middlewareMode: true, hmr: false },
})
const { readChat } = await server.ssrLoadModule('/src/api/chatStream.ts')
const { api } = await server.ssrLoadModule('/src/api/client.ts')
const { AssistantText } = await server.ssrLoadModule('/src/components/ui/AssistantText.tsx')
await server.close()

const headers = { 'Content-Type': 'application/x-ndjson; charset=utf-8' }
const ndjson = body => new Response(body, { headers })
const encode = value => new TextEncoder().encode(value)
const delta = text => ({ type: 'delta', text })
const result = { reply: '最终答复', workflow: null, artifacts: { created_tables: [] } }
const finalLine = JSON.stringify({ type: 'result', result })

test('decodes UTF-8 across arbitrary byte splits, CRLF, heartbeats and an unterminated final line', async () => {
  const updates = [delta('你好🌱\n**进度**'), { type: 'tool', name: 'list_tables' }, { type: 'reset' }, delta('答复')]
  const bytes = encode([...updates.map(u => JSON.stringify(u)), finalLine].join('\r\n\n  \n'))
  const response = ndjson(new ReadableStream({
    start(controller) {
      for (const byte of bytes) controller.enqueue(Uint8Array.of(byte))
      controller.close()
    },
  }))
  const seen = []
  assert.deepEqual(await readChat(response, u => seen.push(u)), result)
  assert.deepEqual(seen, updates)
})

test('delivers the first delta before the server can finish and releases the reader after result', { timeout: 3000 }, async () => {
  let sender
  let cancelled = false
  const response = ndjson(new ReadableStream({
    start(controller) {
      sender = controller
      sender.enqueue(encode(JSON.stringify(delta('先到')) + '\n'))
    },
    cancel() { cancelled = true },
  }))
  // Only a live incremental callback can unblock this simulated server.
  const reply = await readChat(response, event => {
    assert.deepEqual(event, delta('先到'))
    sender.enqueue(encode(finalLine + '\n'))
  })
  assert.deepEqual(reply, result)
  assert.equal(cancelled, true)
  assert.equal(response.body.locked, false)
})

test('accepts legacy JSON, empty local replies and webviews without a streaming reader', async () => {
  const local = { reply: '', commands: [{ kind: 'select' }] }
  assert.deepEqual(await readChat(Response.json(local), assert.fail, undefined, assert.fail), local)
  const buffered = { headers: new Headers(headers), body: null, text: async () => finalLine }
  assert.deepEqual(await readChat(buffered, assert.fail), result)
})

test('malformed data, missing final event and transport errors never become successful replies', async () => {
  for (const body of ['\n', 'not-json\n', '{"type":"delta","text":"部分"}\n', '{"type":"result","result":{}}']) {
    await assert.rejects(readChat(ndjson(body), () => {}), /中断/)
  }
  const failed = ndjson(new ReadableStream({ start(c) { c.error(new TypeError('Failed to fetch')) } }))
  await assert.rejects(readChat(failed, assert.fail), /中断/)
  const error = JSON.stringify({ type: 'error', detail: '请先配置模型', status: 409 })
  await assert.rejects(readChat(ndjson(error + '\n' + finalLine), assert.fail), { status: 409, message: '请先配置模型' })
})

test('relay polls only the cursor and sends the PIN only as a header', async t => {
  const requests = []
  const target = { baseUrl: 'https://relay.example/d/pc1', pin: 'test-pin' }
  const responses = [
    Response.json({ stream_id: 'private-cursor' }),
    ndjson('\n'),
    ndjson(JSON.stringify(delta('片段')) + '\n'),
    ndjson(finalLine),
  ]
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    requests.push({ url, method: init.method, headers: init.headers, body: JSON.parse(init.body) })
    return responses.shift()
  })
  const updates = []
  const reply = await api.architectWorkspace('创建测试表', [], undefined, true, { home: true }, target, u => updates.push(u))
  assert.deepEqual(reply, result)
  assert.deepEqual(updates, [delta('片段')])
  assert.equal(requests.length, 4)
  const [first, ...polls] = requests
  assert.equal(first.url, target.baseUrl + '/api/workflows/architect')
  assert.equal(first.body.prompt, '创建测试表')
  assert.equal(first.body.stream, true)
  assert.equal(first.body.relay_stream, true)
  for (const request of requests) {
    assert.equal(request.method, 'POST')
    assert.equal(request.headers['X-AutoForge-Pin'], target.pin)
    assert.ok(!request.url.includes(target.pin) && !request.url.includes('private-cursor'))
  }
  for (const request of polls) {
    assert.equal(request.url, first.url + '/poll')
    assert.deepEqual(request.body, { stream_id: 'private-cursor', cancel: false })
  }
})

test('abort stops a partial relay answer and uses a fresh signal for the single cancel request', async t => {
  const abort = new AbortController()
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    const body = JSON.parse(init.body)
    calls.push({ body, signal: init.signal })
    if (body.prompt) return Response.json({ stream_id: 'cursor' })
    if (body.cancel) return ndjson('\n')
    return ndjson(JSON.stringify(delta('片段')) + '\n' + finalLine + '\n')
  })
  await assert.rejects(api.architectWorkspace('只请求一次', [], abort.signal, true, undefined,
    { baseUrl: 'https://relay.example/d/pc1', pin: '' }, () => abort.abort()), { name: 'AbortError' })
  assert.equal(calls.length, 3)
  assert.deepEqual(calls[2].body, { stream_id: 'cursor', cancel: true })
  assert.equal(calls[2].signal.aborted, false)
})

test('a broken relay cancels once and does not resubmit a command', async () => {
  const calls = []
  const poll = async (id, cancel) => {
    calls.push([id, cancel])
    throw new TypeError('Failed to fetch')
  }
  await assert.rejects(readChat(Response.json({ stream_id: 'cursor' }), assert.fail, undefined, poll), /中断/)
  assert.deepEqual(calls, [['cursor', false], ['cursor', true]])
})

const render = value => renderToStaticMarkup(createElement(AssistantText, { value }))

test('assistant renders headings, GFM lists, tables, block quotes and copyable code', () => {
  const html = render([
    '# 进度', '', '**结果**', '', '- [x] 完成', '', '> 核对后发布', '',
    '|版本|数量|', '|---|---:|', '|v1|3|', '', '~~~python', 'if a < b:', '    print("ok")', '~~~',
  ].join('\n'))
  for (const part of ['<h2>进度</h2>', '<strong>结果</strong>', '<ul>', 'type="checkbox"', '<blockquote>',
    '<table>', '<th scope="col">版本</th>', '<pre><code>if a &lt; b:', '复制']) {
    assert.ok(html.includes(part), part)
  }
})

test('model HTML and images stay inert, links are limited to credential-free HTTP(S)', () => {
  const html = render([
    '<script>demo()</script>', '', '<img src="https://example.test/track" onerror="demo()">', '',
    '![图片](https://example.test/pixel)', '[脚本](javascript:demo)', '[本地](file:///tmp)',
    '[相对路径](/private)', '[含凭证](https://user:pass@example.test/)', '[文档](https://example.test/docs)',
  ].join('\n'))
  assert.doesNotMatch(html, /<(?:script|iframe|img)\b/i)
  assert.ok(html.includes('&lt;script&gt;demo()&lt;/script&gt;'))
  assert.ok(html.includes('图片'))
  assert.equal(html.match(/<a\b/g)?.length, 1)
  assert.match(html, /<a href="https:\/\/example\.test\/docs" target="_blank" rel="noopener noreferrer">文档<\/a>/)
})
