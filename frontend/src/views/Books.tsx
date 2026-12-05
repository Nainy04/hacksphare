import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Download, History, Pencil, Plus, RotateCcw, Search, Upload, UserPlus, X } from 'lucide-react'
import clsx from 'clsx'
import { api, qty, rs, timeAgo, type Product } from '../api'
import { StatusPill } from '../components/OrderDrawer'

const th = 'px-3.5 py-2.5 text-left text-[11.5px] font-bold uppercase tracking-wide text-muted whitespace-nowrap'
const td = 'px-3.5 py-2.5 text-[13px]'

export function Page({ title, ur, actions, children }: { title: string; ur: string; actions?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="scroll-thin h-full min-h-0 w-full min-w-0 overflow-y-auto overflow-x-hidden">
      <div className="mx-auto flex min-h-full max-w-7xl flex-col gap-4 px-4 py-5 sm:px-6">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-baseline gap-3">
            <h1 className="text-xl font-extrabold tracking-tight sm:text-2xl">{title}</h1>
            <span className="urdu text-base text-muted sm:text-lg">{ur}</span>
          </div>
          {actions}
        </header>
        {children}
      </div>
    </div>
  )
}

export function OrdersView({ onOpen }: { onOpen: (id: number) => void }) {
  const { data = [], isLoading } = useQuery({ queryKey: ['orders'], queryFn: api.orders, refetchInterval: 3000 })
  const [q, setQ] = useState('')
  const [st, setSt] = useState('')
  const rows = data.filter(o => (!st || o.status === st) && (`${o.id} ${o.customer.name} ${o.customer.phone}`.toLowerCase().includes(q.toLowerCase())))
  return (
    <Page title="Orders" ur="آرڈرز" actions={
      <div className="flex flex-wrap gap-2">
        <div className="flex items-center gap-1.5 rounded-xl border border-rule bg-white px-3 py-1.5">
          <Search className="size-3.5 text-muted" />
          <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search name, phone, #" className="w-44 bg-transparent text-[13px] outline-none" />
        </div>
        <select value={st} onChange={e => setSt(e.target.value)} className="rounded-xl border border-rule bg-white px-3 py-1.5 text-[13px] outline-none">
          <option value="">All statuses</option>
          {['pending_clarification', 'pending_confirmation', 'pending_owner_approval', 'confirmed', 'packed', 'delivered', 'cancelled'].map(s => <option key={s} value={s}>{s.replace(/_/g, ' ')}</option>)}
        </select>
      </div>}>
      <div className="overflow-x-auto rounded-2xl border border-rule bg-sheet shadow-xs">
        <table className="w-full min-w-[700px]">
          <thead className="border-b border-rule bg-page/60"><tr><th className={th}>#</th><th className={th}>Customer</th><th className={th}>Items</th><th className={th}>Status</th><th className={th}>Version</th><th className={clsx(th, 'text-right')}>Total</th><th className={th}>Updated</th></tr></thead>
          <tbody className="divide-y divide-rule-soft">
            {isLoading && <tr><td colSpan={7} className={td}><div className="h-6 animate-pulse rounded bg-rule-soft" /></td></tr>}
            {!isLoading && rows.length === 0 && <tr><td colSpan={7} className={clsx(td, 'text-center py-8 text-muted')}>No orders yet. Orders from WhatsApp appear here automatically.</td></tr>}
            {rows.map(o => (
              <tr key={o.id} onClick={() => onOpen(o.id)} className="cursor-pointer transition-colors hover:bg-page/50">
                <td className={clsx(td, 'font-mono font-bold')}>{o.id}</td>
                <td className={td}><div className="font-medium">{o.customer.name ?? o.customer.phone}</div>{o.customer.name && <div className="text-[11px] text-muted">{o.customer.phone}</div>}</td>
                <td className={clsx(td, 'max-w-xs truncate text-muted')}>{o.items.map(i => `${qty(i.qty, i.unit)} ${i.name}`).join(', ')}</td>
                <td className={td}><StatusPill s={o.status} /></td>
                <td className={td}>{o.version ? `v${o.version}` : '—'}</td>
                <td className={clsx(td, 'text-right font-bold text-pen')}>{rs(o.total)}</td>
                <td className={clsx(td, 'text-muted')}>{timeAgo(o.updated_at ?? o.created_at)}</td>
              </tr>))}
          </tbody>
        </table>
      </div>
    </Page>
  )
}

