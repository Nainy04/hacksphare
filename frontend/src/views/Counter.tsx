import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle2, Copy, CreditCard, MessageSquareWarning, PackageOpen, ShieldAlert, Truck } from 'lucide-react'
import clsx from 'clsx'
import { api, qty, rs, timeAgo, type Decision, type Order } from '../api'

const COLUMNS: { key: string; title: string; ur: string; statuses: string[]; accent: string }[] = [
  { key: 'clarify', title: 'Clarifying', ur: 'وضاحت', statuses: ['pending_clarification', 'pending_confirmation'], accent: 'bg-amber-400' },
  { key: 'approval', title: 'Approval', ur: 'منظوری', statuses: ['pending_owner_approval'], accent: 'bg-rose-500' },
  { key: 'new', title: 'Confirmed', ur: 'نیا', statuses: ['confirmed'], accent: 'bg-blue-600' },
  { key: 'packed', title: 'Packed', ur: 'پیک', statuses: ['packed'], accent: 'bg-spine' },
  { key: 'delivered', title: 'Delivered', ur: 'پہنچ گیا', statuses: ['delivered'], accent: 'bg-leaf' },
]

export function Board({ onOpen }: { onOpen: (id: number) => void }) {
  const qc = useQueryClient()
  const { data: orders = [] } = useQuery({ queryKey: ['orders'], queryFn: api.orders, refetchInterval: 2500 })
  const move = useMutation({
    mutationFn: ({ id, s }: { id: number; s: string }) => api.setStatus(id, s),
    onSuccess: () => qc.invalidateQueries(),
  })
  return (
    <div className="min-h-0 min-w-0 flex-1 overflow-x-auto pb-1 scroll-thin">
      <div className="grid h-full min-h-[340px] min-w-[780px] grid-cols-5 gap-3">
        {COLUMNS.map(col => {
          const list = orders.filter(o => col.statuses.includes(o.status))
          return (
            <section key={col.key} className="flex min-h-0 min-w-0 flex-col rounded-2xl border border-rule bg-page/70 p-2.5" aria-label={col.title}>
              <header className="mb-2.5 flex items-center justify-between gap-1 px-1">
                <div className="flex items-center gap-1.5 min-w-0">
                  <span className={clsx('size-2 shrink-0 rounded-full', col.accent)} />
                  <h3 className="truncate text-[13px] font-bold">{col.title}</h3>
                  <span className="rounded-full bg-white px-1.5 py-0.5 text-[11px] font-semibold text-muted shadow-2xs">{list.length}</span>
                </div>
                <span className="urdu shrink-0 text-[12px] text-muted">{col.ur}</span>
              </header>
              <div className="scroll-thin min-h-0 flex-1 space-y-2 overflow-y-auto pr-0.5">
                {list.length === 0 && (
                  <div className="rounded-xl border border-dashed border-rule p-3 text-center text-[12px] text-muted/80">No orders</div>
                )}
                {list.map(o => <OrderCard key={o.id} o={o} onOpen={onOpen} onMove={s => move.mutate({ id: o.id, s })} busy={move.isPending} />)}
              </div>
            </section>
          )
        })}
      </div>
    </div>
  )
}

function OrderCard({ o, onOpen, onMove, busy }: { o: Order; onOpen: (id: number) => void; onMove: (s: string) => void; busy: boolean }) {
  const canQuickConfirm = o.status === 'pending_confirmation' && o.items.length > 0 && !o.items.some(i => i.pending)
  return (
    <article className="group rounded-xl border border-rule bg-sheet p-3 shadow-2xs transition-shadow hover:shadow-md">
      <button onClick={() => onOpen(o.id)} className="block w-full text-left">
        <div className="flex items-center justify-between gap-1">
          <span className="font-mono text-[12px] font-bold text-ink">#{o.id}</span>
          <span className="flex items-center gap-1">
            {o.version > 1 && <span className="marker text-[10.5px] font-semibold">v{o.version}</span>}
            {o.payment_mode === 'credit' && <CreditCard className="size-3.5 text-chili" aria-label="credit" />}
            {(o.risk_flags.length > 0 || o.pending_decision > 0) && <ShieldAlert className="size-3.5 text-margin" aria-label="flagged" />}
          </span>
        </div>
        <div className="mt-0.5 truncate text-[13.5px] font-semibold text-ink">{o.customer.name ?? o.customer.phone}</div>
        <ul className="mt-1.5 space-y-0.5 text-[12px] text-muted">
          {o.items.slice(0, 3).map((i, k) => (
            <li key={k} className={clsx('truncate', i.pending && 'font-medium text-ink')}>
              {i.pending ? '? ' : ''}{i.qty ? qty(i.qty, i.unit) + ' ' : ''}{i.name}
            </li>
          ))}
          {o.items.length > 3 && <li className="text-[11px] font-medium text-pen">+{o.items.length - 3} more items</li>}
        </ul>
        <div className="mt-2 flex items-center justify-between border-t border-rule-soft pt-2">
          <span className="text-[13.5px] font-bold text-pen">{o.total ? rs(o.total) : '—'}</span>
          <span className="text-[10.5px] text-muted">{o.status === 'pending_confirmation' ? 'awaiting yes' : timeAgo(o.updated_at ?? o.created_at)}</span>
        </div>
      </button>
      {canQuickConfirm && (
        <MoveBtn disabled={busy} onClick={() => onMove('confirmed')} icon={<CheckCircle2 className="size-3.5" />}>Confirm</MoveBtn>
      )}
      {o.status === 'confirmed' && (
        <div className="mt-2 flex gap-1.5">
          <MoveBtn disabled={busy} onClick={() => onMove('packed')}>Pack</MoveBtn>
          <MoveBtn disabled={busy} onClick={() => onMove('delivered')} icon={<Truck className="size-3.5" />} accent>Deliver</MoveBtn>
        </div>
      )}
      {o.status === 'packed' && <MoveBtn disabled={busy} onClick={() => onMove('delivered')} icon={<Truck className="size-3.5" />} accent>Mark delivered</MoveBtn>}
    </article>
  )
}

