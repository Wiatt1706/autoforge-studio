/** The server sends newline-delimited JSON. Never retry a command after it may have run a tool. */
export type ChatUpdate =
  | { type: 'delta'; text: string }
  | { type: 'tool'; name: string }
  | { type: 'reset' }

export type OnChatUpdate = (event: ChatUpdate) => void

const interrupted = () => new Error('回复中断。请先核对已创建的内容，再决定是否重试。')

type Poll = (id: string, cancel: boolean) => Promise<Response>

export async function readChat<T>(response: Response, onUpdate: OnChatUpdate, signal?: AbortSignal, poll?: Poll): Promise<T> {
  if (response.headers.get('content-type')?.includes('ndjson')) {
    const result = await readBatch<T>(response, onUpdate, signal)
    if (!result) throw interrupted()
    return result
  }
  const data = await response.json()
  if (typeof data?.reply === 'string') return data
  if (!poll || typeof data?.stream_id !== 'string' || !data.stream_id) throw interrupted()
  // A buffered relay returns a short-lived cursor. Poll only that cursor, never resubmit the prompt.
  try {
    for (;;) {
      signal?.throwIfAborted()
      const batch = await poll(data.stream_id, false)
      if (!batch.headers.get('content-type')?.includes('ndjson')) throw interrupted()
      const result = await readBatch<T>(batch, onUpdate, signal)
      if (result) return result
    }
  } catch (error) {
    void poll(data.stream_id, true).catch(() => {})
    if (!signal?.aborted && error instanceof TypeError) throw interrupted()
    throw error
  }
}

async function readBatch<T>(response: Response, onUpdate: OnChatUpdate, signal?: AbortSignal): Promise<T | undefined> {
  const reader = response.body?.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let ended = false
  try {
    while (!ended) {
      signal?.throwIfAborted()
      const { value, done } = reader ? await reader.read() : { value: undefined, done: true }
      ended = done
      buffer += reader ? decoder.decode(value, { stream: !done }) : await response.text()
      const lines = buffer.split('\n')
      buffer = done ? '' : lines.pop()!
      for (const line of lines) {
        if (!line.trim()) continue
        signal?.throwIfAborted()
        let event
        try { event = JSON.parse(line) } catch { throw interrupted() }
        if (event?.type === 'error') {
          throw Object.assign(new Error(event.detail || 'AI 服务未完成请求'), { status: event.status })
        }
        if (event?.type === 'result' && event.result && typeof event.result.reply === 'string') return event.result
        if (event?.type === 'reset' || (event?.type === 'delta' && typeof event.text === 'string')
            || (event?.type === 'tool' && typeof event.name === 'string')) onUpdate(event)
      }
    }
    return undefined
  } catch (error) {
    if (!signal?.aborted && error instanceof TypeError) throw interrupted()
    throw error
  } finally {
    if (reader && !ended) void reader.cancel().catch(() => {})
    reader?.releaseLock()
  }
}
