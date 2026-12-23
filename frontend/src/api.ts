export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

/** Fired when the backend answers that it is locked; LockGate listens for it. */
export const LOCKED_EVENT = 'finance-hub:locked'

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const resp = await fetch(url, options)
  if (!resp.ok) {
    if (resp.status === 401) window.dispatchEvent(new Event(LOCKED_EVENT))
    let detail = resp.statusText
    try {
      const body = await resp.json()
      detail = body.detail ?? detail
    } catch {
      /* non-JSON error */
    }
    throw new ApiError(resp.status, typeof detail === 'string' ? detail : JSON.stringify(detail))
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
  kind: 'checking' | 'card' | 'investment' | 'wallet' | 'liability' | 'asset'
  currency: string
  current_balance: string
  value_today: string
  start_value: string | null
  start_date: string | null
  yearly_rate_pct: string | null
  monthly_payment: string | null
  linked_account_id: number | null
  is_active: boolean
  last_synced_at: string | null
}

export interface Category {
  id: number
  name: string
  icon: string | null
  kind: 'expense' | 'income' | 'transfer'
  is_custom: boolean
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
  excluded_from_analytics: boolean
}

export interface Summary {
  net_worth: number
  liquid: number
  cash: number
  investments: number
  belongings: number
  debts: number
  accounts: {
    id: number
    name: string
    provider: string
    kind: string
    currency: string
    value: number
    broker_cash?: number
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
  if (resp.status === 401) window.dispatchEvent(new Event(LOCKED_EVENT))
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

export const KIND_LABELS: Record<string, string> = {
  checking: 'Checking',
  card: 'Card',
  investment: 'Investment',
  wallet: 'Wallet or cash',
  liability: 'Debt',
  asset: 'Belonging',
}

/** Read an amount typed the European or English way ("1.500", "1.500,50", "1500.50").
 *  Returns null when it is not a number. */
export function parseAmount(input: string): string | null {
  let text = input.replace(/[\s€]/g, '')
  if (text.includes(',')) text = text.replace(/\./g, '').replace(',', '.')
  else if (/^-?[1-9]\d{0,2}(\.\d{3})+$/.test(text)) text = text.replace(/\./g, '')
  return /^-?\d+(\.\d+)?$/.test(text) ? text : null
}

const euro = new Intl.NumberFormat('it-IT', {
  style: 'currency',
  currency: 'EUR',
  useGrouping: 'always',
})
const euroWhole = new Intl.NumberFormat('it-IT', {
  style: 'currency',
  currency: 'EUR',
  useGrouping: 'always',
  maximumFractionDigits: 0,
})
// A real minus sign lines up with digits; the hyphen Intl gives does not.
const minus = (text: string) => text.replace('-', '−')

export const eur = (value: number | null | undefined) =>
  value == null ? '—' : minus(euro.format(value))
export const eurWhole = (value: number) => minus(euroWhole.format(value))
export const eurSigned = (value: number) => (value > 0 ? '+' : '') + eur(value)

/** "2026-12-23" as "23 Dec 2026", or without the year when it is this year. */
export function formatDay(day: string) {
  const date = new Date(`${day.slice(0, 10)}T12:00:00`)
  const year = date.getFullYear() === new Date().getFullYear() ? undefined : 'numeric'
  return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year })
}
