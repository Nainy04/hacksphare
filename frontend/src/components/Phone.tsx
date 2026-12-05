import { useEffect, useMemo, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { FileText, ImagePlus, Mic, Paperclip, Send, Square, UserPlus, Lightbulb, MessageSquareReply, Smartphone } from 'lucide-react'
import clsx from 'clsx'
import { api, type Msg, type Trace } from '../api'

export function Phone({
  onOpenTrace,
  onRun,
  phone: controlledPhone,
  onPhoneChange,
  compact,
}: {
  onOpenTrace: (id: number) => void
  onRun?: (t: Trace | null, busy: boolean) => void
  phone?: string
  onPhoneChange?: (p: string) => void
  compact?: boolean
}) {
  const qc = useQueryClient()
  const { data: convs = [] } = useQuery({ queryKey: ['conversations'], queryFn: api.conversations, refetchInterval: 5000 })
  const { data: samples = [] } = useQuery({ queryKey: ['samples'], queryFn: api.samples })
  const [internalPhone, setInternalPhone] = useState('+92-300-5550192')
  const phone = controlledPhone ?? internalPhone
  const setPhone = (p: string) => {
    setInternalPhone(p)
    onPhoneChange?.(p)
  }

  const [mode, setMode] = useState<'customer' | 'owner'>('customer')
  const [newNum, setNewNum] = useState('')
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [recording, setRecording] = useState(false)
  const [showSamples, setShowSamples] = useState(false)
  const recRef = useRef<MediaRecorder | null>(null)
  const chunks = useRef<Blob[]>([])
  const scroller = useRef<HTMLDivElement>(null)
  const imgInput = useRef<HTMLInputElement>(null)
  const audInput = useRef<HTMLInputElement>(null)

  const { data } = useQuery({ queryKey: ['messages', phone], queryFn: () => api.messages(phone), refetchInterval: 2500 })
  const messages = useMemo(() => data?.messages ?? [], [data?.messages])
  const lastOut = useMemo(() => [...messages].reverse().find(m => m.direction === 'out'), [messages])
  const pending = data?.pending_question

  useEffect(() => { scroller.current?.scrollTo({ top: scroller.current.scrollHeight, behavior: 'smooth' }) }, [messages.length, busy])

  const current = convs.find((c: any) => c.phone === phone)

  async function send(t: string | null, file?: Blob | null, filename?: string) {
    if (busy || (!t?.trim() && !file)) return
    setBusy(true); setErr(null); onRun?.(null, true)
    let tr: Trace | null = null
    try {
      if (mode === 'owner' && !file && t?.trim()) {
        const r = await api.whatsappOwnerReply(phone, t.trim())
        setText('')
        if (r?.note) setErr(r.note)
        qc.invalidateQueries()
      } else {
        const res = await api.send(phone, t, file, filename)
        setText('')
        if (res.trace_id) tr = await api.trace(res.trace_id)
        qc.invalidateQueries()
      }
    } catch (e: any) { setErr(e.message) } finally { setBusy(false); onRun?.(tr, false) }
  }

  async function toggleRecord() {
    if (recording) { recRef.current?.stop(); return }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const mime = MediaRecorder.isTypeSupported('audio/webm') ? 'audio/webm' : 'audio/mp4'
      const rec = new MediaRecorder(stream, { mimeType: mime })
      chunks.current = []
      rec.ondataavailable = e => { if (e.data.size > 0) chunks.current.push(e.data) }
      rec.onstop = () => {
        stream.getTracks().forEach(tr => tr.stop())
        setRecording(false)
        const blob = new Blob(chunks.current, { type: mime })
        send(null, blob, mime === 'audio/webm' ? 'voice-note.webm' : 'voice-note.m4a')
      }
      rec.start(); recRef.current = rec; setRecording(true)
    } catch { setErr('Microphone permission was blocked. Allow it in the browser, or attach an audio file instead.') }
  }

  function pickNumber() {
    const n = normalizePhone(newNum)
    if (!n) { setErr('Enter a valid mobile number: 03XX XXXXXXX or +92 3XX XXXXXXX'); return }
    setPhone(n); setNewNum(''); setErr(null)
  }

  return (
    <section className="flex h-full min-h-0 min-w-0 flex-col">
      <div className={clsx('flex min-h-0 flex-1 flex-col overflow-hidden rounded-2xl bg-sheet shadow-card', compact && 'rounded-2xl')}>
        {/* header */}
        <div className="flex flex-wrap items-center justify-between gap-2 bg-spine px-4 py-3 text-spine-ink">
          <div className="flex min-w-0 flex-1 items-center gap-2.5">
            <div className="grid size-9 shrink-0 place-items-center rounded-full bg-white/15 text-sm font-bold">
              {(current?.name ?? '#').slice(0, 1)}
            </div>
            <div className="min-w-0 flex-1">
              <select aria-label="Customer number" value={phone} onChange={e => setPhone(e.target.value)}
                className="w-full truncate bg-transparent text-[13.5px] font-semibold outline-none [&>option]:text-ink">
                {!convs.some((c: any) => c.phone === phone) && <option value={phone}>{phone}</option>}
                {convs.map((c: any) => <option key={c.phone} value={c.phone}>{c.name ? `${c.name} · ${c.phone}` : `${c.phone} (new)`}</option>)}
              </select>
              <div className="truncate text-[11px] text-spine-ink/75">
                {current ? (current.type === 'new' ? 'New number · no history' : `${current.type} · khata Rs ${current.balance.toLocaleString()} / ${current.credit_limit.toLocaleString()}`) : 'New customer number'}
              </div>
            </div>
          </div>
          <div className="flex rounded-xl bg-black/25 p-0.5 text-[11.5px] font-semibold">
            <button type="button" onClick={() => setMode('customer')}
              className={clsx('inline-flex items-center gap-1 rounded-lg px-2.5 py-1 transition-colors', mode === 'customer' ? 'bg-white text-spine' : 'text-spine-ink/80 hover:text-white')}>
              <Smartphone className="size-3.5" /> Test as Customer
            </button>
            <button type="button" onClick={() => setMode('owner')}
              className={clsx('inline-flex items-center gap-1 rounded-lg px-2.5 py-1 transition-colors', mode === 'owner' ? 'bg-white text-spine' : 'text-spine-ink/80 hover:text-white')}>
              <MessageSquareReply className="size-3.5" /> Reply as Shop
            </button>
          </div>
        </div>

        <div className="flex items-center gap-2 border-b border-rule bg-page/60 px-3 py-2">
          <UserPlus className="size-3.5 shrink-0 text-muted" aria-hidden />
          <input value={newNum} onChange={e => setNewNum(e.target.value)} onKeyDown={e => e.key === 'Enter' && pickNumber()}
            placeholder="Enter any customer WhatsApp number (e.g. 0300 1234567)…" aria-label="New customer number"
            className="min-w-0 flex-1 bg-transparent text-[12.5px] outline-none placeholder:text-muted/70" />
          {newNum && <button onClick={pickNumber} className="rounded-lg bg-pen px-2.5 py-0.5 text-[11.5px] font-semibold text-white">Switch</button>}
        </div>

        {/* thread */}
        <div ref={scroller} className="ruled scroll-thin flex-1 space-y-2.5 overflow-y-auto px-4 py-3" aria-live="polite">
          {messages.length === 0 && (
            <div className="mx-auto mt-10 max-w-[300px] rounded-2xl bg-sheet shadow-card p-4 text-center text-[13px] text-muted shadow-xs">
              <p className="font-semibold text-ink">No messages with {phone} yet</p>
              <p className="mt-1">Send a text order, record a voice note, or attach a handwritten list photo below.</p>
            </div>
          )}
          {messages.map(m => <Bubble key={m.id} m={m} onTrace={onOpenTrace}
            options={m.id === lastOut?.id && pending ? m.options : []} onOption={o => { setMode('customer'); send(o) }} busy={busy} />)}
          {busy && <div className="ml-1 inline-flex gap-1 rounded-xl border border-rule bg-white px-3 py-2 shadow-xs"><Dot /><Dot d={150} /><Dot d={300} /></div>}
        </div>

        {/* composer */}
        <div className="relative border-t border-rule bg-sheet p-3">
          {showSamples && (
            <div className="absolute inset-x-3 bottom-full mb-2 max-h-64 overflow-y-auto rounded-2xl bg-sheet shadow-card p-2 shadow-xl scroll-thin">
              <div className="px-2 pb-1.5 pt-0.5 text-[11px] font-semibold uppercase tracking-wide text-muted">Sample customer messages</div>
              {samples.map((s: any, i: number) => (
                <button key={i} onClick={() => { setMode('customer'); setPhone(s.from); setText(s.text); setShowSamples(false) }}
                  className="block w-full rounded-xl px-2.5 py-1.5 text-left hover:bg-page">
                  <span className="block text-[12.5px] font-semibold text-ink">{s.label}</span>
                  <span className="block truncate text-[11.5px] text-muted">{s.text}</span>
                </button>
              ))}
            </div>
          )}
          {err && <div role="alert" className="mb-2 rounded-xl bg-rose-50 px-3 py-1.5 text-[12px] text-margin">{err}</div>}
          <div className="mb-1.5 flex items-center justify-between text-[11px] text-muted">
            <span>{mode === 'customer' ? 'Simulating incoming message FROM customer to your Sauda bot' : 'Sending direct shop owner message TO customer'}</span>
          </div>
          <div className="flex items-end gap-2">
            {mode === 'customer' && (
              <IconBtn label="Sample inputs" onClick={() => setShowSamples(s => !s)}><Lightbulb className="size-4" /></IconBtn>
            )}
            <textarea value={text} onChange={e => setText(e.target.value)} rows={2} disabled={busy}
              onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(text) } }}
              placeholder={mode === 'customer' ? '2 kg chawal, dedh dozen anday…' : 'Type a reply to the customer…'}
              aria-label="Message"
              className="min-h-[44px] min-w-0 flex-1 resize-none rounded-xl border border-rule bg-page/40 px-3 py-2 text-[13px] outline-none focus:border-pen focus:bg-white" />
            <div className="flex shrink-0 items-center gap-1.5">
              {mode === 'customer' && <>
                <IconBtn label="Attach photo of list" onClick={() => imgInput.current?.click()}><ImagePlus className="size-4" /></IconBtn>
                <IconBtn label="Attach audio file" onClick={() => audInput.current?.click()}><Paperclip className="size-4" /></IconBtn>
                <IconBtn label={recording ? 'Stop and send voice note' : 'Record voice note'} onClick={toggleRecord} active={recording}>
                  {recording ? <Square className="rec size-4" /> : <Mic className="size-4" />}
                </IconBtn>
              </>}
              <button onClick={() => send(text)} disabled={busy || !text.trim()} aria-label="Send"
                className="grid size-9 place-items-center rounded-xl bg-pen text-white shadow-xs hover:bg-blue-700 disabled:opacity-40"><Send className="size-4" /></button>
            </div>
          </div>
          <input ref={imgInput} type="file" accept="image/*" capture="environment" hidden
            onChange={e => { const f = e.target.files?.[0]; if (f) { setMode('customer'); send(text || null, f, f.name) } e.target.value = '' }} />
          <input ref={audInput} type="file" accept="audio/*,.ogg,.opus,.m4a,.mp3,.wav,.webm" hidden
            onChange={e => { const f = e.target.files?.[0]; if (f) { setMode('customer'); send(text || null, f, f.name) } e.target.value = '' }} />
        </div>
      </div>
    </section>
  )
}

