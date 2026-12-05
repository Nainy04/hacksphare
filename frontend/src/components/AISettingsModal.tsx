import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, KeyRound, Sparkles, X } from 'lucide-react'
import { api } from '../api'

export function AISettingsModal({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const { data } = useQuery({ queryKey: ['ai-settings'], queryFn: api.aiSettings })
  const [apiKey, setApiKey] = useState('')
  const [modelInput, setModelInput] = useState<string | null>(null)
  const [fallbackInput, setFallbackInput] = useState<string | null>(null)
  const [saved, setSaved] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)

  const model = modelInput ?? data?.model ?? 'gemini-4-hydrogen'
  const fallback = fallbackInput ?? data?.fallback_model ?? 'gemini-2.5-flash'

  const save = useMutation({
    mutationFn: () => api.saveAiSettings({
      ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
      model,
      fallback_model: fallback,
    }),
    onSuccess: (res) => {
      qc.invalidateQueries()
      setApiKey('')
      setErr(null)
      setSaved(`Saved! AI is ${res.configured ? `active with ${res.model}` : 'not configured'}.`)
    },
    onError: (e: any) => { setErr(e.message); setSaved(null) },
  })

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4 backdrop-blur-xs" onClick={onClose}>
      <div role="dialog" aria-label="AI Engine Settings" onClick={e => e.stopPropagation()}
        className="w-full max-w-md rounded-2xl border border-rule bg-sheet p-5 shadow-2xl">
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <span className="grid size-9 place-items-center rounded-xl bg-pen-soft text-pen"><Sparkles className="size-5" /></span>
            <div>
              <h2 className="text-base font-bold leading-tight">Gemini AI Engine</h2>
              <p className="text-[12px] text-muted">Voice note transcription, list OCR &amp; Urdu extraction</p>
            </div>
          </div>
          <button onClick={onClose} aria-label="Close" className="rounded-lg p-1.5 text-muted hover:bg-page hover:text-ink"><X className="size-4" /></button>
        </div>

        <div className="mb-4 flex items-center justify-between rounded-xl border border-rule bg-page/60 px-3 py-2 text-[12.5px]">
          <span className="text-muted">Status</span>
          {data?.configured ? (
            <span className="inline-flex items-center gap-1.5 font-semibold text-leaf">
              <CheckCircle2 className="size-4" /> Connected ({data.key_preview})
            </span>
          ) : (
            <span className="font-semibold text-margin">API Key Required</span>
          )}
        </div>

        <form onSubmit={e => { e.preventDefault(); save.mutate() }} className="space-y-3">
          <div>
            <label className="mb-1 block text-[12px] font-semibold text-ink">Gemini API Key</label>
            <div className="flex items-center gap-2 rounded-xl border border-rule bg-white px-3 py-2 focus-within:border-pen">
              <KeyRound className="size-4 text-muted" />
              <input value={apiKey} onChange={e => setApiKey(e.target.value)} type="password"
                placeholder={data?.configured ? 'Leave blank to keep existing key' : 'Paste GEMINI_API_KEY…'}
                className="min-w-0 flex-1 bg-transparent text-[13px] outline-none" />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-[12px] font-semibold text-ink">Primary Model</label>
              <input value={model} onChange={e => setModelInput(e.target.value)}
                className="w-full rounded-xl border border-rule bg-white px-3 py-2 text-[13px] outline-none focus:border-pen" />
            </div>
            <div>
              <label className="mb-1 block text-[12px] font-semibold text-ink">Fallback Model</label>
              <input value={fallback} onChange={e => setFallbackInput(e.target.value)}
                className="w-full rounded-xl border border-rule bg-white px-3 py-2 text-[13px] outline-none focus:border-pen" />
            </div>
          </div>

          {err && <p className="rounded-xl bg-rose-50 px-3 py-2 text-[12px] text-margin">{err}</p>}
          {saved && <p className="rounded-xl bg-leaf-soft px-3 py-2 text-[12px] font-medium text-leaf">{saved}</p>}

          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={onClose} className="rounded-xl border border-rule bg-white px-4 py-2 text-[13px] font-semibold text-ink hover:bg-page">Close</button>
            <button type="submit" disabled={save.isPending} className="rounded-xl bg-spine px-4 py-2 text-[13px] font-semibold text-white hover:bg-spine-deep disabled:opacity-50">
              {save.isPending ? 'Saving…' : 'Save & Apply'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
