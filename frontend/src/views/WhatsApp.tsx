import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, Copy, ExternalLink, MessageCircle, RefreshCw, Settings2, ShieldAlert, Smartphone } from 'lucide-react'
import clsx from 'clsx'
import { api, rs, type Trace } from '../api'
import { Phone } from '../components/Phone'
import { Page } from './Books'

export function WhatsAppView({
  onOpenTrace,
  onRun,
}: {
  onOpenTrace: (id: number) => void
  onRun: (t: Trace | null, busy: boolean) => void
}) {
  const qc = useQueryClient()
  const { data: status } = useQuery({ queryKey: ['wa-status'], queryFn: api.whatsappStatus })
  const { data: convs = [] } = useQuery({ queryKey: ['conversations'], queryFn: api.conversations, refetchInterval: 4000 })

  const [shopPhoneInput, setShopPhoneInput] = useState<string | null>(null)
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [pnIdInput, setPnIdInput] = useState<string | null>(null)
  const [token, setToken] = useState('')
  const [verifyTokInput, setVerifyTokInput] = useState<string | null>(null)
  const [checkResult, setCheckResult] = useState<any>(null)
  const [err, setErr] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)
  const [activePhone, setActivePhone] = useState('+92-300-5550192')

  const shopPhone = shopPhoneInput ?? (status?.shop_phone && status.shop_phone !== '+92-51-0000000' ? status.shop_phone : '')
  const pnId = pnIdInput ?? status?.wa_phone_number_id ?? ''
  const verifyTok = verifyTokInput ?? status?.wa_verify_token ?? 'sauda-verify'

  const saveCfg = useMutation({
    mutationFn: () => api.whatsappConfig({
      shop_phone: shopPhone,
      ...(showAdvanced ? { wa_phone_number_id: pnId, wa_access_token: token, wa_verify_token: verifyTok } : {}),
    }),
    onSuccess: (res) => {
      setCheckResult(res)
      setErr(null)
      qc.invalidateQueries()
    },
    onError: (e: any) => setErr(e.message),
  })

  const runCheck = useMutation({
    mutationFn: api.whatsappCheck,
    onSuccess: (res) => { setCheckResult(res); setErr(null); qc.invalidateQueries() },
    onError: (e: any) => setErr(e.message),
  })

  const activeData = checkResult ?? status
  const webhookUrl = `${window.location.origin}/api/whatsapp/webhook`

  return (
    <Page title="WhatsApp & Ordering Line" ur="واٹس ایپ" actions={
      <div className="flex flex-wrap items-center gap-2">
        {activeData?.configured && (
          <button type="button" onClick={() => setActivePhone(activeData.shop_phone)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-leaf/30 bg-leaf-soft px-3 py-1.5 text-[12.5px] font-semibold text-leaf hover:bg-emerald-100">
            <Smartphone className="size-4" /> Test order with my number ({activeData.shop_phone})
          </button>
        )}
        <button type="button" onClick={() => runCheck.mutate()} disabled={runCheck.isPending}
          className="inline-flex items-center gap-1.5 rounded-xl border border-rule bg-white px-3 py-1.5 text-[12.5px] font-semibold hover:bg-page">
          <RefreshCw className={clsx('size-3.5', runCheck.isPending && 'animate-spin')} /> Run WhatsApp Check
        </button>
      </div>
    }>
      {/* Store WhatsApp Setup & Live Check Card */}
      <section className="rounded-2xl border border-rule bg-sheet p-4 shadow-xs">
        <div className="grid gap-4 lg:grid-cols-[1.15fr_1fr]">
          <div>
            <div className="mb-1 flex items-center gap-2">
              <span className={clsx('grid size-8 place-items-center rounded-xl', activeData?.configured ? 'bg-leaf-soft text-leaf' : 'bg-chili-soft text-chili')}>
                <MessageCircle className="size-4" />
              </span>
              <div>
                <h2 className="text-[15px] font-bold leading-tight">Store WhatsApp Number &amp; Integration</h2>
                <p className="text-[12px] text-muted">Enter your store WhatsApp number to connect ordering links, webhook &amp; live check</p>
              </div>
            </div>

            <form onSubmit={e => { e.preventDefault(); saveCfg.mutate() }} className="mt-3 space-y-2.5">
              <div className="flex flex-wrap gap-2">
                <input value={shopPhone} onChange={e => setShopPhoneInput(e.target.value)}
                  placeholder="Enter your store WhatsApp (e.g. 0300 1234567)"
                  className="min-w-[220px] flex-1 rounded-xl border border-rule bg-page/40 px-3 py-2 text-[13px] outline-none focus:border-pen focus:bg-white" />
                <button type="submit" disabled={saveCfg.isPending || !shopPhone.trim()}
                  className="rounded-xl bg-spine px-4 py-2 text-[13px] font-semibold text-white hover:bg-spine-deep disabled:opacity-50">
                  {saveCfg.isPending ? 'Checking…' : 'Connect & Check'}
                </button>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
                <button type="button" onClick={() => setShowAdvanced(s => !s)} className="inline-flex items-center gap-1 font-medium text-pen hover:underline">
                  <Settings2 className="size-3.5" /> {showAdvanced ? 'Hide Meta Cloud API webhook settings' : 'Connect Meta WhatsApp Cloud API (optional)'}
                </button>
                {activeData?.configured && (
                  <div className="flex items-center gap-2">
                    <a href={activeData.wa_me_link} target="_blank" rel="noreferrer"
                      className="inline-flex items-center gap-1 rounded-lg bg-leaf-soft px-2.5 py-1 font-semibold text-leaf hover:bg-emerald-100">
                      <ExternalLink className="size-3.5" /> Open wa.me link
                    </a>
                    <button type="button" onClick={() => { navigator.clipboard.writeText(activeData.wa_me_link); setCopied(true); setTimeout(() => setCopied(false), 1800) }}
                      className="inline-flex items-center gap-1 rounded-lg border border-rule bg-white px-2.5 py-1 font-medium text-ink hover:bg-page">
                      <Copy className="size-3.5" /> {copied ? 'Copied!' : 'Copy link'}
                    </button>
                  </div>
                )}
              </div>

              {showAdvanced && (
                <div className="space-y-2 rounded-xl border border-rule bg-page/50 p-3 text-[12px]">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-ink">Webhook URL: <code className="rounded bg-white px-1.5 py-0.5 font-mono text-[11px]">{webhookUrl}</code></span>
                    <button type="button" onClick={() => navigator.clipboard.writeText(webhookUrl)} className="text-pen underline">Copy URL</button>
                  </div>
                  <div className="grid gap-2 sm:grid-cols-3">
                    <input value={pnId} onChange={e => setPnIdInput(e.target.value)} placeholder="Phone Number ID"
                      className="rounded-lg border border-rule bg-white px-2.5 py-1.5 outline-none focus:border-pen" />
                    <input value={token} onChange={e => setToken(e.target.value)} type="password" placeholder="Access Token (keep blank if saved)"
                      className="rounded-lg border border-rule bg-white px-2.5 py-1.5 outline-none focus:border-pen" />
                    <input value={verifyTok} onChange={e => setVerifyTokInput(e.target.value)} placeholder="Verify Token"
                      className="rounded-lg border border-rule bg-white px-2.5 py-1.5 outline-none focus:border-pen" />
                  </div>
                </div>
              )}

              {err && <p className="rounded-xl bg-rose-50 px-3 py-1.5 text-[12px] text-margin">{err}</p>}
            </form>
          </div>

          {/* Live Check Results */}
          <div className="rounded-xl border border-rule bg-page/40 p-3">
            <div className="mb-2 flex items-center justify-between">
              <span className="text-[12px] font-bold uppercase tracking-wide text-muted">WhatsApp Readiness Check</span>
              {activeData?.last_check && <span className="text-[11px] text-muted">Checked {new Date(activeData.last_check).toLocaleTimeString()}</span>}
            </div>
            {checkResult?.checks ? (
              <ul className="space-y-1.5 text-[12.5px]">
                {checkResult.checks.map((c: any, i: number) => (
                  <li key={i} className="flex items-start gap-2 rounded-lg bg-white px-2.5 py-1.5 border border-rule-soft">
                    {c.ok ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-leaf" /> : <ShieldAlert className="mt-0.5 size-4 shrink-0 text-chili" />}
                    <div className="min-w-0">
                      <div className="font-semibold leading-tight text-ink">{c.name}</div>
                      <div className="text-[11.5px] text-muted">{c.detail}</div>
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="space-y-2 text-[12.5px]">
                <div className="flex items-center gap-2 rounded-lg border border-rule-soft bg-white px-2.5 py-2">
                  {activeData?.configured ? <CheckCircle2 className="size-4 text-leaf" /> : <ShieldAlert className="size-4 text-chili" />}
                  <span>{activeData?.configured ? `Store line: ${activeData.shop_phone}` : 'Enter your WhatsApp number on the left and click Connect & Check'}</span>
                </div>
                <div className="flex items-center gap-2 rounded-lg border border-rule-soft bg-white px-2.5 py-2">
                  {activeData?.ai_configured ? <CheckCircle2 className="size-4 text-leaf" /> : <ShieldAlert className="size-4 text-chili" />}
                  <span>AI Engine: {activeData?.ai_configured ? `Ready (${activeData.ai_model})` : 'API key missing'}</span>
                </div>
              </div>
            )}
          </div>
        </div>
      </section>

      {/* Customer Conversations + Simulator */}
      <div className="grid min-h-[540px] flex-1 grid-cols-1 gap-4 lg:grid-cols-[260px_1fr]">
        <aside className="flex min-h-0 flex-col rounded-2xl border border-rule bg-sheet p-3 shadow-xs">
          <div className="mb-2 flex items-center justify-between">
            <h3 className="text-[13px] font-bold">Customer Chats</h3>
            <span className="rounded-full bg-page px-2 py-0.5 text-[11px] font-semibold text-muted">{convs.length}</span>
          </div>
          <ul className="scroll-thin flex-1 space-y-1.5 overflow-y-auto pr-0.5">
            {convs.map((c: any) => (
              <li key={c.phone}>
                <button onClick={() => setActivePhone(c.phone)}
                  className={clsx('w-full rounded-xl border px-3 py-2 text-left transition-colors',
                    c.phone === activePhone ? 'border-pen bg-pen-soft' : 'border-rule-soft bg-white hover:bg-page/60')}>
                  <div className="truncate text-[13px] font-semibold">{c.name ?? c.phone}</div>
                  <div className="truncate text-[11.5px] text-muted">{c.phone} · {c.type}</div>
                  {c.balance > 0 && <div className="mt-0.5 text-[11px] font-medium text-chili">Khata: {rs(c.balance)}</div>}
                </button>
              </li>
            ))}
          </ul>
        </aside>

        <div className="min-h-[540px] min-w-0">
          <Phone phone={activePhone} onPhoneChange={setActivePhone} onOpenTrace={onOpenTrace} onRun={onRun} />
        </div>
      </div>
    </Page>
  )
}