function Dot({ d = 0 }: { d?: number }) {
  return <span className="size-1.5 animate-bounce rounded-full bg-muted" style={{ animationDelay: `${d}ms` }} />
}

function IconBtn({ label, onClick, children, active }: { label: string; onClick: () => void; children: React.ReactNode; active?: boolean }) {
  return (
    <button type="button" onClick={onClick} aria-label={label} title={label}
      className={clsx('grid size-9 place-items-center rounded-xl border border-rule transition-colors', active ? 'border-margin bg-margin text-white' : 'bg-white text-muted hover:bg-page hover:text-ink')}>
      {children}
    </button>
  )
}

function Bubble({ m, options, onOption, busy, onTrace }: { m: Msg; options: { label: string; value: string }[]; onOption: (o: string) => void; busy: boolean; onTrace: (id: number) => void }) {
  const mine = m.direction === 'in'
  return (
    <div className={clsx('flex flex-col', mine ? 'items-end' : 'items-start')}>
      <div className={clsx('max-w-[85%] rounded-2xl px-3.5 py-2.5 text-[13px] shadow-xs',
        mine ? 'rounded-br-sm bg-leaf-soft text-ink border border-emerald-200/70' : 'rounded-bl-sm border border-rule bg-white')}>
        {m.kind === 'audio' && m.media_url && <audio controls src={m.media_url} className="mb-1.5 h-8 w-56 max-w-full" />}
        {m.kind === 'image' && m.media_url && <img src={m.media_url} alt="Shopping list photo" className="mb-1.5 max-h-48 rounded-xl" />}
        {m.text && <WaText text={m.text} />}
        {m.transcript && m.kind !== 'text' && (
          <div className="mt-1.5 border-t border-rule-soft pt-1 text-[11.5px] italic text-muted">“{m.transcript}”</div>
        )}
        {m.attachment?.type === 'invoice' && (
          <a href={m.attachment.url} target="_blank" rel="noreferrer"
            className="perf mt-2 flex items-center gap-2 rounded-xl border border-rule bg-page/60 px-3 py-2 text-[12px] font-semibold text-pen hover:bg-page">
            <FileText className="size-4" /> {m.attachment.label}
          </a>
        )}
        <div className="mt-1 flex items-center justify-end gap-2 text-[10px] text-muted">
          {m.trace_id && <button onClick={() => onTrace(m.trace_id!)} className="underline decoration-dotted hover:text-pen">trace</button>}
          {new Date(m.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
        </div>
      </div>
      {options.length > 0 && (
        <div className="mt-1.5 flex max-w-[92%] flex-wrap gap-1.5">
          {options.map(o => (
            <button key={o.value + o.label} disabled={busy} onClick={() => onOption(o.label)}
              className="rounded-full border border-pen/40 bg-white px-3 py-1 text-[12px] font-semibold text-pen shadow-xs hover:bg-pen-soft disabled:opacity-50">
              {o.label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

/** Render WhatsApp-style *bold*, _italic_ and ~strike~ */
export function WaText({ text }: { text: string }) {
  const parts = text.split(/(\*[^*\n]+\*|_[^_\n]+_|~[^~\n]+~)/g)
  return (
    <div className="whitespace-pre-wrap break-words">
      {parts.map((p, i) => {
        if (/^\*[^*]+\*$/.test(p)) return <strong key={i}>{p.slice(1, -1)}</strong>
        if (/^_[^_]+_$/.test(p)) return <em key={i} className={p.includes('changed') || p.includes('new') ? 'marker not-italic' : 'text-muted'}>{p.slice(1, -1)}</em>
        if (/^~[^~]+~$/.test(p)) return <s key={i} className="text-margin">{p.slice(1, -1)}</s>
        return <span key={i}>{p}</span>
      })}
    </div>
  )
}

/** Pakistani mobile (03XXXXXXXXX / 923XXXXXXXXX / +92 3XX…) or international +<country><number> (11-15 digits). */
export function normalizePhone(raw: string): string | null {
  const s = raw.trim()
  const d = s.replace(/[\s\-().]/g, '')
  if (!/^\+?\d+$/.test(d)) return null
  const digits = d.replace('+', '')
  let pk = ''
  if (/^03\d{9}$/.test(digits)) pk = '92' + digits.slice(1)
  else if (/^923\d{9}$/.test(digits)) pk = digits
  else if (/^3\d{9}$/.test(digits)) pk = '92' + digits
  if (pk) return `+92-${pk.slice(2, 5)}-${pk.slice(5)}`
  if (d.startsWith('+') && digits.length >= 11 && digits.length <= 15 && !digits.startsWith('0')) return '+' + digits
  return null
}
