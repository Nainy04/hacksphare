import clsx from 'clsx'
import { Activity } from 'lucide-react'
import type { Trace } from '../api'

const STAGES = [
  ['input', 'Input'], ['dedupe', 'Dedupe'], ['understand', 'Gemini'], ['normalize', 'Units'], ['memory', 'Memory'],
  ['match', 'Match'], ['stock', 'Stock'], ['price', 'Price'], ['risk', 'Risk'], ['decide', 'Decide'], ['reply', 'Reply'],
] as const

/** Live view of the last message's real pipeline run (from its trace). Nothing here is simulated. */
export function Pipeline({ trace, busy, onOpen }: { trace: Trace | null; busy: boolean; onOpen: (id: number) => void }) {
  const steps = trace?.steps ?? []
  const byStage = (s: string) => steps.filter(x => x.stage === s)
  return (
    <div className="min-w-0 rounded-2xl border border-rule bg-sheet px-4 py-3 shadow-xs">
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Activity className="size-4 text-leaf" />
          <h3 className="text-[13px] font-semibold">Live Agent Pipeline</h3>
        </div>
        {trace ? (
          <button onClick={() => onOpen(trace.id)} className="rounded-full bg-pen-soft px-2.5 py-0.5 text-[11px] font-semibold text-pen hover:bg-blue-100">
            {trace.ai_mode === 'gemini' ? `${trace.model} · ${trace.total_tokens ?? '?'} tok · ${trace.model_latency_ms} ms`
              : trace.ai_mode === 'fallback_rules' ? 'Rule fallback · no model call' : 'Resolved in code · 0 tokens'}
          </button>
        ) : <span className="text-[11.5px] text-muted">{busy ? 'Processing incoming message…' : 'Latest WhatsApp message steps appear here'}</span>}
      </div>
      <div className="overflow-x-auto pb-1 scroll-thin">
        <ol className={clsx('grid min-w-[540px] grid-cols-11 gap-1.5 rounded-lg', busy && 'scanning')} aria-label="Pipeline stages">
          {STAGES.map(([key, label], i) => {
            const s = byStage(key)
            const ran = s.length > 0
            const status = s.some(x => x.status === 'error') ? 'error' : s.some(x => x.status === 'warn') ? 'warn' : ran ? 'ok' : 'idle'
            const ms = s.reduce((a, x) => a + x.ms, 0)
            return (
              <li key={key} title={s.map(x => x.title).join('\n') || 'not needed for this message'}
                className={clsx('flex flex-col items-center gap-1', ran && 'stage-in')} style={{ animationDelay: `${i * 45}ms` }}>
                <span className={clsx('h-1.5 w-full rounded-full transition-colors', {
                  'bg-rule': status === 'idle', 'bg-leaf': status === 'ok', 'bg-amber-400': status === 'warn', 'bg-margin': status === 'error',
                })} />
                <span className={clsx('text-[10.5px] leading-none', ran ? 'font-semibold text-ink' : 'text-muted/70')}>{label}</span>
                <span className="h-3 font-mono text-[9px] leading-none text-muted">{ran ? `${ms}ms` : ''}</span>
              </li>
            )
          })}
        </ol>
      </div>
      {trace && (
        <p className="mt-1 truncate text-[12px] text-muted">
          <span className="font-semibold text-ink">{trace.outcome}</span>
          {trace.risk_flags.length > 0 && <span className="text-chili"> · flagged: {trace.risk_flags.map(f => f.code.replace(/_/g, ' ')).join(', ')}</span>}
        </p>
      )}
    </div>
  )
}
