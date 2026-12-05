export type Option = { label: string; value: string }
export type Msg = {
  id: number; direction: 'in' | 'out'; kind: string; text: string; transcript?: string | null
  media_url?: string | null; options: Option[]; attachment?: { type: string; url: string; label: string; order_id: number; version: number } | null
  trace_id?: number | null; order_id?: number | null; created_at: string
  sender?: 'customer' | 'ai' | 'shop'; delivery?: { status: string; error: string | null }
}
export type Line = {
  id: number; sku: string | null; name: string; name_ur?: string | null; raw_text: string; item_phrase: string; qty: number; unit: string
  unit_price: number; line_total: number; bulk_applied: boolean; confidence: number; match_reason: string
  substituted_from?: string | null; pending: string[]; active: boolean
}
export type Revision = { version: number; snapshot: any; diff: any; reason: string; created_at: string }
export type Order = {
  id: number; status: string; version: number; customer: { id: number; name: string | null; phone: string; type: string }
  payment_mode: string; delivery_date: string | null; subtotal: number; discount: number; total: number
  risk_flags: any[]; created_at: string; updated_at: string | null; items: { name: string; qty: number; unit: string; pending: boolean }[]
  pending_decision: number; lines?: Line[]; revisions?: Revision[]; whatsapp?: { text: string; link: string }; meta?: any
}
export type Product = {
  sku: string; name: string; name_ur?: string | null; aliases: string[]; unit: string; price: number; base_price: number
  price_source: string; bulk_min_qty: number | null; bulk_price: number | null; piece_price: number | null; stock: number
  low_stock_threshold: number; low: boolean; category: string
}
export type Decision = {
  id: number; type: string; status: string; phone: string; customer: string | null; order_id: number | null; title: string
  detail: string; severity: string; payload: any; resolution: string | null; created_at: string; order: Order | null
}
export type Step = { stage: string; title: string; status: string; ms: number; detail: any }
export type Trace = {
  id: number; phone: string; input_kind: string; ai_mode: string; model: string | null; prompt_tokens: number | null
  output_tokens: number | null; thought_tokens: number | null; total_tokens: number | null; model_latency_ms: number | null
  total_latency_ms: number | null; outcome: string; risk_flags: { code: string; severity: string; reason: string }[]
  created_at: string; stages: string[]; steps?: Step[]; extraction?: any; message?: Msg | null; message_id?: number | null
}

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init)
  if (!r.ok) {
    let detail = r.statusText
    try { detail = (await r.json()).detail ?? detail } catch { /* not json */ }
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
  }
  return r.json()
}
const json = (method: string, body: unknown): RequestInit => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