export function StockView() {
  const qc = useQueryClient()
  const { data = [] } = useQuery({ queryKey: ['products'], queryFn: api.products, refetchInterval: 4000 })
  const [q, setQ] = useState('')
  const [lowOnly, setLowOnly] = useState(false)
  const [modalProduct, setModalProduct] = useState<Product | 'new' | null>(null)
  const [historySku, setHistorySku] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)

  const filtered = data.filter(p =>
    (!lowOnly || p.low) &&
    `${p.sku} ${p.name} ${p.aliases.join(' ')}`.toLowerCase().includes(q.toLowerCase()),
  )

  async function handleUpload(file: File) {
    setErr(null); setNotice(null)
    try {
      const res = await api.importFile('stock', file)
      qc.invalidateQueries()
      setNotice(`Stock CSV imported: ${res.created ?? 0} new items added, ${res.updated ?? 0} updated. AI & open orders now use the latest names and rates.`)
    } catch (e: any) {
      setErr(e.message)
    }
  }

  return (
    <Page title="Stock & Rates" ur="اسٹاک" actions={
      <div className="flex flex-wrap items-center gap-2">
        <button onClick={() => setModalProduct('new')}
          className="inline-flex items-center gap-1.5 rounded-xl bg-spine px-3.5 py-2 text-[13px] font-semibold text-white hover:bg-spine-deep">
          <Plus className="size-4" /> Add Stock Item
        </button>
        <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-rule bg-white px-3.5 py-2 text-[13px] font-semibold text-ink hover:bg-page">
          <Upload className="size-4 text-pen" /> Upload Stock CSV
          <input type="file" accept=".csv" hidden onChange={e => { const f = e.target.files?.[0]; if (f) handleUpload(f); e.target.value = '' }} />
        </label>
        <a href="/api/export/stock.xlsx" className="inline-flex items-center gap-1.5 rounded-xl border border-rule bg-white px-3.5 py-2 text-[13px] font-semibold text-ink hover:bg-page">
          <Download className="size-4" /> Export .xlsx
        </a>
      </div>
    }>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-muted">
          Stock deducts automatically on order confirmation &amp; delivery. Price/rate edits immediately update AI catalog understanding and open quotes.
        </p>
        <div className="flex items-center gap-2">
          <div className="flex items-center gap-1.5 rounded-xl border border-rule bg-white px-3 py-1.5">
            <Search className="size-3.5 text-muted" />
            <input value={q} onChange={e => setQ(e.target.value)} placeholder="Filter items…" className="w-40 bg-transparent text-[13px] outline-none" />
          </div>
          <button onClick={() => setLowOnly(v => !v)}
            className={clsx('rounded-xl border px-3 py-1.5 text-[12.5px] font-semibold', lowOnly ? 'border-chili bg-chili-soft text-chili' : 'border-rule bg-white text-muted hover:text-ink')}>
            Low stock only
          </button>
        </div>
      </div>

      {notice && <div className="rounded-xl border border-leaf/30 bg-leaf-soft px-3.5 py-2 text-[13px] font-medium text-leaf">{notice}</div>}
      {err && <div className="rounded-xl border border-margin/30 bg-rose-50 px-3.5 py-2 text-[13px] text-margin">{err}</div>}

      <div className="overflow-x-auto rounded-2xl border border-rule bg-sheet shadow-xs">
        <table className="w-full min-w-[920px]">
          <thead className="border-b border-rule bg-page/60">
            <tr>
              <th className={th}>Item</th>
              <th className={th}>Aliases</th>
              <th className={th}>Rate</th>
              <th className={th}>Bulk / Piece</th>
              <th className={th}>Stock</th>
              <th className={th}>Quick Stock</th>
              <th className={th}>Today&apos;s Rate</th>
              <th className={clsx(th, 'text-right')}>Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-rule-soft">
            {filtered.map(p => (
              <StockRow key={p.sku} p={p} onEdit={() => setModalProduct(p)} onHistory={() => setHistorySku(p.sku)} />
            ))}
            {filtered.length === 0 && (
              <tr><td colSpan={8} className="px-4 py-8 text-center text-[13px] text-muted">No matching stock items.</td></tr>
            )}
          </tbody>
        </table>
      </div>

      {modalProduct && (
        <ProductModal
          product={modalProduct === 'new' ? null : modalProduct}
          onClose={() => setModalProduct(null)}
          onSaved={(msg) => { setNotice(msg); setErr(null); setModalProduct(null) }}
        />
      )}
      {historySku && <MovementsModal sku={historySku} onClose={() => setHistorySku(null)} />}
    </Page>
  )
}

