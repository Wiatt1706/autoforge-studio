/** Downsample mono Float32 audio from AudioContext sampleRate to 16 kHz Int16 PCM. */
export function resampleFloat32ToPcm16(
  input: Float32Array,
  sourceSampleRate: number,
  targetSampleRate = 16000,
): Int16Array {
  if (!input.length) return new Int16Array(0)
  const ratio = sourceSampleRate > targetSampleRate ? sourceSampleRate / targetSampleRate : 1
  const outLen = Math.max(1, Math.floor(input.length / ratio))
  const out = new Int16Array(outLen)
  for (let i = 0; i < outLen; i++) {
    const srcIdx = Math.min(input.length - 1, Math.floor(i * ratio))
    const clamped = Math.max(-1, Math.min(1, input[srcIdx]))
    out[i] = clamped < 0 ? Math.round(clamped * 32768) : Math.round(clamped * 32767)
  }
  return out
}

/** Extract integer sample rate (e.g. from "audio/pcm;rate=24000"), defaulting to 24 kHz. */
export function parseSampleRateFromMime(mimeType: string, fallback = 24000): number {
  const match = String(mimeType || '').match(/rate=(\d{4,6})/i)
  if (!match) return fallback
  const rate = Number(match[1])
  return Number.isFinite(rate) && rate >= 8000 && rate <= 96000 ? rate : fallback
}

/** Decode base64 little-endian signed 16-bit PCM into normalized [-1, 1] Float32 samples. */
export function decodePcm16Base64ToFloat32(base64Data: string): Float32Array {
  if (!base64Data) return new Float32Array(0)
  try {
    const bin = atob(base64Data)
    const sampleCount = Math.floor(bin.length / 2)
    if (sampleCount <= 0) return new Float32Array(0)
    const out = new Float32Array(sampleCount)
    for (let i = 0; i < sampleCount; i++) {
      const lo = bin.charCodeAt(i * 2)
      const hi = bin.charCodeAt(i * 2 + 1)
      let val = lo | (hi << 8)
      if (val >= 0x8000) val -= 0x10000
      out[i] = val < 0 ? val / 32768 : val / 32767
    }
    return out
  } catch {
    return new Float32Array(0)
  }
}

/** Strip markdown syntax into clean plain text suitable for browser SpeechSynthesis. */
export function stripMarkdownForSpeech(text: string, maxChars = 400): string {
  if (!text) return ''
  let clean = text
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/!\[([^\]]*)\]\([^)]+\)/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/^\s{0,3}#{1,6}\s+/gm, '')
    .replace(/^\s*[-*+]\s+/gm, '')
    .replace(/^\s*\d+\.\s+/gm, '')
    .replace(/(\*\*|~~|\*)/g, '')
    .replace(/(?<![A-Za-z0-9])_+([^_\n]+?)_+(?![A-Za-z0-9])/g, '$1')
    .replace(/\s+/g, ' ')
    .trim()
  if (clean.length > maxChars) {
    clean = `${clean.slice(0, maxChars).trim()}…`
  }
  return clean
}
