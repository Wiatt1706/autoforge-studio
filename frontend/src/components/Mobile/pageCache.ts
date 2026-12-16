// In-memory only. An expired page can still be painted while its replacement
// loads. A hard limit keeps long sessions with many pool pages bounded.
export class PageCache<T> {
  private entries = new Map<string, {data: T; loaded: number; valid: boolean}>()

  constructor(private limit: number) {}

  put(key: string, data: T) {
    this.entries.delete(key)
    this.entries.set(key, {data, loaded: Date.now(), valid: true})
    if (this.entries.size > this.limit) this.entries.delete(this.entries.keys().next().value!)
  }

  read(key: string) {
    const entry = this.entries.get(key)
    if (!entry) return
    const age = Date.now() - entry.loaded
    if (age < 0 || age > 120_000) return
    return {data: entry.data, age: entry.valid ? age : Infinity}
  }

  invalidate(prefix = '') {
    for (const [key, entry] of this.entries) {
      if (key.startsWith(prefix)) entry.valid = false
    }
  }

  clear() { this.entries.clear() }
}
