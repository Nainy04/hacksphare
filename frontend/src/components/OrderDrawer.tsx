import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Copy, ExternalLink, FileDown, X, PackageCheck, Truck, Ban, Check, CheckCircle2 } from 'lucide-react'
import clsx from 'clsx'
import { api, qty, rs, STATUS_LABEL, type Line } from '../api'
import { WaText } from './Phone'

export function OrderDrawer({ id, onClose }: { id: number; onClose: () => void }) {
  const qc = useQueryClient()
  const { data: o } = useQuery({ queryKey: ['order', id], queryFn: () => api.order(id), refetchInterval: 3000 })
  const { data: products = [] } = useQuery({ queryKey: ['products'], queryFn: api.products })
  const [ver, setVer] = useState<number | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const status = useMutation({
    mutationFn: (s: string) => api.setStatus(id, s),
    onSuccess: (res) => { qc.invalidateQueries(); setMsg(`Order #${res.id} moved to ${STATUS_LABEL[res.status] ?? res.status}. Stock & ledger synced.`) },
    onError: (e: any) => setMsg(e.message),
  })
  const correct = useMutation({
    mutationFn: ({ line, sku }: { line: Line; sku: string }) => api.correct(id, line.id, sku),
    onSuccess: (r) => { qc.invalidateQueries(); setMsg(`Saved. Next time "${r.learned.phrase}" from this customer matches ${r.learned.to}.`) },
    onError: (e: any) => setMsg(e.message),
  })
  if (!o) return null
  const v = ver ?? o.version
  const rev = o.revisions?.find(r => r.version === v)
  const diff = rev && rev.version > 1 ? rev.diff : null
  const changed = new Set<number>((diff?.changed ?? []).map(Number))
  const added = new Set<number>((diff?.added ?? []).map(Number))
  const canConfirm = ['pending_clarification', 'pending_confirmation', 'pending_owner_approval'].includes(o.status) &&
    (o.lines ?? []).some(l => l.active && l.sku && l.qty > 0) &&
    !(o.lines ?? []).some(l => l.active && (!l.sku || l.qty <= 0))

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-ink/35 backdrop-blur-xs" onClick={onClose}>
      <aside role="dialog" aria-label={`Order ${o.id}`} onClick={e => e.stopPropagation()}
        className="flex h-full w-full max-w-[560px] flex-col overflow-hidden bg-sheet shadow-2xl">
        <header className="flex items-start gap-3 border-b border-rule px-5 py-4">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-xl font-bold">Order #{o.id}</h2>
              <StatusPill s={o.status} />
              {o.version > 0 && <span className="rounded-md bg-pen-soft px-2 py-0.5 text-[11px] font-semibold text-pen">v{o.version}</span>}
            </div>
            <p className="mt-0.5 truncate text-[13px] text-muted">{o.customer.name ?? 'New customer'} · {o.customer.phone} ({o.customer.type})</p>
          </div>
          <button onClick={onClose} aria-label="Close" className="rounded-xl p-1.5 text-muted hover:bg-page hover:text-ink"><X className="size-5" /></button>
        </header>

        <div className="scroll-thin flex-1 space-y-5 overflow-y-auto px-5 py-4">
          <div className="flex flex-wrap gap-2">
            {canConfirm && (
              <Act onClick={() => status.mutate('confirmed')} icon={<CheckCircle2 className="size-4" />}>Confirm &amp; deduct stock</Act>
            )}
            {o.status === 'confirmed' && <Act onClick={() => status.mutate('packed')} icon={<PackageCheck className="size-4" />}>Mark packed</Act>}
            {(o.status === 'packed' || o.status === 'confirmed') && <Act onClick={() => status.mutate('delivered')} icon={<Truck className="size-4" />}>Mark delivered</Act>}
            {o.status === 'packed' && <Act ghost onClick={() => status.mutate('confirmed')}>Unpack</Act>}
            {['confirmed', 'packed', 'pending_clarification', 'pending_confirmation', 'pending_owner_approval'].includes(o.status) &&
              <Act ghost danger onClick={() => confirm(`Cancel order #${o.id}? Stock and khata will be restored.`) && status.mutate('cancelled')} icon={<Ban className="size-4" />}>Cancel order</Act>}
          </div>
          {msg && <p role="status" className="rounded-xl border border-pen/20 bg-pen-soft px-3 py-2 text-[13px] text-pen">{msg}</p>}

          <section>
            <div className="mb-2 flex items-center justify-between gap-2">
              <h3 className="font-semibold">Order items</h3>
              <span className="text-[11.5px] text-muted">Wrong match? Pick the right item and the bot learns it.</span>
            </div>
            <ul className="divide-y divide-rule-soft rounded-2xl border border-rule bg-white">
              {o.lines?.map(l => (
                <li key={l.id} className={clsx('px-3.5 py-2.5', !l.active && 'opacity-50')}>
                  <div className="flex items-start gap-3">
                    <div className="min-w-0 flex-1">
                      <div className={clsx('font-semibold', !l.active && 'line-through')}>{qty(l.qty, l.unit)} {l.name}</div>
                      <div className="text-[12px] text-muted">
                        said “{l.raw_text}” · {l.match_reason || 'matched'}{l.substituted_from ? ` · substitute for ${l.substituted_from}` : ''}
                        {l.pending.length > 0 && <span className="ml-1 rounded bg-marker px-1.5 py-0.5 text-[11px] font-medium text-ink">asking: {l.pending.join(', ').replace(/_/g, ' ')}</span>}
                      </div>
                    </div>
                    <div className="shrink-0 text-right">
                      <div className="font-bold text-pen">{rs(l.line_total)}</div>
                      <div className="text-[11px] text-muted">@ {l.unit_price}{l.bulk_applied ? ' bulk' : ''}</div>
                    </div>
                  </div>
                  {l.active && !['packed', 'delivered', 'cancelled'].includes(o.status) && (
                    <select aria-label="Correct item" value={l.sku ?? ''} onChange={e => e.target.value && correct.mutate({ line: l, sku: e.target.value })}
                      className="mt-2 rounded-lg border border-rule bg-page/50 px-2 py-1 text-[12px] outline-none focus:border-pen">
                      {!l.sku && <option value="">Choose item…</option>}
                      {products.map(p => <option key={p.sku} value={p.sku}>{p.sku} {p.name}</option>)}
                    </select>
                  )}
                </li>
              ))}
            </ul>
            <dl className="mt-3 grid grid-cols-2 gap-y-1.5 rounded-2xl border border-rule bg-page/40 p-3.5 text-[13px]">
              <dt className="text-muted">Subtotal</dt><dd className="text-right font-medium">{rs(o.subtotal)}</dd>
              {o.discount > 0 && <><dt className="text-muted">Bulk discount</dt><dd className="text-right font-medium text-leaf">-{rs(o.discount)}</dd></>}
              <dt className="font-bold">Total</dt><dd className="text-right text-lg font-bold text-pen">{rs(o.total)}</dd>
              <dt className="text-muted">Payment</dt><dd className="text-right">{o.payment_mode === 'credit' ? 'Credit (khata)' : 'Cash on delivery'}</dd>
              <dt className="text-muted">Delivery</dt><dd className="text-right">{o.delivery_date ?? 'today'}</dd>
            </dl>
          </section>

          {(o.revisions?.length ?? 0) > 0 && (
            <section>
              <div className="mb-2 flex items-center justify-between">
                <h3 className="font-semibold">Invoice versions</h3>
                <div className="flex gap-1">
                  {o.revisions!.map(r => (
                    <button key={r.version} onClick={() => setVer(r.version)}
                      className={clsx('rounded-lg px-2.5 py-1 text-[12px] font-semibold', r.version === v ? 'bg-pen text-white' : 'bg-page text-ink hover:bg-rule-soft')}>v{r.version}</button>
                  ))}
                </div>
              </div>
              {rev && (
                <div className="ledger ledger-pad rounded-2xl border border-rule py-3 pr-3.5">
                  <div className="mb-1.5 text-[12px] text-muted">{rev.reason} · {new Date(rev.created_at).toLocaleString()}</div>
                  {rev.snapshot.lines.map((l: any) => (
                    <div key={l.line_id} className="flex justify-between py-0.5 text-[13px]">
                      <span className={clsx(changed.has(l.line_id) && 'marker', added.has(l.line_id) && 'rounded bg-leaf-soft px-1')}>{qty(l.qty, l.unit)} {l.name}
                        {changed.has(l.line_id) && <span className="ml-1 text-[11px] text-muted">(was {diff.before[l.line_id]?.qty})</span>}</span>
                      <span className={clsx(changed.has(l.line_id) && 'marker')}>{rs(l.line_total)}</span>
                    </div>
                  ))}
                  {(diff?.removed ?? []).map((l: any) => (
                    <div key={'r' + l.line_id} className="flex justify-between py-0.5 text-[13px] text-margin line-through"><span>{qty(l.qty, l.unit)} {l.name}</span><span>{rs(l.line_total)}</span></div>
                  ))}
                  <div className="mt-2 flex justify-between border-t border-rule pt-1.5 font-bold">
                    <span>Total {diff && diff.total_before !== rev.snapshot.total && <span className="text-[12px] font-normal text-muted">(was {rs(diff.total_before)})</span>}</span>
                    <span className="text-pen">{rs(rev.snapshot.total)}</span>
                  </div>
                  {diff?.fields?.includes('delivery_date') && <div className="mt-1 text-[12px]"><span className="marker">Delivery changed to {rev.snapshot.delivery_date}</span></div>}
                </div>
              )}
              <a href={`/api/orders/${o.id}/invoice.pdf?version=${v}`} target="_blank" rel="noreferrer"
                className="mt-2.5 inline-flex items-center gap-1.5 rounded-xl bg-pen px-3.5 py-2 text-[13px] font-semibold text-white hover:bg-blue-700">
                <FileDown className="size-4" /> Open PDF invoice v{v} (English / اردو)
              </a>
            </section>
          )}

          {o.whatsapp && (
            <section>
              <h3 className="mb-2 font-semibold">WhatsApp confirmation</h3>
              <div className="rounded-2xl border border-rule bg-leaf-soft/60 p-3.5 text-[13px]"><WaText text={o.whatsapp.text} /></div>
              <div className="mt-2 flex flex-wrap gap-2">
                <Act ghost onClick={() => { navigator.clipboard.writeText(o.whatsapp!.text); setMsg('Copied to clipboard') }} icon={<Copy className="size-4" />}>Copy text</Act>
                <a href={o.whatsapp.link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 rounded-xl border border-rule bg-white px-3.5 py-2 text-[13px] font-semibold hover:bg-page">
                  <ExternalLink className="size-4" /> Open in WhatsApp
                </a>
              </div>
            </section>
          )}
          {o.risk_flags.length > 0 && (
            <section>
              <h3 className="mb-1.5 font-semibold">Risk flags</h3>
              <ul className="space-y-1.5 text-[13px]">{o.risk_flags.map((f: any, i: number) => <li key={i} className="rounded-xl bg-chili-soft px-3 py-2 text-chili">{f.reason ?? f.code}</li>)}</ul>
            </section>
          )}
        </div>
      </aside>
    </div>
  )
}