function StockRow({ p, onEdit, onHistory }: { p: Product; onEdit: () => void; onHistory: () => void }) {
  const qc = useQueryClient()
  const [stock, setStock] = useState('')
  const [price, setPrice] = useState('')
  const save = useMutation({
    mutationFn: (b: any) => api.patchProduct(p.sku, b),
    onSuccess: () => { qc.invalidateQueries(); setStock(''); setPrice('') },
  })
  return (
    <tr className={clsx('transition-colors hover:bg-page/40', p.low && 'bg-chili-soft/35')}>
      <td className={td}>
        <div className="font-semibold text-ink">{p.name}</div>
        <div className="text-[11px] text-muted"><span className="font-mono">{p.sku}</span> {p.name_ur && <span className="urdu ml-1">{p.name_ur}</span>}</div>
      </td>
      <td className={clsx(td, 'max-w-[180px] truncate text-[12px] text-muted')} title={p.aliases.join(', ')}>{p.aliases.join(', ') || '—'}</td>
      <td className={td}>
        <span className="font-bold text-pen">{rs(p.price)}</span><span className="text-[12px] text-muted">/{p.unit}</span>
        {p.price_source === 'daily price' && (
          <div className="mt-0.5"><span className="marker text-[10.5px] font-semibold">today (list {rs(p.base_price)})</span></div>
        )}
      </td>
      <td className={clsx(td, 'text-[12px] text-muted')}>
        {p.bulk_min_qty ? `${p.bulk_min_qty}+ ${p.unit}: ${rs(p.bulk_price!)}` : p.piece_price ? `${rs(p.piece_price)}/piece` : '—'}
      </td>
      <td className={td}>
        <span className={clsx('inline-flex rounded-full px-2.5 py-0.5 text-[12px] font-bold',
          p.stock <= 0 ? 'bg-rose-50 text-margin' : p.low ? 'bg-chili-soft text-chili' : 'bg-leaf-soft text-leaf')}>
          {qty(p.stock, p.unit)}
        </span>
      </td>
      <td className={td}>
        <form onSubmit={e => { e.preventDefault(); if (stock) save.mutate({ stock: Number(stock) }) }} className="flex gap-1">
          <input value={stock} onChange={e => setStock(e.target.value)} inputMode="decimal" placeholder={String(p.stock)}
            aria-label={`New stock for ${p.name}`} className="w-16 rounded-lg border border-rule bg-white px-2 py-1 text-[12px] outline-none focus:border-pen" />
          <button className="rounded-lg bg-page px-2.5 py-1 text-[11.5px] font-semibold hover:bg-rule-soft">Set</button>
        </form>
      </td>
      <td className={td}>
        <form onSubmit={e => { e.preventDefault(); if (price) save.mutate({ daily_price: Number(price) }) }} className="flex gap-1">
          <input value={price} onChange={e => setPrice(e.target.value)} inputMode="decimal" placeholder={String(p.price)}
            aria-label={`Today's price for ${p.name}`} className="w-16 rounded-lg border border-rule bg-white px-2 py-1 text-[12px] outline-none focus:border-pen" />
          <button className="rounded-lg bg-page px-2.5 py-1 text-[11.5px] font-semibold hover:bg-rule-soft">Set</button>
        </form>
      </td>
      <td className={clsx(td, 'text-right whitespace-nowrap')}>
        <div className="inline-flex gap-1">
          <button onClick={onEdit} title="Edit name, rate, unit & aliases"
            className="inline-flex items-center gap-1 rounded-lg border border-rule bg-white px-2.5 py-1 text-[12px] font-semibold hover:bg-page">
            <Pencil className="size-3.5" /> Edit
          </button>
          <button onClick={onHistory} title="View stock movements"
            className="inline-flex items-center rounded-lg border border-rule bg-white p-1.5 text-muted hover:bg-page hover:text-ink">
            <History className="size-3.5" />
          </button>
        </div>
      </td>
    </tr>
  )
}

