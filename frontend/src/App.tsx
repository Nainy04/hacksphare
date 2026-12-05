import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { BookOpen, Boxes, ClipboardList, Database, LayoutGrid, MessageCircle, Sparkles, Users, Waypoints } from 'lucide-react'
import clsx from 'clsx'
import { api } from './api'
import { AISettingsModal } from './components/AISettingsModal'
import { OrderDrawer } from './components/OrderDrawer'
import { Pipeline } from './components/Pipeline'
import type { Trace } from './api'
import { Board, DecisionQueue, TodayPanel } from './views/Counter'
import { CustomersView, DataView, KhataView, OrdersView, StockView } from './views/Books'
import { TracesView } from './views/Traces'
import { WhatsAppView } from './views/WhatsApp'

const SECTIONS = [
  { title: 'Shop', items: [
    { key: 'counter', label: 'Today', icon: LayoutGrid },
    { key: 'whatsapp', label: 'Messages', icon: MessageCircle },
    { key: 'orders', label: 'Orders', icon: ClipboardList },
    { key: 'stock', label: 'Stock & Rates', icon: Boxes },
    { key: 'customers', label: 'Customers', icon: Users },
    { key: 'khata', label: 'Khata', icon: BookOpen },
  ] },
  { title: 'Tools', items: [
    { key: 'trace', label: 'AI Activity', icon: Waypoints },
    { key: 'data', label: 'Import Data', icon: Database },
  ] },
] as const

