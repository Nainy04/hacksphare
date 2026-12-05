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

const NAV = [
  { key: 'counter', label: 'Store Board', ur: 'کاؤنٹر', icon: LayoutGrid },
  { key: 'whatsapp', label: 'WhatsApp', ur: 'واٹس ایپ', icon: MessageCircle },
  { key: 'orders', label: 'Orders', ur: 'آرڈرز', icon: ClipboardList },
  { key: 'stock', label: 'Stock & Rates', ur: 'اسٹاک', icon: Boxes },
  { key: 'customers', label: 'Customers', ur: 'گاہک', icon: Users },
  { key: 'khata', label: 'Khata', ur: 'کھاتہ', icon: BookOpen },
  { key: 'trace', label: 'AI Trace', ur: 'کارروائی', icon: Waypoints },
  { key: 'data', label: 'Data Import', ur: 'ڈیٹا', icon: Database },
] as const

export default function App() {
  const [view, setView] = useState<string>('counter')
  const [order, setOrder] = useState<number | null>(null)
  const [trace, setTrace] = useState<number | null>(null)
  const [showAiModal, setShowAiModal] = useState(false)
  const [run, setRun] = useState<{ t: Trace | null; busy: boolean }>({ t: null, busy: false })
  const { data: health } = useQuery({ queryKey: ['health'], queryFn: api.health, refetchInterval: 15000 })
  const { data: decisions = [] } = useQuery({ queryKey: ['decisions'], queryFn: () => api.decisions(), refetchInterval: 2500 })
  const { data: products = [] } = useQuery({ queryKey: ['products'], queryFn: api.products, refetchInterval: 6000 })
  const lowCount = products.filter(p => p.low).length
  const openTrace = (id: number) => { setTrace(id); setView('trace') }

  return (
    <div className="flex h-screen w-full min-w-0 overflow-hidden bg-page">
      {/* Modern emerald store navigation rail */}
      <nav aria-label="Main" className="flex w-[68px] shrink-0 flex-col bg-spine px-2 py-4 text-spine-ink lg:w-[204px] lg:px-3">
        <div className="mb-5 flex items-center gap-2.5 px-1 lg:px-2">
          <div className="grid size-9 shrink-0 place-items-center rounded-xl bg-white/15 text-lg font-extrabold tracking-tight text-white">S</div>
          <div className="hidden min-w-0 lg:block">
            <div className="text-[18px] font-extrabold leading-none tracking-tight text-white">sauda</div>
            <div className="urdu text-[13px] leading-tight text-emerald-200/80">سودا کریانہ</div>
          </div>
        </div>

        <div className="flex-1 space-y-1">
          {NAV.map(n => {
            const Icon = n.icon
            const active = view === n.key
            return (
              <button key={n.key} onClick={() => setView(n.key)} aria-current={active ? 'page' : undefined} title={n.label}
                className={clsx('relative flex w-full items-center justify-center gap-2.5 rounded-xl px-2 py-2.5 text-[13px] font-semibold transition-colors lg:justify-start lg:px-3',
                  active ? 'bg-white text-spine shadow-sm' : 'text-emerald-100/80 hover:bg-white/10 hover:text-white')}>
                <Icon className="size-[18px] shrink-0" />
                <span className="hidden truncate lg:inline">{n.label}</span>
                {n.key === 'counter' && decisions.length > 0 && (
                  <span className={clsx('ml-auto grid min-w-5 place-items-center rounded-full px-1.5 text-[10.5px] font-bold',
                    active ? 'bg-amber-300 text-ink' : 'bg-marker text-ink', 'absolute right-1 top-1 lg:static')}>
                    {decisions.length}
                  </span>
                )}
                {n.key === 'stock' && lowCount > 0 && (
                  <span className={clsx('ml-auto hidden min-w-5 place-items-center rounded-full px-1.5 text-[10.5px] font-bold lg:grid',
                    active ? 'bg-rose-100 text-margin' : 'bg-rose-500/30 text-rose-100')}>
                    {lowCount}
                  </span>
                )}
              </button>
            )
          })}
        </div>

        <div className="mt-4 space-y-2 border-t border-white/10 pt-3">
          <button onClick={() => setView('whatsapp')}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-white/10 px-2.5 py-2 text-left text-[11.5px] text-emerald-50 hover:bg-white/15 lg:justify-start">
            <span className={clsx('size-2 shrink-0 rounded-full', health?.whatsapp_configured ? 'bg-emerald-400' : 'bg-amber-400')} />
            <span className="hidden min-w-0 truncate lg:block">
              {health?.whatsapp_configured ? health.shop_phone : 'Connect WhatsApp'}
            </span>
          </button>

          <button onClick={() => setShowAiModal(true)}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-white/10 px-2.5 py-2 text-left text-[11.5px] text-emerald-50 hover:bg-white/15 lg:justify-start">
            <span className={clsx('size-2 shrink-0 rounded-full', health?.ai_configured ? 'bg-emerald-400' : 'bg-rose-400')} />
            <span className="hidden min-w-0 truncate lg:block">
              {health ? (health.ai_configured ? health.model : 'Set Gemini API Key') : '…'}
            </span>
          </button>
        </div>
      </nav>

      {/* Main Content Area — strictly bounded with min-w-0 & overflow-hidden */}
      <main className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
        {view === 'counter' && (
          <div className="flex h-full min-h-0 min-w-0 flex-col">
            <header className="flex flex-wrap items-center justify-between gap-3 border-b border-rule bg-sheet px-5 py-3">
              <div className="flex min-w-0 items-baseline gap-3">
                <h1 className="truncate text-[19px] font-extrabold tracking-tight">{health?.shop ?? 'Sauda'}</h1>
                <span className="urdu hidden text-[15px] text-muted sm:inline">{health?.shop_ur}</span>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button onClick={() => setShowAiModal(true)}
                  className={clsx('inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[12px] font-semibold',
                    health?.ai_configured ? 'border-leaf/30 bg-leaf-soft text-leaf' : 'border-margin/30 bg-rose-50 text-margin')}>
                  <Sparkles className="size-3.5" />
                  {health?.ai_configured ? `${health.model} active` : 'Configure AI Key'}
                </button>
                <button onClick={() => setView('whatsapp')}
                  className={clsx('inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[12px] font-semibold',
                    health?.whatsapp_configured ? 'border-leaf/30 bg-leaf-soft text-leaf' : 'border-chili/30 bg-chili-soft text-chili')}>
                  <MessageCircle className="size-3.5" />
                  {health?.whatsapp_configured ? `WhatsApp: ${health.shop_phone}` : 'Setup WhatsApp Number'}
                </button>
                <button onClick={() => setView('whatsapp')}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-spine px-3.5 py-1.5 text-[12.5px] font-semibold text-white hover:bg-spine-deep">
                  <MessageCircle className="size-3.5" /> WhatsApp &amp; Test Order
                </button>
              </div>
            </header>

            <div className="flex min-h-0 min-w-0 flex-1 flex-col gap-3 overflow-y-auto p-4 xl:overflow-hidden">
              <Pipeline trace={run.t} busy={run.busy} onOpen={openTrace} />
              <div className="grid min-h-0 min-w-0 flex-1 grid-cols-1 gap-4 xl:grid-cols-[1fr_320px]">
                <div className="flex min-h-[420px] min-w-0 flex-col xl:min-h-0">
                  <Board onOpen={setOrder} />
                </div>
                <aside className="scroll-thin min-h-0 min-w-0 space-y-4 xl:overflow-y-auto xl:pr-0.5">
                  <section>
                    <h2 className="mb-2 flex items-baseline justify-between text-[14px] font-bold">
                      Needs your decision <span className="urdu text-[13px] font-normal text-muted">آپ کا فیصلہ</span>
                    </h2>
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
