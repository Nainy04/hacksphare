import { useMemo, useState } from 'react'
import { AlertTriangle, ImageOff, Mic, Minus, Plus, RotateCcw, X } from 'lucide-react'
import clsx from 'clsx'
import { rs, type Analysis, type AnalysisItem } from '../api'

const LANG: Record<string, string> = { urdu: 'Urdu', roman_urdu: 'Roman Urdu', english: 'English', mixed: 'Urdu + English' }
const STATUS: Record<string, { label: string; tone: 'warn' | 'bad' | 'info' }> = {
  choose: { label: 'Choose one', tone: 'info' },
  not_in_catalog: { label: 'Not sold here', tone: 'bad' },
  needs_quantity: { label: 'How many?', tone: 'warn' },
  check_unit: { label: 'Check the unit', tone: 'warn' },
  out_of_stock: { label: 'Out of stock', tone: 'bad' },
  low_stock: { label: 'Low stock', tone: 'warn' },
}

type Row = AnalysisItem & { include: boolean; pick: string | null; q: number }

export type ConfirmPayload = { text?: string; items?: { sku: string; qty: number; item: string; raw_text: string }[] }

export function InputReview({ a, busy, onConfirm, onDiscard, onRetake }: {
  a: Analysis; busy: boolean; onConfirm: (p: ConfirmPayload) => void; onDiscard: () => void; onRetake: () => void
}) {
  const original = a.transcript_roman || a.transcript
  const [text, setText] = useState(original)
  const [rows, setRows] = useState<Row[]>(() => a.items.map(i => ({
    ...i, pick: i.sku, q: i.qty ?? 1,
    include: i.status !== 'not_in_catalog' && i.status !== 'out_of_stock',
  })))
  const textEdited = a.kind === 'audio' && text.trim() !== original.trim()
  const chosen = rows.filter(r => r.include && r.pick && r.q > 0)
  const estimate = useMemo(() => chosen.reduce((s, r) => {
    const price = r.pick === r.sku ? r.price : r.candidates.find(c => c.sku === r.pick)?.price
    return s + (price ?? 0) * r.q
  }, 0), [chosen])
  const set = (i: number, patch: Partial<Row>) => setRows(rs => rs.map((r, k) => (k === i ? { ...r, ...patch } : r)))

  if (!a.relevant) {
    return (
      <Panel a={a} onDiscard={onDiscard}>
        <div className="flex items-start gap-3 rounded-xl bg-[#fff4e5] p-3 text-[13.5px] text-[#8a4b00]">
          <ImageOff className="mt-0.5 size-4 shrink-0" />
          <p>{a.message}</p>
        </div>
        <div className="mt-3 flex justify-end gap-2">
          <button onClick={onDiscard} className={btn2}>Close</button>
          <button onClick={onRetake} className={btn1}>Choose another photo</button>
        </div>
      </Panel>
    )
  }

  return (
    <Panel a={a} onDiscard={onDiscard}>
      {a.kind === 'audio' ? (
        <label className="block">
          <span className="mb-1 flex items-center justify-between text-[12px] text-muted">
            <span>Recognized{a.language ? ` · ${LANG[a.language] ?? a.language}` : ''}</span>
            {textEdited && <button onClick={() => setText(original)} className="flex items-center gap-1 text-pen"><RotateCcw className="size-3" />Undo edits</button>}
          </span>
          <textarea value={text} onChange={e => setText(e.target.value)} rows={2}
            className="w-full resize-none rounded-xl border border-rule bg-sheet px-3 py-2 text-[14px] outline-none focus:border-pen" />
          {a.transcript && a.transcript !== text && /[؀-ۿ]/.test(a.transcript) && (
            <span dir="rtl" className="mt-1 block text-right text-[13px] text-muted" style={{ fontFamily: 'var(--font-urdu)' }}>{a.transcript}</span>
          )}
        </label>
      ) : (
        a.transcript && <details className="text-[12.5px] text-muted"><summary className="cursor-pointer">Text read from the photo</summary>
          <pre className="mt-1 whitespace-pre-wrap font-sans">{a.transcript}</pre></details>
      )}

      {textEdited ? (
        <p className="mt-3 rounded-xl bg-pen-soft px-3 py-2 text-[12.5px] text-[#0b4f9c]">You changed the words, so the items will be read again from your text.</p>
      ) : (
        <div className="mt-3">
          <div className="mb-1 text-[12px] text-muted">{rows.length ? 'Detected items' : 'No items found'}</div>
          <ul className="divide-y divide-rule overflow-hidden rounded-xl bg-page">
            {rows.map((r, i) => {
              const st = STATUS[r.status]
              const disabled = r.status === 'not_in_catalog'
              return (
                <li key={i} className={clsx('px-3 py-2.5', (!r.include || disabled) && 'opacity-55')}>
                  <div className="flex items-center gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-[14px] font-medium">{r.name ?? r.item}</div>
                      <div className="flex flex-wrap items-center gap-1.5 text-[12px] text-muted">
                        <span className="truncate">“{r.raw_text}”</span>
                        {st && <Badge tone={st.tone}>{st.label}</Badge>}
                        {r.uncertain && <Badge tone="warn">Unclear, please check</Badge>}
                      </div>
                    </div>
                    {!disabled && (
                      <div className="flex items-center gap-1">
                        <button aria-label="Less" onClick={() => set(i, { q: Math.max(0.25, +(r.q - stepFor(r)).toFixed(2)) })} className={step}><Minus className="size-3.5" /></button>
                        <input aria-label="Quantity" inputMode="decimal" value={r.q}
                          onChange={e => { const v = parseFloat(e.target.value); set(i, { q: isNaN(v) ? 0 : v }) }}
                          className="h-7 w-12 rounded-md border border-rule bg-sheet text-center text-[13px] outline-none focus:border-pen" />
                        <button aria-label="More" onClick={() => set(i, { q: +(r.q + stepFor(r)).toFixed(2) })} className={step}><Plus className="size-3.5" /></button>
                        <span className="w-10 text-[12px] text-muted">{unitOf(r)}</span>
                      </div>
                    )}
                    <button aria-label={r.include ? 'Remove item' : 'Add back'} disabled={disabled}
                      onClick={() => set(i, { include: !r.include })}
                      className="grid size-7 place-items-center rounded-full text-muted hover:bg-black/[0.06] disabled:opacity-40">
                      {r.include ? <X className="size-4" /> : <Plus className="size-4" />}
                    </button>
                  </div>
                  {r.status === 'choose' && r.include && (
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {r.candidates.map(c => (
                        <button key={c.sku} onClick={() => set(i, { pick: c.sku })}
                          className={clsx('rounded-full border px-2.5 py-1 text-[12px]', r.pick === c.sku ? 'border-pen bg-pen text-white' : 'border-rule bg-sheet hover:border-pen/50')}>
                          {c.name} · {rs(c.price)}/{c.unit}
                        </button>
                      ))}
                    </div>
                  )}
                </li>
              )
            })}
          </ul>
          {a.unclear_items.length > 0 && (
            <p className="mt-2 flex items-start gap-1.5 text-[12.5px] text-[#8a4b00]"><AlertTriangle className="mt-0.5 size-3.5 shrink-0" />Couldn't read: {a.unclear_items.join(', ')}. Add them by typing if you need them.</p>
          )}
          {a.message && !rows.length && <p className="mt-2 text-[13px] text-muted">{a.message}</p>}
        </div>
      )}

      <div className="mt-3 flex items-center justify-between gap-2">
        <span className="text-[12px] text-muted">{!textEdited && chosen.length > 0 && <>About {rs(Math.round(estimate))}. Final prices and stock are checked next.</>}</span>
        <div className="flex gap-2">
          <button onClick={onDiscard} className={btn2}>Discard</button>
          <button disabled={busy || (!textEdited && chosen.length === 0) || (textEdited && !text.trim())}
            onClick={() => onConfirm(textEdited ? { text: text.trim() } : {
              items: chosen.map(r => ({ sku: r.pick!, qty: r.q, item: r.item, raw_text: r.raw_text })),
            })} className={btn1}>
            {busy ? 'Adding…' : textEdited ? 'Send corrected text' : `Confirm and add to cart${chosen.length ? ` (${chosen.length})` : ''}`}
          </button>
        </div>
      </div>
    </Panel>
  )
}