function ProductModal({ product, onClose, onSaved }: { product: Product | null; onClose: () => void; onSaved: (msg: string) => void }) {
  const qc = useQueryClient()
  const isNew = !product
  const [sku, setSku] = useState(product?.sku ?? '')
  const [name, setName] = useState(product?.name ?? '')
  const [nameUr, setNameUr] = useState(product?.name_ur ?? '')
  const [aliases, setAliases] = useState(product?.aliases.join(', ') ?? '')
  const [unit, setUnit] = useState(product?.unit ?? 'kg')
  const [price, setPrice] = useState(product ? String(product.base_price) : '')
  const [dailyPrice, setDailyPrice] = useState(product?.price_source === 'daily price' ? String(product.price) : '')
  const [stock, setStock] = useState(product ? String(product.stock) : '0')
  const [bulkMin, setBulkMin] = useState(product?.bulk_min_qty ? String(product.bulk_min_qty) : '')
  const [bulkPrice, setBulkPrice] = useState(product?.bulk_price ? String(product.bulk_price) : '')
  const [lowThresh, setLowThresh] = useState(product ? String(product.low_stock_threshold) : '5')
  const [err, setErr] = useState<string | null>(null)

  const mut = useMutation({
    mutationFn: async () => {
      if (!name.trim()) throw new Error('Item name is required')
      if (!price || Number(price) < 0) throw new Error('Valid rate/price is required')
      if (isNew) {
        return api.createProduct({
          sku: sku.trim() || undefined,
          name: name.trim(),
          name_ur: nameUr.trim() || undefined,
          aliases,
          unit,
          price: Number(price),
          stock: Number(stock || 0),
          bulk_min_qty: bulkMin ? Number(bulkMin) : null,
          bulk_price: bulkPrice ? Number(bulkPrice) : null,
          low_stock_threshold: lowThresh ? Number(lowThresh) : null,
        })
      }
      const patch: any = {
        name: name.trim(),
        name_ur: nameUr.trim(),
        aliases,
        unit,
        price: Number(price),
        stock: Number(stock || 0),
        bulk_min_qty: bulkMin ? Number(bulkMin) : 0,
        bulk_price: bulkPrice ? Number(bulkPrice) : 0,
        low_stock_threshold: lowThresh ? Number(lowThresh) : 5,
      }
      if (dailyPrice.trim()) {
        patch.daily_price = Number(dailyPrice)
      } else if (product.price_source === 'daily price') {
        patch.clear_daily_price = true
      }
      return api.patchProduct(product.sku, patch)
    },
    onSuccess: (p) => {
      qc.invalidateQueries()
      onSaved(isNew ? `Added "${p.name}" (${p.sku}) at ${rs(p.price)}/${p.unit}.` : `Updated "${p.name}" — rate ${rs(p.price)}/${p.unit}, stock ${qty(p.stock, p.unit)}.`)
    },
    onError: (e: any) => setErr(e.message),
  })

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4 backdrop-blur-xs" onClick={onClose}>
      <div role="dialog" aria-label={isNew ? 'Add Stock Item' : `Edit ${product?.name}`} onClick={e => e.stopPropagation()}
        className="w-full max-w-lg rounded-2xl border border-rule bg-sheet p-5 shadow-2xl">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-bold">{isNew ? 'Add New Stock Item' : `Edit ${product.name}`}</h2>
          <button onClick={onClose} className="rounded-lg p-1.5 text-muted hover:bg-page"><X className="size-4" /></button>
        </div>
        <form onSubmit={e => { e.preventDefault(); mut.mutate() }} className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-[12px] font-semibold">Item Name *</label>
              <input value={name} onChange={e => setName(e.target.value)} placeholder="e.g. Chakki Atta (10kg)" required
                className="w-full rounded-xl border border-rule bg-white px-3 py-2 text-[13px] outline-none focus:border-pen" />
            </div>
            <div>
              <label className="mb-1 block text-[12px] font-semibold">SKU {isNew ? '(optional, auto-generated)' : ''}</label>
              <input value={sku} onChange={e => setSku(e.target.value)} disabled={!isNew} placeholder="e.g. ATTA-01"
                className="w-full rounded-xl border border-rule bg-white px-3 py-2 text-[13px] outline-none focus:border-pen disabled:bg-page/60 disabled:text-muted" />
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-[12px] font-semibold">Urdu Name (optional)</label>
              <input value={nameUr} onChange={e => setNameUr(e.target.value)} placeholder="چکی آٹا"
                className="urdu w-full rounded-xl border border-rule bg-white px-3 py-1.5 text-[13px] outline-none focus:border-pen" />
            </div>
            <div>
              <label className="mb-1 block text-[12px] font-semibold">Selling Unit *</label>
              <select value={unit} onChange={e => setUnit(e.target.value)}
                className="w-full rounded-xl border border-rule bg-white px-3 py-2 text-[13px] outline-none focus:border-pen">
                {['kg', 'pack', 'dozen', 'litre', 'piece'].map(u => <option key={u} value={u}>{u}</option>)}
              </select>
            </div>
          </div>

          <div>
            <label className="mb-1 block text-[12px] font-semibold">Search Aliases (Roman Urdu / common names, comma-separated)</label>
            <input value={aliases} onChange={e => setAliases(e.target.value)} placeholder="e.g. atta, flour, aata"
              className="w-full rounded-xl border border-rule bg-white px-3 py-2 text-[13px] outline-none focus:border-pen" />
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label className="mb-1 block text-[12px] font-semibold">Base Rate (Rs) *</label>
              <input value={price} onChange={e => setPrice(e.target.value)} inputMode="decimal" required placeholder="150"
                className="w-full rounded-xl border border-rule bg-white px-3 py-2 text-[13px] outline-none focus:border-pen" />
            </div>
            {!isNew && (
              <div>
                <label className="mb-1 block text-[12px] font-semibold">Today&apos;s Override (Rs)</label>
                <input value={dailyPrice} onChange={e => setDailyPrice(e.target.value)} inputMode="decimal" placeholder="Optional"
                  className="w-full rounded-xl border border-rule bg-white px-3 py-2 text-[13px] outline-none focus:border-pen" />
              </div>
            )}
            <div>
              <label className="mb-1 block text-[12px] font-semibold">Stock ({unit}) *</label>
              <input value={stock} onChange={e => setStock(e.target.value)} inputMode="decimal" required
                className="w-full rounded-xl border border-rule bg-white px-3 py-2 text-[13px] outline-none focus:border-pen" />
            </div>
            {isNew && (
              <div>
                <label className="mb-1 block text-[12px] font-semibold">Low Alert Level</label>
                <input value={lowThresh} onChange={e => setLowThresh(e.target.value)} inputMode="decimal"
                  className="w-full rounded-xl border border-rule bg-white px-3 py-2 text-[13px] outline-none focus:border-pen" />
              </div>
            )}
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label className="mb-1 block text-[12px] font-semibold">Bulk Min Qty</label>
              <input value={bulkMin} onChange={e => setBulkMin(e.target.value)} inputMode="decimal" placeholder="e.g. 10"
                className="w-full rounded-xl border border-rule bg-white px-3 py-2 text-[13px] outline-none focus:border-pen" />
            </div>
            <div>
              <label className="mb-1 block text-[12px] font-semibold">Bulk Rate (Rs)</label>
              <input value={bulkPrice} onChange={e => setBulkPrice(e.target.value)} inputMode="decimal" placeholder="e.g. 140"
                className="w-full rounded-xl border border-rule bg-white px-3 py-2 text-[13px] outline-none focus:border-pen" />
            </div>
            {!isNew && (
              <div>
                <label className="mb-1 block text-[12px] font-semibold">Low Alert Level</label>
                <input value={lowThresh} onChange={e => setLowThresh(e.target.value)} inputMode="decimal"
                  className="w-full rounded-xl border border-rule bg-white px-3 py-2 text-[13px] outline-none focus:border-pen" />
              </div>
            )}
          </div>

          {err && <p className="rounded-xl bg-rose-50 px-3 py-2 text-[12px] text-margin">{err}</p>}
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={onClose} className="rounded-xl border border-rule bg-white px-4 py-2 text-[13px] font-semibold hover:bg-page">Cancel</button>
            <button type="submit" disabled={mut.isPending} className="rounded-xl bg-spine px-4 py-2 text-[13px] font-semibold text-white hover:bg-spine-deep disabled:opacity-50">
              {mut.isPending ? 'Saving…' : isNew ? 'Add Stock Item' : 'Save Changes'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}

function MovementsModal({ sku, onClose }: { sku: string; onClose: () => void }) {
  const { data = [], isLoading } = useQuery({ queryKey: ['movements', sku], queryFn: () => api.movements(sku) })
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4 backdrop-blur-xs" onClick={onClose}>
      <div role="dialog" aria-label={`Stock movements ${sku}`} onClick={e => e.stopPropagation()}
        className="w-full max-w-lg rounded-2xl border border-rule bg-sheet p-5 shadow-2xl">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-lg font-bold">Stock Movements · <span className="font-mono">{sku}</span></h2>
          <button onClick={onClose} className="rounded-lg p-1.5 text-muted hover:bg-page"><X className="size-4" /></button>
        </div>
        <div className="scroll-thin max-h-80 overflow-y-auto rounded-xl border border-rule">
          <table className="w-full text-[12.5px]">
            <thead className="border-b border-rule bg-page/60">
              <tr><th className={th}>When</th><th className={th}>Change</th><th className={th}>After</th><th className={th}>Reason</th></tr>
            </thead>
            <tbody className="divide-y divide-rule-soft">
              {isLoading && <tr><td colSpan={4} className={td}>Loading…</td></tr>}
              {!isLoading && data.length === 0 && <tr><td colSpan={4} className={clsx(td, 'text-muted')}>No movements logged yet.</td></tr>}
              {data.map((m: any, i: number) => (
                <tr key={i}>
                  <td className={clsx(td, 'text-muted whitespace-nowrap')}>{new Date(m.created_at).toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })}</td>
                  <td className={clsx(td, 'font-bold', m.delta < 0 ? 'text-margin' : 'text-leaf')}>{m.delta > 0 ? `+${m.delta}` : m.delta}</td>
                  <td className={td}>{m.stock_after}</td>
                  <td className={clsx(td, 'text-muted')}>{m.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}

export function CustomersView({ onOpen }: { onOpen: (id: number) => void }) {
  const { data = [] } = useQuery({ queryKey: ['customers'], queryFn: api.customers, refetchInterval: 5000 })
  const [sel, setSel] = useState<number | null>(null)
  const [q, setQ] = useState('')
  const [showAdd, setShowAdd] = useState(false)
  const [editing, setEditing] = useState<any | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)

  const filtered = data.filter((x: any) => `${x.name ?? ''} ${x.phone} ${x.type}`.toLowerCase().includes(q.toLowerCase()))
  const id = sel ?? filtered[0]?.id ?? data[0]?.id
  const { data: c } = useQuery({ queryKey: ['customer', id], queryFn: () => api.customer(id!), enabled: !!id, refetchInterval: 4000 })
  const qc = useQueryClient()
  const [amt, setAmt] = useState('')
  const pay = useMutation({ mutationFn: () => api.payment(id!, Number(amt)), onSuccess: () => { setAmt(''); qc.invalidateQueries() } })

  async function handleUpload(file: File) {
    setErr(null); setNotice(null)
    try {
      const res = await api.importFile('customers', file)
      qc.invalidateQueries()
      setNotice(`Customers imported: ${res.created ?? 0} added, ${res.updated ?? 0} updated.`)
    } catch (e: any) {
      setErr(e.message)
    }
  }

  return (
    <Page title="Customers" ur="گاہک" actions={
      <div className="flex flex-wrap items-center gap-2">
        <button onClick={() => setShowAdd(true)}
          className="inline-flex items-center gap-1.5 rounded-xl bg-spine px-3.5 py-2 text-[13px] font-semibold text-white hover:bg-spine-deep">
          <UserPlus className="size-4" /> Add Customer
        </button>
        <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-rule bg-white px-3.5 py-2 text-[13px] font-semibold text-ink hover:bg-page">
          <Upload className="size-4 text-pen" /> Upload Customers (CSV / JSON)
          <input type="file" accept=".csv,.json" hidden onChange={e => { const f = e.target.files?.[0]; if (f) handleUpload(f); e.target.value = '' }} />
        </label>
      </div>
    }>
      {notice && <div className="rounded-xl border border-leaf/30 bg-leaf-soft px-3.5 py-2 text-[13px] font-medium text-leaf">{notice}</div>}
      {err && <div className="rounded-xl border border-margin/30 bg-rose-50 px-3.5 py-2 text-[13px] text-margin">{err}</div>}

      <div className="grid min-w-0 gap-4 md:grid-cols-[290px_1fr]">
        <div className="min-w-0 space-y-2">
          <div className="flex items-center gap-1.5 rounded-xl border border-rule bg-white px-3 py-1.5">
            <Search className="size-3.5 text-muted" />
            <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search customer or phone…" className="w-full bg-transparent text-[13px] outline-none" />
          </div>
          <ul className="scroll-thin max-h-[65vh] space-y-1.5 overflow-y-auto pr-0.5">
            {filtered.map((x: any) => (
              <li key={x.id}>
                <button onClick={() => setSel(x.id)}
                  className={clsx('w-full rounded-xl border px-3.5 py-2.5 text-left transition-colors',
                    x.id === id ? 'border-pen bg-pen-soft' : 'border-rule bg-sheet hover:bg-page/60')}>
                  <div className="truncate font-semibold">{x.name ?? x.phone}</div>
                  <div className="truncate text-[12px] text-muted">{x.phone} · {x.type}</div>
                  <div className="mt-0.5 flex justify-between text-[11.5px]">
                    <span className="text-muted">{x.orders} orders</span>
                    <span className={clsx('font-semibold', x.balance > 0 ? 'text-chili' : 'text-leaf')}>owes {rs(x.balance)}</span>
                  </div>
                </button>
              </li>
            ))}
          </ul>
        </div>

        {c && (
          <div className="min-w-0 space-y-4">
            <div className="ledger ledger-pad rounded-2xl border border-rule py-4 pr-4 shadow-xs">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h2 className="text-xl font-bold">{c.name ?? 'Unknown name'}</h2>
                  <p className="text-[13px] text-muted">{c.phone} · <span className="capitalize">{c.type}</span></p>
                </div>
                <button onClick={() => setEditing(c)}
                  className="inline-flex items-center gap-1 rounded-xl border border-rule bg-white px-3 py-1.5 text-[12px] font-semibold hover:bg-page">
                  <Pencil className="size-3.5" /> Edit
                </button>
              </div>
              <div className="mt-3 flex flex-wrap gap-6 text-[13px]">
                <div><div className="text-muted">Khata balance</div><div className="text-xl font-bold text-pen">{rs(c.balance)}</div></div>
                <div><div className="text-muted">Credit limit</div><div className="text-xl font-bold">{rs(c.credit_limit)}</div></div>
                <div><div className="text-muted">Available</div><div className="text-xl font-bold text-leaf">{rs(c.credit_limit - c.balance)}</div></div>
              </div>
              <form onSubmit={e => { e.preventDefault(); if (Number(amt) > 0) pay.mutate() }} className="mt-3 flex flex-wrap gap-2">
                <input value={amt} onChange={e => setAmt(e.target.value)} inputMode="decimal" placeholder="Payment received (Rs)"
                  className="rounded-xl border border-rule bg-white px-3 py-1.5 text-[13px] outline-none focus:border-pen" />
                <button className="rounded-xl bg-spine px-4 py-1.5 text-[13px] font-semibold text-white hover:bg-spine-deep">Record payment</button>
              </form>
            </div>
            <div className="grid gap-4 lg:grid-cols-2">
              <section className="rounded-2xl border border-rule bg-sheet p-4 shadow-2xs">
                <h3 className="mb-2 font-bold">Usual items</h3>
                {c.usual.length === 0 ? <p className="text-[12px] text-muted">No history yet.</p> : <ul className="space-y-1 text-[13px]">{c.usual.map((u: any) => <li key={u.sku} className="flex justify-between"><span>{u.name}</span><span className="font-semibold text-muted">{u.count}x</span></li>)}</ul>}
                <h3 className="mb-1.5 mt-4 font-bold">Learned from your corrections</h3>
                {c.learned.length === 0 ? <p className="text-[12px] text-muted">Correct an item on any order and it shows here.</p> : <ul className="space-y-1 text-[13px]">{c.learned.map((l: any, i: number) => <li key={i}>“{l.phrase}” → <span className="font-mono text-pen">{l.sku}</span> <span className="text-muted">(x{l.weight})</span></li>)}</ul>}
              </section>
              <section className="rounded-2xl border border-rule bg-sheet p-4 shadow-2xs">
                <h3 className="mb-2 font-bold">Orders</h3>
                {c.orders.length === 0 ? <p className="text-[12px] text-muted">No orders yet.</p> : (
                  <ul className="divide-y divide-rule-soft text-[13px]">{c.orders.map((o: any) => (
                    <li key={o.id}><button onClick={() => onOpen(o.id)} className="flex w-full items-center justify-between py-2 text-left hover:text-pen">
                      <span><b className="font-mono">#{o.id}</b> <StatusPill s={o.status} /></span><span className="font-bold text-pen">{rs(o.total)}</span></button></li>))}</ul>
                )}
              </section>
            </div>
            <section className="overflow-x-auto rounded-2xl border border-rule bg-sheet p-4 shadow-2xs">
              <h3 className="mb-2 font-bold">Khata entries</h3>
              <LedgerTable rows={c.ledger} />
            </section>
          </div>
        )}
      </div>

      {(showAdd || editing) && (
        <CustomerModal
          customer={editing}
          onClose={() => { setShowAdd(false); setEditing(null) }}
          onSaved={(msg, newId) => {
            setNotice(msg); setErr(null)
            if (newId) setSel(newId)
            setShowAdd(false); setEditing(null)
          }}
        />
      )}
    </Page>
  )
}

function CustomerModal({ customer, onClose, onSaved }: { customer: any | null; onClose: () => void; onSaved: (msg: string, id?: number) => void }) {
  const qc = useQueryClient()
  const isNew = !customer
  const [phone, setPhone] = useState(customer?.phone ?? '')
  const [name, setName] = useState(customer?.name ?? '')
  const [type, setType] = useState(customer?.type ?? 'household')
  const [limit, setLimit] = useState(customer ? String(customer.credit_limit) : '5000')
  const [balance, setBalance] = useState('0')
  const [err, setErr] = useState<string | null>(null)

  const mut = useMutation({
    mutationFn: async () => {
      if (isNew) {
        return api.createCustomer({
          phone: phone.trim(),
          name: name.trim() || null,
          type,
          credit_limit: Number(limit || 0),
          balance: Number(balance || 0),
        })
      }
      return api.patchCustomer(customer.id, {
        name: name.trim() || null,
        type,
        credit_limit: Number(limit || 0),
      })
    },
    onSuccess: (res) => {
      qc.invalidateQueries()
      onSaved(isNew ? `Customer "${res.name || res.phone}" added.` : `Updated "${res.name || res.phone}".`, res.id)
    },
    onError: (e: any) => setErr(e.message),
  })

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4 backdrop-blur-xs" onClick={onClose}>
      <div role="dialog" aria-label={isNew ? 'Add Customer' : 'Edit Customer'} onClick={e => e.stopPropagation()}
        className="w-full max-w-md rounded-2xl border border-rule bg-sheet p-5 shadow-2xl">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-bold">{isNew ? 'Add New Customer' : 'Edit Customer'}</h2>
          <button onClick={onClose} className="rounded-lg p-1.5 text-muted hover:bg-page"><X className="size-4" /></button>
        </div>
        <form onSubmit={e => { e.preventDefault(); mut.mutate() }} className="space-y-3">
          <div>
            <label className="mb-1 block text-[12px] font-semibold">WhatsApp / Phone Number *</label>
            <input value={phone} onChange={e => setPhone(e.target.value)} disabled={!isNew} placeholder="e.g. 0300 1234567" required
              className="w-full rounded-xl border border-rule bg-white px-3 py-2 text-[13px] outline-none focus:border-pen disabled:bg-page/60" />
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-[12px] font-semibold">Customer Name</label>
              <input value={name} onChange={e => setName(e.target.value)} placeholder="e.g. Tariq Mahmood"
                className="w-full rounded-xl border border-rule bg-white px-3 py-2 text-[13px] outline-none focus:border-pen" />
            </div>
            <div>
              <label className="mb-1 block text-[12px] font-semibold">Customer Type</label>
              <select value={type} onChange={e => setType(e.target.value)}
                className="w-full rounded-xl border border-rule bg-white px-3 py-2 text-[13px] outline-none focus:border-pen">
                <option value="household">Household</option>
                <option value="wholesale">Wholesale</option>
                <option value="new">New</option>
              </select>
            </div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-[12px] font-semibold">Credit Limit (Rs)</label>
              <input value={limit} onChange={e => setLimit(e.target.value)} inputMode="decimal"
                className="w-full rounded-xl border border-rule bg-white px-3 py-2 text-[13px] outline-none focus:border-pen" />
            </div>
            {isNew && (
              <div>
                <label className="mb-1 block text-[12px] font-semibold">Opening Balance (Rs)</label>
                <input value={balance} onChange={e => setBalance(e.target.value)} inputMode="decimal"
                  className="w-full rounded-xl border border-rule bg-white px-3 py-2 text-[13px] outline-none focus:border-pen" />
              </div>
            )}
          </div>
          {err && <p className="rounded-xl bg-rose-50 px-3 py-2 text-[12px] text-margin">{err}</p>}
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={onClose} className="rounded-xl border border-rule bg-white px-4 py-2 text-[13px] font-semibold hover:bg-page">Cancel</button>
            <button type="submit" disabled={mut.isPending} className="rounded-xl bg-spine px-4 py-2 text-[13px] font-semibold text-white hover:bg-spine-deep disabled:opacity-50">
              {mut.isPending ? 'Saving…' : isNew ? 'Add Customer' : 'Save Changes'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}

function LedgerTable({ rows, showCustomer }: { rows: any[]; showCustomer?: boolean }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[540px]">
        <thead><tr className="border-b border-rule">{showCustomer && <th className={th}>Customer</th>}<th className={th}>When</th><th className={th}>Entry</th><th className={th}>Note</th><th className={clsx(th, 'text-right')}>Amount</th><th className={clsx(th, 'text-right')}>Balance</th></tr></thead>
        <tbody className="divide-y divide-rule-soft">{rows.filter(r => r.kind !== 'cash_sale').map((r, i) => (
          <tr key={i}>{showCustomer && <td className={td}>{r.customer}</td>}
            <td className={clsx(td, 'text-muted whitespace-nowrap')}>{new Date(r.created_at).toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })}</td>
            <td className={td}>{r.kind.replace(/_/g, ' ')}</td><td className={clsx(td, 'text-muted')}>{r.note}</td>
            <td className={clsx(td, 'text-right font-semibold', r.amount < 0 ? 'text-leaf' : 'text-margin')}>{r.amount > 0 ? '+' : ''}{rs(r.amount)}</td>
            <td className={clsx(td, 'text-right')}>{rs(r.balance_after)}</td></tr>))}
          {rows.length === 0 && <tr><td colSpan={6} className={clsx(td, 'text-muted')}>No entries.</td></tr>}
        </tbody>
      </table>
    </div>
  )
}

export function KhataView() {
  const { data = [] } = useQuery({ queryKey: ['ledger'], queryFn: api.ledger, refetchInterval: 4000 })
  const { data: d } = useQuery({ queryKey: ['dashboard'], queryFn: api.dashboard, refetchInterval: 4000 })
  return (
    <Page title="Khata & Daily Sales" ur="کھاتہ" actions={<a href="/api/export/ledger.xlsx" className="inline-flex items-center gap-1.5 rounded-xl bg-spine px-3.5 py-2 text-[13px] font-semibold text-white hover:bg-spine-deep"><Download className="size-4" />Sales &amp; credit ledger (.xlsx)</a>}>
      {d && <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
        <section className="min-w-0 rounded-2xl border border-rule bg-sheet p-4 shadow-xs">
          <h3 className="mb-2 font-bold">Sales by hour, today</h3>
          <div className="h-48"><ResponsiveContainer><BarChart data={d.hourly}><XAxis dataKey="hour" fontSize={11} tickLine={false} axisLine={false} /><YAxis fontSize={11} tickLine={false} axisLine={false} width={50} />
            <Tooltip formatter={(v: any) => rs(Number(v))} cursor={{ fill: '#edf2ef' }} /><Bar dataKey="total" fill="#2563eb" radius={[6, 6, 0, 0]} /></BarChart></ResponsiveContainer></div>
        </section>
        <section className="min-w-0 rounded-2xl border border-rule bg-sheet p-4 shadow-xs">
          <h3 className="mb-2 font-bold">Top items today</h3>
          {d.top_items.length === 0 ? <p className="text-[12px] text-muted">No confirmed sales yet today.</p> :
            <ul className="space-y-1.5 text-[13px]">{d.top_items.map((t: any) => <li key={t.sku} className="flex justify-between"><span>{t.name}</span><b className="text-pen">{rs(t.total)}</b></li>)}</ul>}
          <div className="mt-3 border-t border-rule pt-2 text-[13px]">Revenue <b>{rs(d.revenue)}</b> · avg order <b>{rs(d.avg_order)}</b></div>
        </section>
      </div>}
      <section className="rounded-2xl border border-rule bg-sheet p-4 shadow-xs"><h3 className="mb-2 font-bold">Credit ledger</h3><LedgerTable rows={data} showCustomer /></section>
    </Page>
  )
}

export function DataView() {
  const qc = useQueryClient()
  const [log, setLog] = useState<string[]>([])
  const run = async (label: string, fn: () => Promise<any>) => {
    try { const r = await fn(); setLog(l => [`${label}: ${JSON.stringify(r).slice(0, 400)}`, ...l]); qc.invalidateQueries() }
    catch (e: any) { setLog(l => [`${label} failed: ${e.message}`, ...l]) }
  }
  const upload = (kind: string, label: string, accept: string, help: string) => (
    <label className="flex cursor-pointer flex-col gap-1.5 rounded-2xl border border-dashed border-rule bg-sheet p-4 shadow-2xs transition-colors hover:border-pen hover:bg-pen-soft/20">
      <span className="flex items-center gap-2 font-bold text-ink"><Upload className="size-4 text-pen" />{label}</span>
      <span className="text-[12px] text-muted">{help}</span>
      <input type="file" accept={accept} hidden onChange={e => { const f = e.target.files?.[0]; if (f) run(label, () => api.importFile(kind, f)); e.target.value = '' }} />
    </label>
  )
  return (
    <Page title="Data Import & Export" ur="ڈیٹا">
      <p className="text-[13px] text-muted">Upload catalog, stock &amp; rate sheets, customer records, or batch messages. All price and stock updates sync immediately with the AI and order board.</p>
      <div className="grid gap-3 md:grid-cols-2">
        {upload('catalog', 'Catalog CSV', '.csv', 'Columns: SKU, Item Name, Urdu Name, Aliases, Unit, Unit Price, Bulk Rule, Stock. Adds new items & updates existing prices/stock.')}
        {upload('stock', 'Stock & Rates CSV', '.csv', 'Columns: SKU (optional), Name, Unit, Price/Rate, Stock, Aliases. Adds new stocks if not present and updates existing names/rates/quantities.')}
        {upload('customers', 'Customer Records', '.json,.csv', 'JSON or CSV with phone, name, type (household/wholesale), credit_limit, balance.')}
        {upload('messages', 'Message Batch (JSONL)', '.jsonl,.txt', 'One {"from": "...", "text": "..."} per line, processed in order like live WhatsApp messages.')}
      </div>
      <div className="flex flex-wrap gap-2">
        <a href="/api/export/stock.xlsx" className="inline-flex items-center gap-1.5 rounded-xl bg-spine px-3.5 py-2 text-[13px] font-semibold text-white hover:bg-spine-deep"><Download className="size-4" />Stock sheet (.xlsx)</a>
        <a href="/api/export/ledger.xlsx" className="inline-flex items-center gap-1.5 rounded-xl bg-spine px-3.5 py-2 text-[13px] font-semibold text-white hover:bg-spine-deep"><Download className="size-4" />Sales &amp; credit ledger (.xlsx)</a>
        <button onClick={() => confirm('Reset everything and reload the files in data/? All orders, messages and traces are deleted.') && run('Reset', api.reset)}
          className="inline-flex items-center gap-1.5 rounded-xl border border-margin/40 bg-white px-3.5 py-2 text-[13px] font-semibold text-margin hover:bg-rose-50"><RotateCcw className="size-4" />Reset to data files</button>
      </div>
      {log.length > 0 && <pre className="max-h-64 overflow-auto rounded-2xl border border-rule bg-sheet p-3.5 font-mono text-[11.5px] scroll-thin">{log.join('\n')}</pre>}
    </Page>
  )
}