function MoveBtn({ children, onClick, icon, accent, disabled }: { children: React.ReactNode; onClick: () => void; icon?: React.ReactNode; accent?: boolean; disabled?: boolean }) {
  return (
    <button disabled={disabled} onClick={onClick}
      className={clsx('mt-2 flex w-full items-center justify-center gap-1 rounded-lg border px-2 py-1.5 text-[11.5px] font-semibold transition-colors disabled:opacity-50',
        accent ? 'border-leaf/30 bg-leaf-soft text-leaf hover:bg-emerald-100' : 'border-rule bg-page/60 text-ink hover:bg-page')}>
      {icon}{children}
    </button>
  )
}

const DTYPE: Record<string, { icon: any; label: string }> = {
  credit_approval: { icon: CreditCard, label: 'Credit approval' }, packed_edit: { icon: PackageOpen, label: 'Packed order change' },
  complaint: { icon: MessageSquareWarning, label: 'Complaint' }, out_of_scope: { icon: MessageSquareWarning, label: 'Question' },
  price_dispute: { icon: AlertTriangle, label: 'Price dispute' }, duplicate: { icon: Copy, label: 'Duplicate' },
}

export function DecisionQueue({ onOpen, compact }: { onOpen: (id: number) => void; compact?: boolean }) {
  const { data = [] } = useQuery({ queryKey: ['decisions'], queryFn: () => api.decisions(), refetchInterval: 2500 })
  return (
    <div className="space-y-2.5">
      {data.length === 0 && (
        <p className="rounded-2xl border border-dashed border-rule bg-sheet p-3.5 text-[12px] text-muted">
          All clear. Credit approvals, complaints, and edits on packed orders land here.
        </p>
      )}
      {data.map(d => <DecisionCard key={d.id} d={d} onOpen={onOpen} compact={compact} />)}
    </div>
  )
}

