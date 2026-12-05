import { useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertCircle, ArrowUp, CheckCircle2, Circle, Copy, FileText, ImagePlus, Mic, Paperclip, Search, Settings, SquarePen, Square, X } from 'lucide-react'
import clsx from 'clsx'
import { api, type Analysis, type Msg, type Trace, type WaConversation, type WaStatus } from '../api'
import { InputReview, type ConfirmPayload } from '../components/InputReview'
import { MAX_RECORDING_S, startRecording, startSpeech, speechSupported, type Recording, type SpeechLang, type SpeechSession } from '../lib/audio'
import { preparePhoto, uploadWithProgress } from '../lib/media'
import { validatePhone, prettyPhone, PHONE_HELP } from '../lib/phone'
import { WaText } from '../components/Phone'

type Props = { onOpenTrace: (id: number) => void; onRun: (t: Trace | null, busy: boolean) => void }

type Capture =
  | { stage: 'idle' }
  | { stage: 'recording'; startedAt: number }
  | { stage: 'uploading'; kind: 'audio' | 'image'; pct: number; preview?: string }
  | { stage: 'reading'; kind: 'audio' | 'image'; since: number; preview?: string }
  | { stage: 'review'; a: Analysis }
  | { stage: 'error'; message: string; retry?: () => void; retryLabel?: string }

