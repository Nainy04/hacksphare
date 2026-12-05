import { useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { api, timeAgo } from '../api'
import { Page } from './Books'

export function TracesView({ selected, onSelect }: { selected: number | null; onSelect: (id: number) => void }) {
  const { data = [] } = useQuery({ queryKey: ['traces'], queryFn: api.traces, refetchInterval: 3000 })
  const id = selected ?? data[0]?.id
  const { data: t } = useQuery({ queryKey: ['trace', id], queryFn: () => api.trace(id!), enabled: !!id })
  return (
    <Page title="AI Trace" ur="کارروائی">
      <p className="text-[13px] text-muted">Every message, step by step: what Gemini extracted, how code normalised and priced it, which risk rules fired, and the real token counts reported by the API.</p>
      <div className="grid min-h-0 min-w-0 gap-4 lg:grid-cols-[300px_1fr]">
        <ul className="scroll-thin max-h-[70vh] min-w-0 space-y-1.5 overflow-y-auto pr-1">
          {data.length === 0 && <li className="text-[13px] text-muted">No messages processed yet.</li>}
          {data.map(x => (
            <li key={x.id}><button onClick={() => onSelect(x.id)} className={clsx('w-full rounded-xl border px-3 py-2.5 text-left transition-colors', x.id === id ? 'border-pen bg-pen-soft' : 'border-rule bg-sheet hover:bg-page/60')}>
              <div className="flex justify-between text-[11px] text-muted"><span>#{x.id} {x.input_kind} · {x.phone}</span><span>{timeAgo(x.created_at)}</span></div>
              <div className="truncate text-[13px] font-semibold">{x.outcome}</div>
              <div className="mt-0.5 flex flex-wrap gap-2 text-[11px]">
                <Mode m={x.ai_mode} />{x.total_tokens != null && <span className="text-muted">{x.total_tokens} tok</span>}
                <span className="text-muted">{x.total_latency_ms} ms</span>
                {x.risk_flags.length > 0 && <span className="font-medium text-margin">{x.risk_flags.length} flag{x.risk_flags.length > 1 ? 's' : ''}</span>}
              </div></button></li>))}
        </ul>
        {t && <div className="min-w-0 space-y-4">
          <section className="grid grid-cols-2 gap-3 rounded-2xl border border-rule bg-sheet p-4 text-[13px] shadow-2xs md:grid-cols-4">
            <Kv k="AI path" v={<Mode m={t.ai_mode} />} /><Kv k="Model" v={t.model ?? 'none'} />
            <Kv k="Tokens (in / out / thinking)" v={t.total_tokens != null ? `${t.prompt_tokens} / ${t.output_tokens} / ${t.thought_tokens ?? 0}` : 'no model call'} />
            <Kv k="Latency (model / total)" v={`${t.model_latency_ms ?? '—'} / ${t.total_latency_ms} ms`} />
          </section>
          {t.message && <section className="rounded-2xl border border-rule bg-sheet p-4 text-[13px] shadow-2xs">
            <h3 className="mb-1.5 font-bold">Input</h3>
            {t.message.media_url && t.message.kind === 'audio' && <audio controls src={t.message.media_url} className="mb-2 max-w-full" />}
            {t.message.media_url && t.message.kind === 'image' && <img src={t.message.media_url} className="mb-2 max-h-56 rounded-xl" alt="input" />}
            <p className="break-words">{t.message.text || <i className="text-muted">({t.message.kind})</i>}</p>
            {t.message.transcript && <p className="mt-1.5 text-muted">Transcript: “{t.message.transcript}”</p>}
          </section>}
          {t.risk_flags.length > 0 && <section className="rounded-2xl border border-margin/40 bg-chili-soft/60 p-4 text-[13px]">
            <h3 className="mb-1 font-bold text-chili">Risk flags</h3>
            <ul>{t.risk_flags.map((f, i) => <li key={i}><b>{f.code.replace(/_/g, ' ')}</b> ({f.severity}): {f.reason}</li>)}</ul></section>}
          <section className="rounded-2xl border border-rule bg-sheet p-4 shadow-2xs">
            <h3 className="mb-3 font-bold">Pipeline steps</h3>
            <ol className="relative space-y-2.5 border-l-2 border-rule pl-4">
              {t.steps?.map((s, i) => (
                <li key={i} className="relative min-w-0">
                  <span className={clsx('absolute -left-[23px] top-1 size-3 rounded-full border-2 border-sheet', { ok: 'bg-leaf', warn: 'bg-amber-400', error: 'bg-margin' }[s.status] ?? 'bg-rule')} />
                  <div className="flex flex-wrap items-baseline gap-2 text-[13px]"><span className="w-20 shrink-0 text-[11px] font-semibold uppercase text-muted">{s.stage}</span><span className="min-w-0 flex-1 font-medium break-words">{s.title}</span><span className="font-mono text-[11px] text-muted">{s.ms} ms</span></div>
                  {s.detail && <details className="mt-1 sm:ml-22"><summary className="cursor-pointer text-[11.5px] font-medium text-pen">details</summary>
                    <pre className="mt-1 max-h-60 overflow-auto rounded-xl bg-page p-2.5 font-mono text-[11px] scroll-thin">{JSON.stringify(s.detail, null, 2)}</pre></details>}
                </li>))}
            </ol>
          </section>
          {t.extraction && <section className="rounded-2xl border border-rule bg-sheet p-4 shadow-2xs">
            <h3 className="mb-2 font-bold">Extracted JSON (validated against Pydantic schema)</h3>
            <pre className="max-h-96 overflow-auto rounded-xl bg-ink p-3.5 font-mono text-[11.5px] text-[#d9e4f5] scroll-thin">{JSON.stringify(t.extraction, null, 2)}</pre>
          </section>}
        </div>}
      </div>
    </Page>
  )
}

function Kv({ k, v }: { k: string; v: React.ReactNode }) {
  return <div className="min-w-0"><div className="text-[11px] text-muted">{k}</div><div className="truncate font-bold">{v}</div></div>
}

function Mode({ m }: { m: string }) {
  const map: Record<string, [string, string]> = {
    gemini: ['Gemini', 'bg-pen-soft text-pen'], fallback_rules: ['Rule fallback', 'bg-chili-soft text-chili'], none: ['Code only', 'bg-leaf-soft text-leaf'],
  }
  const [label, cls] = map[m] ?? [m, 'bg-page']
  return <span className={clsx('inline-block rounded-md px-2 py-0.5 text-[11px] font-semibold', cls)}>{label}</span>
}