function DecisionCard({ d, onOpen, compact }: { d: Decision; onOpen: (id: number) => void; compact?: boolean }) {
  const qc = useQueryClient()
  const [note, setNote] = useState('')
  const [amount, setAmount] = useState<string>('')
  const [err, setErr] = useState<string | null>(null)
  const act = useMutation({
    mutationFn: (a: string) => api.resolve(d.id, a, note || undefined, amount ? Number(amount) : undefined),
    onSuccess: () => qc.invalidateQueries(), onError: (e: any) => setErr(e.message),
  })
  const meta = DTYPE[d.type] ?? { icon: AlertTriangle, label: d.type }
  const Icon = meta.icon
  const isInfo = ['complaint', 'out_of_scope', 'price_dispute'].includes(d.type)
  return (
    <article className={clsx('rounded-2xl border bg-sheet p-3 shadow-2xs', d.severity === 'high' ? 'border-margin/40' : 'border-rule')}>
      <div className="flex items-start gap-2.5">
        <span className={clsx('mt-0.5 grid size-7 shrink-0 place-items-center rounded-xl', d.severity === 'high' ? 'bg-rose-50 text-margin' : 'bg-page text-muted')}><Icon className="size-4" /></span>
        <div className="min-w-0 flex-1">
          <div className="text-[11px] font-medium text-muted">{meta.label} · {timeAgo(d.created_at)}</div>
          <h4 className="text-[13px] font-bold leading-snug">{d.title}</h4>
          <p className={clsx('mt-0.5 text-[12px] text-muted', compact && 'line-clamp-3')}>{d.detail}</p>
          {d.order_id && <button onClick={() => onOpen(d.order_id!)} className="mt-1 text-[11.5px] font-semibold text-pen underline decoration-dotted">Open order #{d.order_id}</button>}
        </div>
      </div>
      {err && <p className="mt-1.5 text-[12px] text-margin">{err}</p>}
      {isInfo && <input value={note} onChange={e => setNote(e.target.value)} placeholder="Reply to customer (optional)"
        className="mt-2.5 w-full rounded-xl border border-rule bg-page/40 px-2.5 py-1.5 text-[12px] outline-none focus:border-pen focus:bg-white" />}
      {d.type === 'credit_approval' && !d.order_id && <input value={amount} onChange={e => setAmount(e.target.value)} inputMode="numeric"
        placeholder={`Approve amount (asked ${rs(d.payload.amount ?? 0)})`} className="mt-2.5 w-full rounded-xl border border-rule bg-page/40 px-2.5 py-1.5 text-[12px] outline-none focus:border-pen focus:bg-white" />}
      <div className="mt-2.5 flex gap-1.5">
        {isInfo ? <>
          <Btn primary onClick={() => act.mutate('resolve')}>{note ? 'Send reply & close' : 'Mark handled'}</Btn>
        </> : d.type === 'duplicate' ? <>
          <Btn onClick={() => act.mutate('dismiss')}>Keep ignored</Btn>
          <Btn onClick={() => act.mutate('approve')}>Treat as new</Btn>
        </> : <>
          <Btn primary onClick={() => act.mutate(amount ? 'correct' : 'approve')}>{amount ? `Approve ${rs(Number(amount))}` : 'Approve'}</Btn>
          <Btn onClick={() => act.mutate('reject')}>Reject</Btn>
        </>}
      </div>
    </article>
  )
}

function Btn({ children, onClick, primary }: { children: React.ReactNode; onClick: () => void; primary?: boolean }) {
  return <button onClick={onClick} className={clsx('flex-1 rounded-xl px-2.5 py-1.5 text-[12px] font-semibold transition-colors', primary ? 'bg-spine text-white hover:bg-spine-deep' : 'border border-rule bg-white hover:bg-page')}>{children}</button>
}

export function TodayPanel() {
  const { data: d } = useQuery({ queryKey: ['dashboard'], queryFn: api.dashboard, refetchInterval: 4000 })
  if (!d) return <div className="h-44 animate-pulse rounded-2xl bg-rule-soft" />
  return (
    <div className="space-y-3">
      <div className="ledger ledger-pad rounded-2xl border border-rule py-3.5 pr-4 shadow-2xs">
        <div className="flex items-center justify-between text-[12px] text-muted">
          <span>Sales today</span>
          <span className="urdu text-[13px]">آج کی بکری</span>
        </div>
        <div className="mt-0.5 text-[28px] font-extrabold leading-tight tracking-tight text-pen">{rs(d.revenue)}</div>
        <div className="mt-2 grid grid-cols-3 gap-2 border-t border-rule-soft pt-2 text-[12px]">
          <Stat k="Orders" v={d.orders} /><Stat k="Cash" v={rs(d.cash_sales)} /><Stat k="Credit" v={rs(d.credit_sales)} />
        </div>
        <div className="mt-2 text-[12px] text-muted">Khata outstanding <b className="text-ink">{rs(d.outstanding_credit)}</b></div>
      </div>

      <div className="rounded-2xl border border-rule bg-sheet p-3.5 shadow-2xs">
        <h3 className="mb-2 text-[13px] font-bold">Low stock alerts</h3>
        {d.low_stock.length === 0 ? <p className="text-[12px] text-muted">All items above their reorder level.</p> :
          <ul className="space-y-1.5">{d.low_stock.map((p: any) => (
            <li key={p.sku} className="flex items-center justify-between gap-2 text-[12.5px]">
              <span className="truncate font-medium">{p.name}</span>
              <span className={clsx('shrink-0 rounded-full px-2 py-0.5 text-[11px] font-bold', p.stock <= 0 ? 'bg-rose-50 text-margin' : 'bg-chili-soft text-chili')}>
                {p.stock <= 0 ? 'Out of stock' : qty(p.stock, p.unit)}
              </span>
            </li>))}
          </ul>}
      </div>

      <div className="rounded-2xl border border-rule bg-sheet p-3.5 text-[12px] text-muted shadow-2xs">
        <h3 className="mb-1 text-[13px] font-bold text-ink">AI usage today</h3>
        <p>{d.ai.gemini_calls} Gemini calls · {d.ai.tokens_today.toLocaleString()} tokens{d.ai.avg_model_ms ? ` · avg ${d.ai.avg_model_ms} ms` : ''}</p>
        <p className="mt-0.5">{d.ai.messages_today - d.ai.gemini_calls - d.ai.fallback_calls} replies resolved in code (0 tokens).</p>
        {d.ai.fallback_calls > 0 && <p className="mt-0.5 font-medium text-chili">{d.ai.fallback_calls} used rule fallback.</p>}
      </div>
    </div>
  )
}

function Stat({ k, v }: { k: string; v: any }) {
  return <div className="min-w-0"><div className="text-[11px] text-muted">{k}</div><div className="truncate font-bold text-ink">{v}</div></div>
}
