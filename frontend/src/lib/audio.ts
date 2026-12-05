/** Microphone recording that produces a 16 kHz mono 16-bit WAV.
 *  Raw PCM is captured with the Web Audio API (works in Chrome, Edge, Firefox and Safari), so the server and
 *  Gemini always get WAV, never WebM, which Gemini does not accept. */
export class MicError extends Error {}

export type Recording = {
  startedAt: number
  stop: () => Promise<Blob>
  cancel: () => void
}

export const MAX_RECORDING_S = 60

export async function startRecording(onLevel?: (rms: number) => void): Promise<Recording> {
  if (!window.isSecureContext) throw new MicError('Voice recording needs a secure page: open the app over https:// or on localhost.')
  if (!navigator.mediaDevices?.getUserMedia) throw new MicError("This browser can't record audio. Use a recent Chrome, Edge, Safari or Firefox.")
  let stream: MediaStream
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
  } catch (e: any) {
    const n = e?.name
    if (n === 'NotAllowedError' || n === 'SecurityError') throw new MicError('Microphone access is blocked. Click the lock icon next to the address, allow the microphone, then try again.')
    if (n === 'NotFoundError' || n === 'OverconstrainedError') throw new MicError('No microphone was found. Connect one or check your sound settings.')
    if (n === 'NotReadableError' || n === 'AbortError') throw new MicError('The microphone is being used by another app. Close it and try again.')
    throw new MicError(`The microphone couldn't start (${n || e}).`)
  }
  const AC = window.AudioContext || (window as any).webkitAudioContext
  const ctx: AudioContext = new AC()
  await ctx.resume()
  const source = ctx.createMediaStreamSource(stream)
  const proc = ctx.createScriptProcessor(4096, 1, 1)
  const chunks: Float32Array[] = []
  proc.onaudioprocess = e => {
    const d = e.inputBuffer.getChannelData(0)
    chunks.push(new Float32Array(d))
    if (onLevel) {
      let s = 0
      for (let i = 0; i < d.length; i += 4) s += d[i] * d[i]
      onLevel(Math.sqrt(s / (d.length / 4)))
    }
  }
  source.connect(proc)
  proc.connect(ctx.destination)          // required for processing; output stays silent
  const rate = ctx.sampleRate
  let closed = false
  const cleanup = () => {
    if (closed) return
    closed = true
    proc.onaudioprocess = null
    try { proc.disconnect(); source.disconnect() } catch { /* already disconnected */ }
    stream.getTracks().forEach(t => t.stop())
    ctx.close().catch(() => undefined)
  }
  return {
    startedAt: Date.now(),
    stop: async () => { cleanup(); return encodeWav(merge(chunks), rate, 16000) },
    cancel: cleanup,
  }
}

function merge(chunks: Float32Array[]) {
  const out = new Float32Array(chunks.reduce((n, c) => n + c.length, 0))
  let o = 0
  for (const c of chunks) { out.set(c, o); o += c.length }
  return out
}

function downsample(buf: Float32Array, inRate: number, outRate: number) {
  if (outRate >= inRate) return buf
  const ratio = inRate / outRate
  const out = new Float32Array(Math.floor(buf.length / ratio))
  for (let i = 0; i < out.length; i++) {
    const start = Math.floor(i * ratio), end = Math.min(buf.length, Math.floor((i + 1) * ratio))
    let s = 0
    for (let j = start; j < end; j++) s += buf[j]
    out[i] = s / Math.max(1, end - start)
  }
  return out
}

export function encodeWav(samples: Float32Array, inRate: number, outRate = 16000): Blob {
  const data = downsample(samples, inRate, outRate)
  const buf = new ArrayBuffer(44 + data.length * 2)
  const v = new DataView(buf)
  const str = (o: number, s: string) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)) }
  str(0, 'RIFF'); v.setUint32(4, 36 + data.length * 2, true); str(8, 'WAVE')
  str(12, 'fmt '); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true)
  v.setUint32(24, outRate, true); v.setUint32(28, outRate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true)
  str(36, 'data'); v.setUint32(40, data.length * 2, true)
  for (let i = 0; i < data.length; i++) {
    const x = Math.max(-1, Math.min(1, data[i]))
    v.setInt16(44 + i * 2, x < 0 ? x * 0x8000 : x * 0x7fff, true)
  }
  return new Blob([buf], { type: 'audio/wav' })
}

/* ------------------------------------------------------------------
 * Speech-to-text in the browser (Web Speech API), not an AI model call.
 * Runs alongside the recorder; only the text is sent on for the AI to read.
 * Chrome and Edge support it (Urdu: ur-PK). Elsewhere it returns null and
 * the server reads the audio instead.
 * ------------------------------------------------------------------ */
export type SpeechLang = 'ur-PK' | 'en-US'
export type SpeechSession = { stop(): Promise<string>; cancel(): void }

export function speechSupported(): boolean {
  const w = window as any
  return !!(w.SpeechRecognition || w.webkitSpeechRecognition)
}

export function startSpeech(lang: SpeechLang, onText: (text: string) => void): SpeechSession | null {
  const w = window as any
  const SR = w.SpeechRecognition || w.webkitSpeechRecognition
  if (!SR) return null
  let finalText = ''
  let interim = ''
  let stopping = false
  let fatal = false
  let finish: (() => void) | null = null
  const r = new SR()
  r.lang = lang
  r.continuous = true
  r.interimResults = true
  r.maxAlternatives = 1
  const current = () => `${finalText} ${interim}`.replace(/\s+/g, ' ').trim()
  r.onresult = (e: any) => {
    interim = ''
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const t = e.results[i][0]?.transcript ?? ''
      if (e.results[i].isFinal) finalText = `${finalText} ${t}`.trim()
      else interim += t
    }
    onText(current())
  }
  r.onerror = (e: any) => {
    if (['not-allowed', 'service-not-allowed', 'audio-capture', 'language-not-supported'].includes(e?.error)) fatal = true
  }
  r.onend = () => {
    // Chrome ends a session after a pause; keep listening until the user stops.
    if (!stopping && !fatal) { try { r.start(); return } catch { /* fall through */ } }
    finish?.()
  }
  try { r.start() } catch { return null }
  return {
    stop: () => new Promise<string>(resolve => {
      stopping = true
      let done = false
      const end = () => { if (!done) { done = true; resolve(current()) } }
      finish = end
      try { r.stop() } catch { end() }
      setTimeout(end, 1500)   // final words arrive just after stop(); don't wait longer than this
    }),
    cancel: () => { stopping = true; try { r.abort() } catch { /* ignore */ } },
  }
}