export function StatusPill({ s }: { s: string }) {
  const tone: Record<string, string> = {
    pending_clarification: 'bg-amber-100 text-amber-900',
    pending_confirmation: 'bg-blue-100 text-blue-800',
    pending_owner_approval: 'bg-rose-100 text-rose-800',
    confirmed: 'bg-slate-900 text-white',
    packed: 'bg-spine text-spine-ink',
    delivered: 'bg-emerald-100 text-emerald-800',
    cancelled: 'bg-slate-100 text-slate-500 line-through',
  }
  return <span className={clsx('inline-flex items-center rounded-full px-2.5 py-0.5 text-[11px] font-semibold', tone[s])}>{STATUS_LABEL[s] ?? s}</span>
}

export function Act({ children, onClick, icon, ghost, danger }: { children: React.ReactNode; onClick: () => void; icon?: React.ReactNode; ghost?: boolean; danger?: boolean }) {
  return (
    <button onClick={onClick} className={clsx('inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-[13px] font-semibold transition-colors',
      ghost ? 'border border-rule bg-white hover:bg-page' : 'bg-spine text-white hover:bg-spine-deep', danger && 'text-margin hover:bg-rose-50')}>
      {icon ?? (ghost ? null : <Check className="size-4" />)}{children}
    </button>
  )
}
