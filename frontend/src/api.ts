async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const resp = await fetch(url, options)
  if (!resp.ok) {
    let detail = resp.statusText
    try {
      const body = await resp.json()
      detail = body.detail ?? detail
    } catch {
      /* non-JSON error */
    }
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
  }
  if (resp.status === 204) return undefined as T
  return resp.json()
}

export const get = <T>(url: string) => request<T>(url)
export const post = <T>(url: string, body?: unknown) =>
  request<T>(url, {
    method: 'POST',
    headers: body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
export const patch = <T>(url: string, body: unknown) =>
  request<T>(url, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
export const del = (url: string) => request<void>(url, { method: 'DELETE' })
export const postForm = <T>(url: string, form: FormData) =>
  request<T>(url, { method: 'POST', body: form })

export interface Account {
  id: number
  connection_id: number | null
  provider: string
  name: string
  kind: 'checking' | 'card' | 'investment' | 'wallet' | 'liability'
  currency: string
  current_balance: string
  is_active: boolean
  last_synced_at: string | null
}

export interface Category {
  id: number
  name: string
  icon: string | null
  kind: 'expense' | 'income' | 'transfer'
}

export interface Transaction {
  id: number
  account_id: number
  booking_date: string
  amount: string
  currency: string
  description: string
  counterparty: string | null
  category_id: number | null
  is_internal_transfer: boolean
}

export interface Summary {
  net_worth: number
  cash: number
  investments: number
  debts: number
  accounts: {
    id: number
    name: string
    provider: string
    kind: string
    currency: string
    value: number
    last_synced_at: string | null
  }[]
}

export interface PositionRow {
  id: number
  account: string
  isin: string
  name: string
  ticker: string | null
  quantity: number
  avg_cost: number | null
  last_price: number | null
  last_price_at: string | null
  value: number | null
  cost: number | null
  pnl: number | null
  pnl_pct: number | null
}

export interface Connection {
  id: number
  provider: string
  name: string
  status: string
  consent_expires_at: string | null
  last_error: string | null
  accounts: { id: number; name: string }[]
}

export interface AdvisorStatus {
  provider: string
  model: string | null
  configured: boolean
  reason?: string
}

export type AdvisorEvent =
  | { type: 'tool'; name: string }
  | { type: 'delta'; text: string }
  | { type: 'done'; conversation_id: string }
  | { type: 'error'; message: string }

// The JSON helpers above can't consume Server-Sent Events; this streams the
// advisor chat endpoint with fetch + ReadableStream and invokes onEvent per event.
export async function streamAdvisorChat(
  body: { message: string; conversation_id?: string },
  onEvent: (event: AdvisorEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const resp = await fetch('/api/advisor/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
  if (!resp.ok || !resp.body) throw new Error(resp.statusText)
  const reader = resp.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const parts = buffer.split('\n\n')
    buffer = parts.pop() ?? ''
    for (const part of parts) {
      const line = part.split('\n').find((l) => l.startsWith('data:'))
      if (!line) continue
      try {
        onEvent(JSON.parse(line.slice(5).trim()) as AdvisorEvent)
      } catch {
        /* skip malformed frame */
      }
    }
  }
}

export const eur = (value: number | null | undefined) =>
  value == null
    ? '—'
    : new Intl.NumberFormat('it-IT', { style: 'currency', currency: 'EUR' }).format(value)