export default function App() {
  const [view, setView] = useState<string>('counter')
  const [order, setOrder] = useState<number | null>(null)
  const [trace, setTrace] = useState<number | null>(null)
  const [showAiModal, setShowAiModal] = useState(false)
  const [run, setRun] = useState<{ t: Trace | null; busy: boolean }>({ t: null, busy: false })
  const { data: health } = useQuery({ queryKey: ['health'], queryFn: api.health, refetchInterval: 30000 })
  const { data: decisions = [] } = useQuery({ queryKey: ['decisions'], queryFn: () => api.decisions(), refetchInterval: 5000 })
  const { data: products = [] } = useQuery({ queryKey: ['products'], queryFn: api.products, refetchInterval: 15000 })
  const lowCount = products.filter(p => p.low).length
  const openTrace = (id: number) => { setTrace(id); setView('trace') }
  const badge: Record<string, number> = { counter: decisions.length, stock: lowCount }

  return (
    <div className="flex h-screen w-full min-w-0 overflow-hidden bg-page">
      <nav aria-label="Main" className="glass flex w-[64px] shrink-0 flex-col border-r border-rule px-2 py-4 lg:w-[232px] lg:px-3">
        <div className="mb-6 flex items-center gap-2.5 px-1.5">
          <div className="grid size-8 shrink-0 place-items-center rounded-[9px] bg-gradient-to-b from-[#3b93ff] to-[#0062d6] text-[15px] font-semibold text-white shadow-[inset_0_1px_0_rgba(255,255,255,.35),0_1px_2px_rgba(0,0,0,.15)]">S</div>
          <div className="hidden min-w-0 lg:block">
            <div className="text-[15px] font-semibold leading-tight">Sauda</div>
            <div className="truncate text-[12px] leading-tight text-muted">{health?.shop ?? 'Kiryana & Wholesale'}</div>
          </div>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto">
          {SECTIONS.map(sec => (
            <div key={sec.title}>
              <div className="mb-1 hidden px-2.5 text-[11px] font-semibold text-muted/80 lg:block">{sec.title}</div>
              <div className="space-y-0.5">
                {sec.items.map(n => {
                  const Icon = n.icon
                  const active = view === n.key
                  const count = badge[n.key] ?? 0
                  return (
                    <button key={n.key} onClick={() => setView(n.key)} aria-current={active ? 'page' : undefined} title={n.label}
                      className={clsx('relative flex h-9 w-full items-center justify-center gap-2.5 rounded-lg px-2.5 text-[13.5px] transition-colors lg:h-8 lg:justify-start',
                        active ? 'bg-black/[0.07] font-semibold text-ink' : 'font-medium text-ink/85 hover:bg-black/[0.04]')}>
                      <Icon className="size-[17px] shrink-0 text-pen" strokeWidth={2} />
                      <span className="hidden truncate lg:inline">{n.label}</span>
                      {count > 0 && (
                        <span className={clsx('absolute right-1 top-1 grid min-w-[18px] place-items-center rounded-full px-1.5 text-[11px] font-semibold leading-[18px] lg:static lg:ml-auto',
                          n.key === 'counter' ? 'bg-[#ff3b30] text-white' : 'bg-black/[0.08] text-muted')}>{count}</span>
                      )}
                    </button>
                  )
                })}
              </div>
            </div>
          ))}
        </div>

        <div className="mt-4 space-y-0.5 border-t border-rule pt-3">
          <StatusRow label="WhatsApp" value={health?.whatsapp_configured ? health.shop_phone : 'Not connected'} ok={!!health?.whatsapp_configured}
            icon={<MessageCircle className="size-[15px]" />} onClick={() => setView('whatsapp')} />
          <StatusRow label="AI" value={health?.ai_configured ? health.model : 'Add API key'} ok={!!health?.ai_configured}
            warn={!!health?.ai?.cooldown_s} icon={<Sparkles className="size-[15px]" />} onClick={() => setShowAiModal(true)} />
        </div>
      </nav>

      <main className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
        {view === 'counter' && (
          <div className="scroll-thin flex h-full min-h-0 min-w-0 flex-col overflow-y-auto xl:overflow-hidden">
            <header className="flex flex-wrap items-end justify-between gap-3 px-6 pb-4 pt-6">
              <div>
                <h1 className="text-[28px] font-semibold leading-tight">Today</h1>
                <p className="text-[13px] text-muted">{new Date().toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long' })}</p>
              </div>
            </header>
            <div className="flex min-h-0 min-w-0 flex-1 flex-col gap-4 px-6 pb-6">
              <Pipeline trace={run.t} busy={run.busy} onOpen={openTrace} />
              <div className="grid min-h-0 min-w-0 flex-1 grid-cols-1 gap-5 xl:grid-cols-[1fr_320px]">
                <div className="flex min-h-[420px] min-w-0 flex-col xl:min-h-0"><Board onOpen={setOrder} /></div>
                <aside className="scroll-thin min-h-0 min-w-0 space-y-5 xl:overflow-y-auto">
                  <section>
                    <h2 className="mb-2 text-[15px] font-semibold">Needs your decision</h2>
                    <DecisionQueue onOpen={setOrder} compact />
                  </section>
                  <TodayPanel />
                </aside>
              </div>
            </div>
          </div>
        )}
        {view === 'whatsapp' && <WhatsAppView onOpenTrace={openTrace} onRun={(t, busy) => setRun({ t, busy })} />}
        {view === 'orders' && <OrdersView onOpen={setOrder} />}
        {view === 'stock' && <StockView />}
        {view === 'customers' && <CustomersView onOpen={setOrder} />}
        {view === 'khata' && <KhataView />}
        {view === 'trace' && <TracesView selected={trace} onSelect={setTrace} />}
        {view === 'data' && <DataView />}
      </main>

      {order !== null && <OrderDrawer id={order} onClose={() => setOrder(null)} />}
      {showAiModal && <AISettingsModal onClose={() => setShowAiModal(false)} />}
    </div>
  )
}

function StatusRow({ label, value, ok, warn, icon, onClick }: { label: string; value: string; ok: boolean; warn?: boolean; icon: React.ReactNode; onClick: () => void }) {
  return (
    <button onClick={onClick} title={`${label}: ${value}`}
      className="flex h-9 w-full items-center justify-center gap-2.5 rounded-lg px-2.5 text-left hover:bg-black/[0.04] lg:h-auto lg:justify-start lg:py-1.5">
      <span className="relative text-muted">{icon}
        <span className={clsx('absolute -bottom-0.5 -right-0.5 size-2 rounded-full ring-2 ring-[#f6f6f8]', warn ? 'bg-[#ff9f0a]' : ok ? 'bg-[#34c759]' : 'bg-[#c7c7cc]')} />
      </span>
      <span className="hidden min-w-0 lg:block">
        <span className="block text-[12px] font-medium leading-tight">{label}</span>
        <span className="block truncate text-[11.5px] leading-tight text-muted">{value}</span>
      </span>
    </button>
  )
}