const fmtTime = (ms: number) => { const s = Math.max(0, Math.floor(ms / 1000)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}` }

export function WhatsAppView({ onOpenTrace, onRun }: Props) {
  const { data: status } = useQuery({ queryKey: ['wa-status'], queryFn: api.whatsappStatus, refetchInterval: 30000 })
  const { data: convs = [] } = useQuery({ queryKey: ['wa-convs'], queryFn: api.whatsappConversations, refetchInterval: 5000 })
  const qc = useQueryClient()
  const listRef = useRef<HTMLUListElement>(null)
  const [active, setActive] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [showNew, setShowNew] = useState(false)
  const [showSetup, setShowSetup] = useState(false)
  const current = active ?? convs[0]?.phone ?? null
  // Lock the open chat once the list loads: the list re-sorts on every new message,
  // and following convs[0] would swap (and remount) the thread under the owner.
  useEffect(() => { if (!active && convs[0]) setActive(convs[0].phone) }, [active, convs])
  const list = convs.filter(c => `${c.name ?? ''} ${c.phone} ${c.pretty}`.toLowerCase().includes(query.toLowerCase()))
  const conv = convs.find(c => c.phone === current)

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex flex-wrap items-end justify-between gap-3 px-6 pb-4 pt-6">
        <div>
          <h1 className="text-[28px] font-semibold leading-tight">Messages</h1>
          <p className="text-[13px] text-muted">
            {status?.connected ? <>Customers message <b className="font-medium text-ink">{status.display_phone}</b> on WhatsApp. The AI replies, and you can step in anytime.</>
              : 'Chats with your customers. Connect WhatsApp to send and receive on real phones.'}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <ConnectionPill status={status} onClick={() => setShowSetup(true)} />
          <button onClick={() => setShowSetup(true)} className="grid size-8 place-items-center rounded-full bg-black/[0.05] text-ink hover:bg-black/[0.08]" aria-label="WhatsApp settings">
            <Settings className="size-4" />
          </button>
        </div>
      </header>

      {status && !status.connected && (
        <div className="mx-6 mb-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-sheet px-4 py-3 shadow-card">
          <div className="flex items-center gap-3">
            <span className="grid size-9 place-items-center rounded-full bg-[#25d366]/12 text-[#1a9e4c]"><WhatsAppGlyph /></span>
            <div>
              <div className="text-[14px] font-semibold">{status.has_credentials ? 'WhatsApp needs attention' : 'Connect WhatsApp'}</div>
              <div className="text-[13px] text-muted">{status.has_credentials ? 'Your credentials are saved but the last check failed. Open settings to see why.' : 'Until then, messages stay in Sauda and you can test the AI as a customer.'}</div>
            </div>
          </div>
          <button onClick={() => setShowSetup(true)} className="rounded-full bg-pen px-4 py-1.5 text-[13px] font-semibold text-white hover:bg-spine-deep">
            {status.has_credentials ? 'Review' : 'Connect'}
          </button>
        </div>
      )}

      <div className="mx-6 mb-6 grid min-h-0 flex-1 grid-cols-1 overflow-hidden rounded-2xl bg-sheet shadow-card md:grid-cols-[300px_1fr]">
        <aside className="flex min-h-0 flex-col border-b border-rule md:border-b-0 md:border-r">
          <div className="flex items-center gap-2 p-3">
            <label className="flex h-8 flex-1 items-center gap-1.5 rounded-lg bg-black/[0.05] px-2.5 text-muted">
              <Search className="size-3.5" />
              <input value={query} onChange={e => setQuery(e.target.value)} placeholder="Search" aria-label="Search chats"
                className="min-w-0 flex-1 bg-transparent text-[13px] text-ink outline-none placeholder:text-muted" />
            </label>
            <button onClick={() => setShowNew(true)} className="grid size-8 place-items-center rounded-lg text-pen hover:bg-black/[0.05]" aria-label="New message" title="New message">
              <SquarePen className="size-[18px]" />
            </button>
          </div>
          <ul ref={listRef} className="scroll-thin max-h-56 min-h-0 flex-1 overflow-y-auto px-2 pb-2 md:max-h-none">
            {list.length === 0 && <li className="px-3 py-6 text-center text-[13px] text-muted">No chats yet. Start one with the pencil button.</li>}
            {list.map(c => <ConvRow key={c.phone} c={c} active={c.phone === current} onClick={() => setActive(c.phone)} />)}
          </ul>
        </aside>
        {current ? <Thread key={current} phone={current} conv={conv} status={status} onOpenTrace={onOpenTrace} onRun={onRun} />
          : <div className="grid place-items-center p-10 text-[14px] text-muted">Select a chat or start a new one.</div>}
      </div>

      {showNew && <NewMessageSheet connected={!!status?.connected} templateName={status?.template_name ?? 'hello_world'}
        onClose={() => setShowNew(false)} onCreated={(p, name) => {
          // show the new chat at once, on top of the list, even before the next refresh
          qc.setQueryData<WaConversation[]>(['wa-convs'], old => {
            const rest = (old ?? []).filter(c => c.phone !== p)
            const existing = (old ?? []).find(c => c.phone === p)
            const entry: WaConversation = existing ?? { phone: p, pretty: prettyPhone(p), name: name || null, type: 'new', balance: 0, credit_limit: 0,
              last_text: '', last_at: null, last_dir: null, linked: false, window_open: false, ai_paused: false } as WaConversation
            return [entry, ...rest]
          })
          setQuery(''); setActive(p); setShowNew(false)
          listRef.current?.scrollTo({ top: 0 })
          qc.invalidateQueries({ queryKey: ['wa-convs'] })
        }} />}
      {showSetup && status && <SetupSheet status={status} onClose={() => setShowSetup(false)} />}
    </div>
  )
}

/* ------------------------------------------------------------------ list */
function initials(name: string | null, phone: string) {
  if (name) return name.split(/\s+/).map(w => w[0]).slice(0, 2).join('').toUpperCase()
  return phone.replace(/\D/g, '').slice(-2)
}

function Avatar({ name, phone, size = 40 }: { name: string | null; phone: string; size?: number }) {
  return (
    <span className="grid shrink-0 place-items-center rounded-full bg-gradient-to-b from-[#a5a5ab] to-[#86868b] font-semibold text-white"
      style={{ width: size, height: size, fontSize: size * 0.38 }}>{initials(name, phone)}</span>
  )
}

function shortTime(iso: string | null) {
  if (!iso) return ''
  const d = new Date(iso)
  const today = new Date()
  if (d.toDateString() === today.toDateString()) return d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
  const y = new Date(); y.setDate(today.getDate() - 1)
  if (d.toDateString() === y.toDateString()) return 'Yesterday'
  return d.toLocaleDateString([], { day: 'numeric', month: 'short' })
}

function ConvRow({ c, active, onClick }: { c: WaConversation; active: boolean; onClick: () => void }) {
  return (
    <li>
      <button onClick={onClick} className={clsx('flex w-full items-center gap-3 rounded-xl px-2.5 py-2 text-left', active ? 'bg-pen text-white' : 'hover:bg-black/[0.04]')}>
        <Avatar name={c.name} phone={c.phone} />
        <span className="min-w-0 flex-1">
          <span className="flex items-baseline justify-between gap-2">
            <span className="truncate text-[14px] font-semibold">{c.name ?? c.pretty}</span>
            <span className={clsx('shrink-0 text-[12px]', active ? 'text-white/80' : 'text-muted')}>{shortTime(c.last_at)}</span>
          </span>
          <span className={clsx('line-clamp-2 text-[13px] leading-snug', active ? 'text-white/85' : 'text-muted')}>
            {c.last_dir === 'out' && 'You: '}{c.last_text || (c.name ? c.pretty : 'No messages yet')}
          </span>
          {(c.ai_paused || c.linked) && (
            <span className="mt-0.5 flex gap-1.5">
              {c.linked && <Tag active={active}>WhatsApp</Tag>}
              {c.ai_paused && <Tag active={active}>AI off</Tag>}
            </span>
          )}
        </span>
      </button>
    </li>
  )
}

function Tag({ children, active }: { children: React.ReactNode; active: boolean }) {
  return <span className={clsx('rounded px-1.5 text-[10.5px] font-semibold', active ? 'bg-white/20 text-white' : 'bg-black/[0.05] text-muted')}>{children}</span>
}

/* ------------------------------------------------------------------ thread */
function Thread({ phone, conv, status, onOpenTrace, onRun }: { phone: string; conv?: WaConversation; status?: WaStatus } & Props) {
  const qc = useQueryClient()
  const { data, isPending } = useQuery({ queryKey: ['messages', phone], queryFn: () => api.messages(phone), refetchInterval: 4000 })
  const messages = useMemo(() => data?.messages ?? [], [data?.messages])
  const [mode, setMode] = useState<'shop' | 'customer'>('shop')
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<{ tone: 'info' | 'error'; text: string } | null>(null)
  const [cap, setCap] = useState<Capture>({ stage: 'idle' })
  const [dragging, setDragging] = useState(false)
  const [level, setLevel] = useState(0)
  const [now, setNow] = useState(Date.now())
  const recRef = useRef<Recording | null>(null)
  const speechRef = useRef<SpeechSession | null>(null)
  const [heard, setHeard] = useState('')
  const [speechLang, setSpeechLang] = useState<SpeechLang>(() => {
    try { return (localStorage.getItem('sauda-speech-lang') as SpeechLang) || 'ur-PK' } catch { return 'ur-PK' }
  })
  const canListen = useMemo(() => speechSupported(), [])
  const toggleLang = () => setSpeechLang(l => {
    const n: SpeechLang = l === 'ur-PK' ? 'en-US' : 'ur-PK'
    try { localStorage.setItem('sauda-speech-lang', n) } catch { /* ignore */ }
    return n
  })
  const uploadRef = useRef<(() => void) | null>(null)
  const scroller = useRef<HTMLDivElement>(null)
  const imgInput = useRef<HTMLInputElement>(null)
  const audInput = useRef<HTMLInputElement>(null)
  const lastOut = useMemo(() => [...messages].reverse().find(m => m.direction === 'out'), [messages])
  const connected = !!status?.connected
  const aiPaused = data?.ai_paused ?? conv?.ai_paused ?? false
  const needsTemplate = connected && !(data?.window_open ?? conv?.window_open)

  const atBottom = useRef(true)
  const onScroll = () => {
    const el = scroller.current
    if (el) atBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80
  }
  useEffect(() => {
    const el = scroller.current
    if (el && atBottom.current) el.scrollTop = el.scrollHeight
  }, [messages.length, busy])
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['messages', phone] })
    qc.invalidateQueries({ queryKey: ['wa-convs'] })
  }
  useEffect(() => {
    if (cap.stage !== 'recording' && cap.stage !== 'reading') return
    const t = setInterval(() => setNow(Date.now()), 200)
    return () => clearInterval(t)
  }, [cap.stage])
  useEffect(() => {
    if (cap.stage === 'recording' && now - cap.startedAt >= MAX_RECORDING_S * 1000) stopMic()
  })   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => { recRef.current?.cancel(); speechRef.current?.cancel(); uploadRef.current?.() }, [])

  const toggleAi = useMutation({ mutationFn: () => api.whatsappAi(phone, !aiPaused), onSuccess: () => refresh() })
  const template = useMutation({
    mutationFn: () => api.whatsappTemplate(phone),
    onSuccess: () => { setNote({ tone: 'info', text: `Welcome message sent. Once ${conv?.name ?? 'the customer'} replies, you can chat freely for 24 hours.` }); refresh() },
    onError: (e: any) => setNote({ tone: 'error', text: e.message }),
  })

  async function send(t: string | null, file?: Blob | null, filename?: string) {
    if (busy || (!t?.trim() && !file)) return
    setBusy(true); setNote(null)
    let tr: Trace | null = null
    try {
      if (mode === 'shop') {
        const r = await api.whatsappOwnerReply(phone, (t ?? '').trim())
        if (r.note) setNote({ tone: 'info', text: r.note })
      } else {
        onRun(null, true)
        const res = await api.send(phone, t, file, filename)
        if (res.trace_id) tr = await api.trace(res.trace_id)
      }
      setText('')
      atBottom.current = true
      refresh()
    } catch (e: any) { setNote({ tone: 'error', text: e.message }) }
    finally { setBusy(false); if (mode === 'customer') onRun(tr, false) }
  }

  // ------------------------------------------------ voice & photo: capture -> upload -> review -> confirm
  async function startMic() {
    setNote(null); setMode('customer')
    try {
      const rec = await startRecording(v => setLevel(v))
      recRef.current = rec
      setHeard('')
      speechRef.current = startSpeech(speechLang, setHeard)   // browser speech-to-text, no AI
      setCap({ stage: 'recording', startedAt: rec.startedAt })
    } catch (e: any) {
      setCap({ stage: 'error', message: e.message, retry: startMic })
    }
  }
  async function stopMic() {
    const rec = recRef.current
    if (!rec) return
    recRef.current = null
    const speech = speechRef.current
    speechRef.current = null
    const [blob, text] = await Promise.all([rec.stop(), speech ? speech.stop() : Promise.resolve('')])
    if ((blob.size - 44) / 32000 < 0.6) { setCap({ stage: 'error', message: 'That was too short. Hold the mic button, say your order, then stop.', retry: startMic }); return }
    analyze(blob, 'voice-note.wav', 'audio', undefined, undefined, text)
  }
  function cancelMic() { recRef.current?.cancel(); recRef.current = null; speechRef.current?.cancel(); speechRef.current = null; setCap({ stage: 'idle' }) }

  async function pickPhoto(file: File) {
    setNote(null); setMode('customer')
    try {
      const { blob, previewUrl } = await preparePhoto(file)
      analyze(blob, 'photo.jpg', 'image', previewUrl, () => pickPhoto(file))
    } catch (e: any) {
      setCap({ stage: 'error', message: e.message, retry: () => imgInput.current?.click(), retryLabel: 'Choose another photo' })
    }
  }
  function pickAudioFile(file: File) {
    setNote(null); setMode('customer')
    if (file.size > 8 * 1024 * 1024) { setCap({ stage: 'error', message: 'That recording is larger than 8 MB. Please send one under 2 minutes.' }); return }
    analyze(file, file.name, 'audio', undefined, () => pickAudioFile(file))
  }
  function analyze(blob: Blob, filename: string, kind: 'audio' | 'image', preview?: string, again?: () => void, transcript?: string) {
    const fd = new FormData()
    fd.append('phone', phone)
    fd.append('file', blob, filename)
    if (transcript?.trim()) { fd.append('transcript', transcript.trim()); fd.append('speech_lang', speechLang) }
    setCap({ stage: 'uploading', kind, pct: 0, preview })
    const h = uploadWithProgress<Analysis>('/api/inputs/analyze', fd, pct =>
      setCap(c => (c.stage === 'uploading' ? (pct >= 100 ? { stage: 'reading', kind, since: Date.now(), preview } : { ...c, pct }) : c)))
    uploadRef.current = h.abort
    h.promise.then(a => { setCap({ stage: 'review', a }); qc.invalidateQueries({ queryKey: ['traces'] }) })
      .catch(e => { if (e?.name !== 'AbortError') setCap({ stage: 'error', message: e.message, retry: again ?? (() => analyze(blob, filename, kind, preview, undefined, transcript)) }) })
      .finally(() => { uploadRef.current = null })
  }
  async function confirmReview(a: Analysis, p: ConfirmPayload) {
    setBusy(true); onRun(null, true)
    let tr: Trace | null = null
    try {
      const res = await api.confirmInput({ analysis_id: a.analysis_id, phone, ...p })
      if (res.trace_id) tr = await api.trace(res.trace_id)
      setCap({ stage: 'idle' })
      atBottom.current = true
      refresh()
    } catch (e: any) { setNote({ tone: 'error', text: e.message }) }
    finally { setBusy(false); onRun(tr, false) }
  }
  function onDrop(e: React.DragEvent) {
    e.preventDefault(); setDragging(false)
    const f = e.dataTransfer.files?.[0]
    if (!f) return
    if (f.type.startsWith('audio/') || /\.(ogg|opus|m4a|mp3|wav|flac|aac)$/i.test(f.name)) pickAudioFile(f)
    else pickPhoto(f)
  }
  const capturing = cap.stage !== 'idle'

  const groups = groupByDay(messages)

  return (
    <section className="relative flex min-h-0 flex-col"
      onDragOver={e => { if (e.dataTransfer.types.includes('Files')) { e.preventDefault(); setDragging(true) } }}
      onDragLeave={e => { if (e.currentTarget === e.target) setDragging(false) }} onDrop={onDrop}>
      {dragging && (
        <div className="pointer-events-none absolute inset-2 z-20 grid place-items-center rounded-2xl border-2 border-dashed border-pen bg-pen-soft/80 text-[15px] font-semibold text-pen">
          Drop a photo of the list or a voice note
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-rule px-5 py-3">
        <div className="flex min-w-0 items-center gap-3">
          <Avatar name={conv?.name ?? null} phone={phone} size={36} />
          <div className="min-w-0">
            <div className="truncate text-[15px] font-semibold">{conv?.name ?? prettyPhone(phone)}</div>
            <div className="truncate text-[12px] text-muted">
              {prettyPhone(phone)}{conv && conv.type !== 'new' ? ` · ${conv.type} · khata Rs ${conv.balance.toLocaleString()}` : conv ? ' · new customer' : ''}
            </div>
          </div>
        </div>
        <label className="flex cursor-pointer items-center gap-2 text-[13px] text-ink">
          AI replies
          <Switch on={!aiPaused} onChange={() => toggleAi.mutate()} label="AI replies" />
        </label>
      </div>

      <div ref={scroller} onScroll={onScroll} className="scroll-thin min-h-0 flex-1 overflow-y-auto px-5 py-4" style={{ overflowAnchor: 'none' }}>
        {!isPending && messages.length === 0 && (
          <div className="mx-auto mt-16 max-w-xs text-center text-[13px] text-muted">
            <p className="text-[15px] font-semibold text-ink">No messages yet</p>
            <p className="mt-1">{connected ? 'Send the welcome message to start the chat on WhatsApp, or test an order as the customer.' : 'Type below. Switch to “Test as customer” to try an order with the AI.'}</p>
          </div>
        )}
        {groups.map(g => (
          <div key={g.day}>
            <div className="my-3 text-center text-[11.5px] font-medium text-muted">{g.day}</div>
            <div className="space-y-1.5">
              {g.items.map((m, i) => <Bubble key={m.id} m={m} next={g.items[i + 1]} isLastOut={m.id === lastOut?.id} onTrace={onOpenTrace} />)}
            </div>
          </div>
        ))}
        {mode === 'customer' && data?.pending_question && lastOut?.options?.length ? (
          <div className="mt-2 flex flex-wrap justify-start gap-1.5">
            {lastOut.options.map(o => (
              <button key={o.value + o.label} disabled={busy} onClick={() => send(o.label)}
                className="rounded-full border border-rule bg-sheet px-3 py-1 text-[12.5px] font-medium text-pen hover:bg-pen-soft disabled:opacity-50">{o.label}</button>
            ))}
          </div>
        ) : null}
        {busy && mode === 'customer' && <div className="mt-2 inline-flex gap-1 rounded-[18px] bg-bubble-in px-3.5 py-2.5"><Dot /><Dot d={150} /><Dot d={300} /></div>}
      </div>

      {needsTemplate && mode === 'shop' && (
        <div className="mx-4 mb-2 flex flex-wrap items-center justify-between gap-2 rounded-xl bg-page px-3 py-2 text-[12.5px] text-muted">
          <span>WhatsApp only allows normal messages within 24 hours of the customer's last message.</span>
          <button onClick={() => template.mutate()} disabled={template.isPending} className="font-semibold text-pen hover:underline disabled:opacity-50">
            {template.isPending ? 'Sending…' : 'Send welcome message'}
          </button>
        </div>
      )}
      {note && (
        <div role={note.tone === 'error' ? 'alert' : 'status'} className={clsx('mx-4 mb-2 flex items-start gap-2 rounded-xl px-3 py-2 text-[12.5px]', note.tone === 'error' ? 'bg-[#ffebee] text-margin' : 'bg-pen-soft text-[#0b4f9c]')}>
          <span className="flex-1">{note.text}</span>
          <button onClick={() => setNote(null)} aria-label="Dismiss"><X className="size-3.5" /></button>
        </div>
      )}

      {cap.stage === 'review' && (
        <InputReview a={cap.a} busy={busy} onConfirm={p => confirmReview(cap.a, p)} onDiscard={() => setCap({ stage: 'idle' })}
          onRetake={() => { setCap({ stage: 'idle' }); imgInput.current?.click() }} />
      )}
      {(cap.stage === 'uploading' || cap.stage === 'reading') && (
        <div className="mx-4 mb-2 flex items-center gap-3 rounded-2xl border border-rule bg-sheet p-3 shadow-card" role="status" aria-live="polite">
          {cap.preview ? <img src={cap.preview} alt="" className="size-11 rounded-lg object-cover" />
            : <span className="grid size-11 place-items-center rounded-lg bg-pen-soft text-pen"><Mic className="size-5" /></span>}
          <div className="min-w-0 flex-1">
            <div className="text-[13.5px] font-medium">
              {cap.stage === 'uploading' ? `Uploading… ${cap.pct}%` : cap.kind === 'image' ? 'Reading your list…' : 'Listening to your voice note…'}
              {cap.stage === 'reading' && <span className="ml-1 text-muted">{Math.max(0, Math.round((now - cap.since) / 1000))} s</span>}
            </div>
            <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-black/[0.06]">
              <div className={clsx('h-full rounded-full bg-pen transition-all', cap.stage === 'reading' && 'scanning w-full bg-pen/30')}
                style={cap.stage === 'uploading' ? { width: `${cap.pct}%` } : undefined} />
            </div>
          </div>
          <button onClick={() => { uploadRef.current?.(); setCap({ stage: 'idle' }) }} className="text-[13px] font-medium text-pen">Cancel</button>
        </div>
      )}
      {cap.stage === 'error' && (
        <div role="alert" className="mx-4 mb-2 flex items-start gap-2 rounded-xl bg-[#ffebee] px-3 py-2.5 text-[13px] text-margin">
          <span className="flex-1">{cap.message}</span>
          {cap.retry && <button onClick={cap.retry} className="shrink-0 font-semibold underline">{cap.retryLabel ?? 'Try again'}</button>}
          <button onClick={() => setCap({ stage: 'idle' })} aria-label="Dismiss"><X className="size-4" /></button>
        </div>
      )}

      <div className="border-t border-rule px-4 pb-3 pt-2.5">
        <div className="mb-2 flex items-center justify-between gap-2">
          <Segmented value={mode} onChange={v => { setMode(v as 'shop' | 'customer'); setNote(null) }}
            options={[{ value: 'shop', label: 'Message as shop' }, { value: 'customer', label: 'Test as customer' }]} />
          <span className="hidden text-[11.5px] text-muted sm:block">
            {mode === 'shop' ? (connected ? 'Goes to their WhatsApp' : 'Saved in Sauda (WhatsApp not connected)') : 'Runs the AI as if the customer sent it'}
          </span>
        </div>
        {cap.stage === 'recording' ? (
          <div className="flex h-[38px] items-center gap-3 rounded-[19px] bg-[#ffebee] pl-3 pr-1" role="status" aria-live="polite">
            <span className="rec size-2.5 rounded-full bg-[#ff3b30]" />
            <span className="w-24 text-[13.5px] font-medium tabular-nums text-ink">
              {fmtTime(now - cap.startedAt)} <span className="text-muted">/ {fmtTime(MAX_RECORDING_S * 1000)}</span>
            </span>
            <span className="flex h-5 flex-1 items-center gap-[3px]" aria-hidden>
              {Array.from({ length: 24 }, (_, i) => (
                <span key={i} className="w-[3px] rounded-full bg-[#ff3b30]/70 transition-all"
                  style={{ height: `${Math.max(3, Math.min(20, level * 140 * (0.55 + 0.45 * Math.abs(Math.sin(i * 1.7 + now / 180)))))}px` }} />
              ))}
            </span>
            <button onClick={cancelMic} className="h-7 rounded-full px-3 text-[13px] font-medium text-muted hover:text-ink">Cancel</button>
            <button onClick={stopMic} aria-label="Stop and review" className="flex h-7 items-center gap-1.5 rounded-full bg-[#ff3b30] px-3 text-[13px] font-semibold text-white">
              <Square className="size-3 fill-white" /> Stop
            </button>
          </div>
        ) : null}
        {cap.stage === 'recording' && (
          <p className="mt-1.5 min-h-[20px] px-3 text-[13px] text-muted" dir="auto">
            {canListen ? (heard ? <span className="text-ink">{heard}</span> : `Listening in ${speechLang === 'ur-PK' ? 'Urdu' : 'English'}…`)
              : 'This browser can’t turn speech into text, so the recording will be sent to the AI instead. Chrome or Edge can.'}
          </p>
        )}
        {cap.stage === 'recording' ? null : (
        <div className="flex items-end gap-2">
          <div className="flex gap-1 pb-0.5">
            <IconBtn label="Send a photo of the list (as the customer)" onClick={() => { setMode('customer'); imgInput.current?.click() }}><ImagePlus className="size-[18px]" /></IconBtn>
            <IconBtn label="Attach a voice note file (as the customer)" onClick={() => { setMode('customer'); audInput.current?.click() }}><Paperclip className="size-[18px]" /></IconBtn>
            <IconBtn label="Record a voice order (as the customer)" onClick={startMic}><Mic className="size-[18px]" /></IconBtn>
            {canListen && (
              <button type="button" onClick={toggleLang} title="Language for voice orders"
                aria-label={`Voice language: ${speechLang === 'ur-PK' ? 'Urdu' : 'English'}. Click to switch.`}
                className="h-7 rounded-full px-2 text-[12px] font-semibold text-pen hover:bg-pen-soft">
                {speechLang === 'ur-PK' ? 'اردو' : 'EN'}
              </button>
            )}
          </div>
          <div className="flex min-h-[36px] flex-1 items-end rounded-[18px] border border-rule bg-sheet pl-3.5 pr-1 focus-within:border-pen/60">
            <textarea value={text} onChange={e => setText(e.target.value)} rows={1} disabled={busy}
              onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(text) } }}
              placeholder={mode === 'shop' ? 'Message' : 'Type as the customer, e.g. 2 kg chawal'} aria-label="Message"
              className="max-h-32 min-w-0 flex-1 resize-none bg-transparent py-[7px] text-[14px] outline-none placeholder:text-muted/80" />
            <button onClick={() => send(text)} disabled={busy || capturing || !text.trim()} aria-label="Send"
              className="mb-1 grid size-7 shrink-0 place-items-center rounded-full bg-pen text-white transition-opacity disabled:opacity-30">
              <ArrowUp className="size-4" strokeWidth={2.5} />
            </button>
          </div>
        </div>
        )}
        <input ref={imgInput} type="file" accept="image/jpeg,image/png,image/webp" capture="environment" hidden
          onChange={e => { const f = e.target.files?.[0]; if (f) pickPhoto(f); e.target.value = '' }} />
        <input ref={audInput} type="file" accept="audio/*,.ogg,.opus,.m4a,.mp3,.wav" hidden
          onChange={e => { const f = e.target.files?.[0]; if (f) pickAudioFile(f); e.target.value = '' }} />
      </div>
    </section>
  )
}

function groupByDay(messages: Msg[]) {
  const out: { day: string; items: Msg[] }[] = []
  for (const m of messages) {
    const d = new Date(m.created_at)
    const today = new Date()
    const label = d.toDateString() === today.toDateString() ? 'Today' : d.toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'short' })
    if (!out.length || out[out.length - 1].day !== label) out.push({ day: label, items: [] })
    out[out.length - 1].items.push(m)
  }
  return out
}

const STATUS_LABEL: Record<string, string> = { queued: 'Sending…', sent: 'Sent', delivered: 'Delivered', read: 'Read' }

function Bubble({ m, next, isLastOut, onTrace }: { m: Msg; next?: Msg; isLastOut: boolean; onTrace: (id: number) => void }) {
  const mine = m.direction === 'out'
  const tail = !next || next.direction !== m.direction
  const failed = m.delivery?.status === 'failed'
  const isTemplate = m.attachment?.type === 'template'
  if (isTemplate) {
    return <div className="py-1 text-center text-[12px] text-muted">{m.text}{failed && <span className="text-margin"> · not delivered</span>}{failed && m.delivery?.error && <div className="mx-auto mt-0.5 max-w-md text-margin">{m.delivery.error}</div>}</div>
  }
  return (
    <div className={clsx('flex flex-col', mine ? 'items-end' : 'items-start', tail && 'mb-2')}>
      <div className={clsx('max-w-[76%] px-3.5 py-2 text-[14px] leading-[1.38]',
        mine ? 'bg-bubble-out text-white' : 'bg-bubble-in text-ink',
        'rounded-[18px]', tail && (mine ? 'rounded-br-[6px]' : 'rounded-bl-[6px]'), failed && 'opacity-70')}>
        {m.kind === 'audio' && m.media_url && <audio controls src={m.media_url} className="mb-1 h-8 w-56 max-w-full" />}
        {m.kind === 'image' && m.media_url && <img src={m.media_url} alt="Shopping list" className="mb-1 max-h-56 rounded-xl" />}
        {m.text && <div className={mine ? '[&_.marker]:bg-white/25 [&_.marker]:text-white [&_.text-muted]:text-white/75 [&_s]:text-white/70' : ''}><WaText text={m.text} /></div>}
        {m.transcript && m.kind !== 'text' && <div className={clsx('mt-1 text-[12.5px] italic', mine ? 'text-white/80' : 'text-muted')}>“{m.transcript}”</div>}
        {m.attachment?.type === 'invoice' && (
          <a href={m.attachment.url} target="_blank" rel="noreferrer"
            className={clsx('mt-2 flex items-center gap-2 rounded-xl px-3 py-2 text-[13px] font-medium', mine ? 'bg-white/15 text-white' : 'bg-white text-pen')}>
            <FileText className="size-4" /> {m.attachment.label}
          </a>
        )}
      </div>
      {mine && (tail || failed) && (
        <div className="mt-0.5 flex max-w-[76%] flex-wrap items-center justify-end gap-x-1.5 px-1 text-[11px] text-muted">
          <span>{m.sender === 'ai' ? 'Sauda AI' : 'You'}</span>
          {m.trace_id && <button onClick={() => onTrace(m.trace_id!)} className="hover:text-pen">· details</button>}
          {failed ? <span className="flex items-center gap-1 font-medium text-margin"><AlertCircle className="size-3" /> Not delivered</span>
            : isLastOut && m.delivery && <span className={m.delivery.status === 'read' ? 'text-pen' : ''}>· {STATUS_LABEL[m.delivery.status] ?? m.delivery.status}</span>}
        </div>
      )}
      {failed && m.delivery?.error && <div className="max-w-[76%] px-1 text-right text-[11.5px] text-margin">{m.delivery.error}</div>}
      {!mine && tail && m.trace_id && (
        <button onClick={() => onTrace(m.trace_id!)} className="mt-0.5 px-1 text-[11px] text-muted hover:text-pen">AI details</button>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ new chat */
function NewMessageSheet({ connected, templateName, onClose, onCreated }: { connected: boolean; templateName: string; onClose: () => void; onCreated: (phone: string, name: string) => void }) {
  const qc = useQueryClient()
  const [phone, setPhone] = useState('')
  const [name, setName] = useState('')
  const [welcome, setWelcome] = useState(true)
  const [touched, setTouched] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const v = validatePhone(phone)
  const create = useMutation({
    mutationFn: () => api.whatsappAddContact(phone, name, connected && welcome),
    onSuccess: r => { onCreated(r.phone, r.name ?? name.trim()); qc.invalidateQueries({ queryKey: ['customers'] }) },
    onError: (e: any) => setErr(e.message),
  })
  return (
    <Sheet title="New message" onClose={onClose}>
      <form onSubmit={e => { e.preventDefault(); setTouched(true); if (v.ok) create.mutate() }} className="space-y-4">
        <Field label="To" hint={touched && !v.ok ? undefined : v.ok ? `Will be saved as ${prettyPhone(v.value)}` : PHONE_HELP} error={touched && !v.ok ? v.error : undefined}>
          <input autoFocus value={phone} onChange={e => { setPhone(e.target.value); setErr(null) }} onBlur={() => setTouched(true)}
            inputMode="tel" placeholder="0300 1234567" aria-invalid={touched && !v.ok}
            className={clsx(inputCls, touched && !v.ok && 'border-margin focus:border-margin')} />
        </Field>
        <Field label="Name" hint="Optional">
          <input value={name} onChange={e => setName(e.target.value)} placeholder="Customer name" className={inputCls} />
        </Field>
        {connected ? (
          <label className="flex items-start justify-between gap-4 rounded-xl bg-page px-3.5 py-3">
            <span>
              <span className="block text-[13.5px] font-medium">Send WhatsApp welcome message</span>
              <span className="block text-[12.5px] text-muted">WhatsApp requires an approved template (“{templateName}”) before a business can message someone first.</span>
            </span>
            <Switch on={welcome} onChange={() => setWelcome(w => !w)} label="Send welcome message" />
          </label>
        ) : (
          <p className="rounded-xl bg-page px-3.5 py-3 text-[12.5px] text-muted">WhatsApp isn't connected, so this chat stays in Sauda. You can still test orders as this customer.</p>
        )}
        {err && <p role="alert" className="text-[13px] text-margin">{err}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={onClose} className={btnSecondary}>Cancel</button>
          <button type="submit" disabled={create.isPending} className={btnPrimary}>{create.isPending ? 'Starting…' : 'Start chat'}</button>
        </div>
      </form>
    </Sheet>
  )
}

/* ------------------------------------------------------------------ setup */
function SetupSheet({ status, onClose }: { status: WaStatus; onClose: () => void }) {
  const qc = useQueryClient()
  const [pnId, setPnId] = useState(status.phone_number_id)
  const [token, setToken] = useState('')
  const [url, setUrl] = useState(status.public_url ?? '')
  const [more, setMore] = useState(false)
  const [secret, setSecret] = useState('')
  const [tpl, setTpl] = useState(status.template_name)
  const [lang, setLang] = useState(status.template_lang)
  const [vtok, setVtok] = useState(status.verify_token)
  const [result, setResult] = useState<WaStatus | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const done = (r: WaStatus) => { setResult(r); setErr(null); qc.invalidateQueries() }
  const save = useMutation({
    mutationFn: () => api.whatsappConfig({
      phone_number_id: pnId, public_url: url,
      ...(token.trim() ? { access_token: token.trim() } : {}),
      ...(more ? { template_name: tpl, template_lang: lang, verify_token: vtok, ...(secret.trim() ? { app_secret: secret.trim() } : {}) } : {}),
    }),
    onSuccess: done, onError: (e: any) => setErr(e.message),
  })
  const check = useMutation({ mutationFn: api.whatsappCheck, onSuccess: done, onError: (e: any) => setErr(e.message) })
  useEffect(() => { check.mutate() }, [])   // eslint-disable-line react-hooks/exhaustive-deps
  const s = result ?? status
  const webhook = (url.trim() ? url.trim().replace(/\/$/, '') : s.public_url ?? '') + '/api/whatsapp/webhook'

  return (
    <Sheet title="WhatsApp" onClose={onClose} wide>
      <div className="space-y-6">
        <section>
          <h3 className="mb-2 text-[13px] font-semibold text-muted">Status</h3>
          <ul className="divide-y divide-rule overflow-hidden rounded-xl bg-page">
            {(s.checks ?? []).map(c => (
              <li key={c.key} className="flex items-start gap-3 px-3.5 py-2.5">
                {c.state === 'ok' ? <CheckCircle2 className="mt-0.5 size-[18px] shrink-0 text-[#34c759]" />
                  : c.state === 'error' ? <AlertCircle className="mt-0.5 size-[18px] shrink-0 text-margin" />
                    : <Circle className="mt-0.5 size-[18px] shrink-0 text-[#c7c7cc]" />}
                <span className="min-w-0">
                  <span className="block text-[13.5px] font-medium">{c.title}</span>
                  <span className={clsx('block break-words text-[12.5px]', c.state === 'error' ? 'text-margin' : 'text-muted')}>{c.detail}</span>
                </span>
              </li>
            ))}
            {!s.checks && <li className="px-3.5 py-3 text-[13px] text-muted">Checking…</li>}
          </ul>
        </section>

        <form onSubmit={e => { e.preventDefault(); save.mutate() }} className="space-y-4">
          <h3 className="text-[13px] font-semibold text-muted">Meta WhatsApp Cloud API</h3>
          {s.from_env_file && <p className="-mt-2 text-[12.5px] text-muted">Credentials are loaded from <code className="rounded bg-page px-1">.env.whatsapp</code>. Anything you enter here overrides them.</p>}
          <Field label="Phone number ID" hint="Meta → WhatsApp → API Setup. A long number, not your phone number.">
            <input value={pnId} onChange={e => setPnId(e.target.value.trim())} inputMode="numeric" placeholder="e.g. 1234567890123456" className={inputCls} />
          </Field>
          <Field label="Access token" hint={s.has_token ? 'A token is saved. Paste a new one only to replace it (temporary tokens expire after 24 hours).' : 'From the same page. For real use, create a permanent System User token.'}>
            <input value={token} onChange={e => setToken(e.target.value)} type="password" autoComplete="off" placeholder={s.has_token ? '••••••••••••' : 'EAA…'} className={inputCls} />
          </Field>
          <Field label="Public address" hint="The https:// address from cloudflared or ngrok pointing to this computer. Meta needs it to deliver messages.">
            <input value={url} onChange={e => setUrl(e.target.value)} placeholder="https://your-tunnel.trycloudflare.com" className={inputCls} />
          </Field>
          <button type="button" onClick={() => setMore(m => !m)} className="text-[13px] font-medium text-pen">{more ? 'Fewer options' : 'More options'}</button>
          {more && (
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="App secret" hint={s.app_secret_set ? 'Saved. Incoming webhooks are signature-checked.' : 'Optional. Rejects fake webhook calls.'}>
                <input value={secret} onChange={e => setSecret(e.target.value)} type="password" placeholder={s.app_secret_set ? '••••••••' : 'App secret'} className={inputCls} />
              </Field>
              <Field label="Verify token" hint="Must match the token you typed in Meta's webhook form.">
                <input value={vtok} onChange={e => setVtok(e.target.value.trim())} className={inputCls} />
              </Field>
              <div className="grid grid-cols-[1fr_96px] gap-2">
                <Field label="Welcome template"><input value={tpl} onChange={e => setTpl(e.target.value)} className={inputCls} /></Field>
                <Field label="Language"><input value={lang} onChange={e => setLang(e.target.value)} className={inputCls} /></Field>
              </div>
            </div>
          )}
          {err && <p role="alert" className="text-[13px] text-margin">{err}</p>}
          <div className="flex flex-wrap justify-end gap-2">
            <button type="button" onClick={() => check.mutate()} disabled={check.isPending} className={btnSecondary}>{check.isPending ? 'Checking…' : 'Check again'}</button>
            <button type="submit" disabled={save.isPending} className={btnPrimary}>{save.isPending ? 'Saving…' : 'Save'}</button>
          </div>
        </form>

        <section>
          <h3 className="mb-2 text-[13px] font-semibold text-muted">Paste these into Meta → WhatsApp → Configuration → Webhook</h3>
          <div className="divide-y divide-rule overflow-hidden rounded-xl bg-page">
            <CopyRow label="Callback URL" value={s.public_url || url.trim() ? webhook : 'Add the public address above first'} disabled={!(s.public_url || url.trim())} />
            <CopyRow label="Verify token" value={s.verify_token} />
          </div>
          <p className="mt-2 text-[12.5px] text-muted">Then click “Verify and save” in Meta and subscribe to the <b className="font-medium text-ink">messages</b> field. On Meta's free test number, add each customer phone under API Setup → “To” first.</p>
        </section>
      </div>
    </Sheet>
  )
}

/* ------------------------------------------------------------------ primitives */
const inputCls = 'h-9 w-full rounded-lg border border-rule bg-sheet px-3 text-[14px] outline-none transition-colors placeholder:text-muted/70 focus:border-pen'
const btnPrimary = 'h-8 rounded-lg bg-pen px-4 text-[13px] font-semibold text-white hover:bg-spine-deep disabled:opacity-50'
const btnSecondary = 'h-8 rounded-lg bg-black/[0.05] px-4 text-[13px] font-semibold text-ink hover:bg-black/[0.08] disabled:opacity-50'

function Field({ label, hint, error, children }: { label: string; hint?: string; error?: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-[13px] font-medium">{label}</span>
      {children}
      {error ? <span className="mt-1 block text-[12px] text-margin">{error}</span> : hint && <span className="mt-1 block text-[12px] text-muted">{hint}</span>}
    </label>
  )
}

function CopyRow({ label, value, disabled }: { label: string; value: string; disabled?: boolean }) {
  const [copied, setCopied] = useState(false)
  return (
    <div className="flex items-center gap-3 px-3.5 py-2.5">
      <span className="w-24 shrink-0 text-[12.5px] text-muted">{label}</span>
      <code className={clsx('min-w-0 flex-1 truncate text-[12.5px]', disabled && 'text-muted')}>{value}</code>
      {!disabled && (
        <button type="button" onClick={() => { navigator.clipboard.writeText(value); setCopied(true); setTimeout(() => setCopied(false), 1500) }}
          className="flex shrink-0 items-center gap-1 text-[12.5px] font-medium text-pen"><Copy className="size-3.5" />{copied ? 'Copied' : 'Copy'}</button>
      )}
    </div>
  )
}

function Sheet({ title, onClose, wide, children }: { title: string; onClose: () => void; wide?: boolean; children: React.ReactNode }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [onClose])
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/25 p-4 backdrop-blur-[2px]" onClick={onClose}>
      <div role="dialog" aria-modal="true" aria-label={title} onClick={e => e.stopPropagation()}
        className={clsx('sheet-in scroll-thin max-h-[90vh] w-full overflow-y-auto rounded-2xl bg-sheet p-6 shadow-float', wide ? 'max-w-[620px]' : 'max-w-[440px]')}>
        <div className="mb-5 flex items-center justify-between">
          <h2 className="text-[20px] font-semibold">{title}</h2>
          <button onClick={onClose} aria-label="Close" className="grid size-7 place-items-center rounded-full bg-black/[0.05] text-muted hover:bg-black/[0.08]"><X className="size-4" /></button>
        </div>
        {children}
      </div>
    </div>
  )
}

function Switch({ on, onChange, label }: { on: boolean; onChange: () => void; label: string }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} onClick={onChange}
      className={clsx('relative h-[24px] w-[40px] shrink-0 rounded-full transition-colors', on ? 'bg-[#34c759]' : 'bg-[#e9e9ea]')}>
      <span className={clsx('absolute left-0 top-[2px] size-5 rounded-full bg-white shadow-[0_2px_4px_rgba(0,0,0,.2)] transition-transform', on ? 'translate-x-[18px]' : 'translate-x-[2px]')} />
    </button>
  )
}

function Segmented({ value, onChange, options }: { value: string; onChange: (v: string) => void; options: { value: string; label: string }[] }) {
  return (
    <div role="tablist" className="inline-flex rounded-lg bg-black/[0.06] p-0.5">
      {options.map(o => (
        <button key={o.value} role="tab" aria-selected={value === o.value} onClick={() => onChange(o.value)}
          className={clsx('rounded-md px-3 py-1 text-[12.5px] font-medium transition-all', value === o.value ? 'bg-sheet text-ink shadow-[0_1px_3px_rgba(0,0,0,.12)]' : 'text-muted hover:text-ink')}>
          {o.label}
        </button>
      ))}
    </div>
  )
}

function IconBtn({ label, onClick, children, active }: { label: string; onClick: () => void; children: React.ReactNode; active?: boolean }) {
  return (
    <button type="button" onClick={onClick} aria-label={label} title={label}
      className={clsx('grid size-8 place-items-center rounded-full', active ? 'bg-margin text-white' : 'text-muted hover:bg-black/[0.05] hover:text-ink')}>
      {children}
    </button>
  )
}

function Dot({ d = 0 }: { d?: number }) {
  return <span className="size-1.5 animate-bounce rounded-full bg-muted/70" style={{ animationDelay: `${d}ms` }} />
}

function ConnectionPill({ status, onClick }: { status?: WaStatus; onClick: () => void }) {
  if (!status) return null
  return (
    <button onClick={onClick} className="flex items-center gap-1.5 rounded-full bg-black/[0.05] px-3 py-1 text-[12.5px] font-medium hover:bg-black/[0.08]">
      <span className={clsx('size-2 rounded-full', status.connected ? 'bg-[#34c759]' : status.has_credentials ? 'bg-[#ff9f0a]' : 'bg-[#c7c7cc]')} />
      {status.connected ? 'Connected' : status.has_credentials ? 'Needs attention' : 'Not connected'}
    </button>
  )
}

function WhatsAppGlyph() {
  return (
    <svg viewBox="0 0 24 24" className="size-[18px]" fill="currentColor" aria-hidden>
      <path d="M12 2a10 10 0 0 0-8.6 15.1L2 22l5-1.3A10 10 0 1 0 12 2Zm0 18.2a8.2 8.2 0 0 1-4.2-1.2l-.3-.2-3 .8.8-2.9-.2-.3A8.2 8.2 0 1 1 12 20.2Zm4.5-6.1c-.2-.1-1.5-.7-1.7-.8s-.4-.1-.6.1-.7.8-.8 1-.3.2-.5.1a6.7 6.7 0 0 1-3.3-2.9c-.2-.4.2-.4.7-1.3.1-.2 0-.3 0-.4l-.8-1.8c-.2-.5-.4-.4-.6-.4h-.5a1 1 0 0 0-.7.3 3 3 0 0 0-.9 2.2 5.2 5.2 0 0 0 1.1 2.8 11.9 11.9 0 0 0 4.6 4c1.7.7 2.3.8 3.2.7a2.7 2.7 0 0 0 1.8-1.3 2.2 2.2 0 0 0 .1-1.3c0-.1-.2-.2-.4-.3Z" />
    </svg>
  )
}