export const api = {
  health: () => req<any>('/api/health'),
  samples: () => req<any[]>('/api/samples'),
  conversations: () => req<any[]>('/api/conversations'),
  messages: (phone: string) => req<{ messages: Msg[]; pending_question: any; linked?: boolean; window_open?: boolean; ai_paused?: boolean }>(`/api/chat/${encodeURIComponent(phone)}/messages`),
  send: (phone: string, text: string | null, file?: File | Blob | null, filename?: string) => {
    const fd = new FormData()
    fd.append('phone', phone)
    if (text) fd.append('text', text)
    if (file) fd.append('file', file, filename ?? (file as File).name ?? 'upload')
    fd.append('client_msg_id', crypto.randomUUID())
    return req<any>('/api/chat/send', { method: 'POST', body: fd })
  },
  orders: () => req<Order[]>('/api/orders'),
  order: (id: number) => req<Order>(`/api/orders/${id}`),
  setStatus: (id: number, status: string) => req<Order>(`/api/orders/${id}/status`, json('POST', { status })),
  correct: (id: number, lineId: number, sku: string) => req<any>(`/api/orders/${id}/lines/${lineId}/correct`, json('POST', { sku })),
  products: () => req<Product[]>('/api/products'),
  createProduct: (body: any) => req<Product>('/api/products', json('POST', body)),
  patchProduct: (sku: string, body: any) => req<Product>(`/api/products/${sku}`, json('PATCH', body)),
  movements: (sku: string) => req<any[]>(`/api/products/${sku}/movements`),
  customers: () => req<any[]>('/api/customers'),
  createCustomer: (body: any) => req<any>('/api/customers', json('POST', body)),
  patchCustomer: (id: number, body: any) => req<any>(`/api/customers/${id}`, json('PATCH', body)),
  customer: (id: number) => req<any>(`/api/customers/${id}`),
  payment: (id: number, amount: number) => req<any>(`/api/customers/${id}/payment`, json('POST', { amount })),
  ledger: () => req<any[]>('/api/ledger'),
  decisions: (status = 'pending') => req<Decision[]>(`/api/decisions?status=${status}`),
  resolve: (id: number, action: string, note?: string, amount?: number) => req<any>(`/api/decisions/${id}/resolve`, json('POST', { action, note, amount })),
  dashboard: () => req<any>('/api/dashboard'),
  traces: () => req<Trace[]>('/api/traces'),
  trace: (id: number) => req<Trace>(`/api/traces/${id}`),
  importFile: (kind: string, file: File) => { const fd = new FormData(); fd.append('file', file); return req<any>(`/api/import/${kind}`, { method: 'POST', body: fd }) },
  reset: () => req<any>('/api/admin/reset', { method: 'POST' }),
  aiSettings: () => req<any>('/api/settings/ai'),
  saveAiSettings: (body: { api_key?: string; model?: string; fallback_model?: string }) => req<any>('/api/settings/ai', json('POST', body)),
  confirmInput: (body: { analysis_id: string; phone: string; text?: string; items?: { sku: string; qty: number; item?: string; raw_text?: string }[] }) =>
    req<any>('/api/inputs/confirm', json('POST', body)),
  whatsappStatus: () => req<WaStatus>('/api/whatsapp/status'),
  whatsappConfig: (body: Partial<{ phone_number_id: string; access_token: string; app_secret: string; template_name: string; template_lang: string; public_url: string; verify_token: string }>) =>
    req<WaStatus>('/api/whatsapp/config', json('POST', body)),
  whatsappCheck: () => req<WaStatus>('/api/whatsapp/check', { method: 'POST' }),
  whatsappDisconnect: () => req<WaStatus>('/api/whatsapp/disconnect', { method: 'POST' }),
  whatsappConversations: () => req<WaConversation[]>('/api/whatsapp/conversations'),
  whatsappAddContact: (phone: string, name: string, send_template: boolean) =>
    req<{ phone: string; name: string | null; template: string | null }>('/api/whatsapp/contacts', json('POST', { phone, name, send_template })),
  whatsappTemplate: (phone: string) => req<any>('/api/whatsapp/template', json('POST', { phone })),
  whatsappAi: (phone: string, paused: boolean) => req<any>('/api/whatsapp/ai', json('POST', { phone, paused })),
  whatsappOwnerReply: (phone: string, text: string) => req<{ ok: boolean; sent_to_whatsapp: boolean; note: string | null }>('/api/whatsapp/owner-reply', json('POST', { phone, text })),
}

export const rs = (n: number) => 'Rs ' + (Number.isInteger(n) ? n.toLocaleString('en-PK') : n.toLocaleString('en-PK', { maximumFractionDigits: 2 }))
export const qty = (q: number, unit: string) => `${+q.toFixed(3)} ${unit === 'pack' && q !== 1 ? 'packs' : unit}`
export const timeAgo = (iso: string) => {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  if (s < 60) return `${Math.floor(s)}s ago`
  if (s < 3600) return `${Math.floor(s / 60)}m ago`
  return new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}
export const STATUS_LABEL: Record<string, string> = {
  pending_clarification: 'Needs clarification', pending_confirmation: 'Awaiting customer yes', pending_owner_approval: 'Needs your approval',
  confirmed: 'New', packed: 'Packed', delivered: 'Delivered', cancelled: 'Cancelled',
}

export type WaCheck = { key: string; state: 'ok' | 'todo' | 'error'; title: string; detail: string }
export type WaStatus = {
  connected: boolean; configured: boolean; has_credentials: boolean; shop_phone: string; display_phone: string | null
  verified_name: string | null; phone_number_id: string; has_token: boolean; app_secret_set: boolean; from_env_file?: boolean
  api_version?: string; verify_token: string; public_url: string | null; webhook_url: string | null
  webhook_verified_at: string | null; last_inbound_at: string | null; template_name: string; template_lang: string
  ai_configured: boolean; checks?: WaCheck[]
}
export type WaConversation = {
  phone: string; pretty: string; name: string | null; type: string; balance: number; credit_limit: number
  last_text: string; last_at: string | null; last_dir: string | null; linked: boolean; window_open: boolean; ai_paused: boolean
}

export type AnalysisItem = {
  raw_text: string; item: string; qty: number | null; unit: string | null; confidence: number; uncertain: boolean
  status: 'ok' | 'choose' | 'not_in_catalog' | 'needs_quantity' | 'check_unit' | 'out_of_stock' | 'low_stock'
  sku: string | null; name: string | null; price: number | null; line_total: number | null; stock: number | null
  candidates: { sku: string; name: string; price: number; unit: string }[]
}
export type Analysis = {
  analysis_id: string; kind: 'audio' | 'image'; media_url: string; media: any; relevant: boolean; image_kind: string | null
  transcript: string; transcript_roman: string; language: string | null; items: AnalysisItem[]; unclear_items: string[]
  message: string | null; requires_confirmation: boolean; trace_id: number; ai: { mode: string; model: string | null; total_tokens: number | null; latency_ms: number | null }
}