function stepFor(r: Row) { return (r.unit ?? '') === 'kg' ? 0.5 : (r.unit ?? '') === 'dozen' ? 0.5 : 1 }
function unitOf(r: Row) {
  const u = r.pick && r.pick !== r.sku ? r.candidates.find(c => c.sku === r.pick)?.unit : r.unit
  return u === 'pack' ? 'pack' : u ?? ''
}

function Panel({ a, onDiscard, children }: { a: Analysis; onDiscard: () => void; children: React.ReactNode }) {
  return (
    <div className="sheet-in scroll-thin mx-4 mb-2 max-h-[62vh] overflow-y-auto rounded-2xl border border-rule bg-sheet p-3.5 shadow-float">
      <div className="mb-2.5 flex items-center gap-2.5">
        {a.kind === 'image'
          ? <img src={a.media_url} alt="Your photo" className="size-11 rounded-lg object-cover" />
          : <span className="grid size-11 place-items-center rounded-lg bg-pen-soft text-pen"><Mic className="size-5" /></span>}
        <div className="min-w-0 flex-1">
          <div className="text-[14px] font-semibold">{a.kind === 'image' ? 'Check your list' : 'Check your voice order'}</div>
          <div className="text-[12px] text-muted">Nothing is ordered until you confirm{a.ai?.latency_ms ? ` · read in ${(a.ai.latency_ms / 1000).toFixed(1)} s` : ''}</div>
        </div>
        <button onClick={onDiscard} aria-label="Close" className="grid size-7 place-items-center rounded-full bg-black/[0.05] text-muted hover:bg-black/[0.08]"><X className="size-4" /></button>
      </div>
      {children}
    </div>
  )
}

function Badge({ tone, children }: { tone: 'warn' | 'bad' | 'info'; children: React.ReactNode }) {
  return <span className={clsx('rounded px-1.5 py-px text-[11px] font-medium',
    tone === 'bad' ? 'bg-[#ffebee] text-margin' : tone === 'warn' ? 'bg-[#fff4e5] text-[#8a4b00]' : 'bg-pen-soft text-[#0b4f9c]')}>{children}</span>
}

const btn1 = 'h-8 rounded-lg bg-pen px-3.5 text-[13px] font-semibold text-white hover:bg-spine-deep disabled:opacity-40'
const btn2 = 'h-8 rounded-lg bg-black/[0.05] px-3.5 text-[13px] font-semibold text-ink hover:bg-black/[0.08]'
const step = 'grid size-7 place-items-center rounded-md bg-sheet text-ink ring-1 ring-rule hover:bg-black/[0.03]'
