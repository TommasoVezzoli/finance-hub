import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { del, eur, get, patch, post, type Account, type Connection } from '../api'

export default function Accounts() {
  const queryClient = useQueryClient()
  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ['accounts'] })
    queryClient.invalidateQueries({ queryKey: ['connections'] })
    queryClient.invalidateQueries({ queryKey: ['summary'] })
  }

  const accounts = useQuery({ queryKey: ['accounts'], queryFn: () => get<Account[]>('/api/accounts') })
  const connections = useQuery({
    queryKey: ['connections'],
    queryFn: () => get<Connection[]>('/api/connections'),
  })

  const syncAll = useMutation({
    mutationFn: () => post('/api/connections/sync-all'),
    onSuccess: invalidate,
  })

  return (
    <div className="space-y-8">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">Accounts & Connections</h1>
        <button
          className="rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
          disabled={syncAll.isPending}
          onClick={() => syncAll.mutate()}
        >
          {syncAll.isPending ? 'Syncing…' : '↻ Sync all'}
        </button>
      </div>

      <ConnectionsSection connections={connections.data ?? []} onChange={invalidate} />
      <ManualAccountsSection accounts={accounts.data ?? []} onChange={invalidate} />
    </div>
  )
}

function StatusBadge({ status }: { status: string }) {
  const styles: Record<string, string> = {
    active: 'bg-emerald-100 text-emerald-700',
    pending: 'bg-amber-100 text-amber-700',
    error: 'bg-red-100 text-red-700',
    expired: 'bg-red-100 text-red-700',
  }
  return (
    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${styles[status] ?? ''}`}>
      {status}
    </span>
  )
}

function ConnectionsSection({
  connections,
  onChange,
}: {
  connections: Connection[]
  onChange: () => void
}) {
  const [showBankPicker, setShowBankPicker] = useState(false)
  const [showTRPairing, setShowTRPairing] = useState(false)

  const syncOne = useMutation({
    mutationFn: (id: number) => post(`/api/connections/${id}/sync`),
    onSuccess: onChange,
  })
  const remove = useMutation({
    mutationFn: (id: number) => del(`/api/connections/${id}`),
    onSuccess: onChange,
  })

  return (
    <section className="space-y-3">
      <div className="flex items-center gap-3">
        <h2 className="font-semibold">Bank & broker connections</h2>
        <button
          className="rounded-lg border border-indigo-300 px-3 py-1.5 text-sm text-indigo-700 hover:bg-indigo-50"
          onClick={() => setShowBankPicker(true)}
        >
          + Connect bank (PSD2)
        </button>
        <button
          className="rounded-lg border border-indigo-300 px-3 py-1.5 text-sm text-indigo-700 hover:bg-indigo-50"
          onClick={() => setShowTRPairing(true)}
        >
          + Pair Trade Republic
        </button>
      </div>

      <div className="overflow-hidden rounded-xl bg-white shadow-sm">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
            <tr>
              <th className="px-4 py-3">Connection</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3">Consent expires</th>
              <th className="px-4 py-3">Accounts</th>
              <th className="px-4 py-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {connections.map((c) => (
              <tr key={c.id}>
                <td className="px-4 py-3">
                  <div className="font-medium">{c.name}</div>
                  {c.last_error && (
                    <div className="mt-0.5 max-w-md truncate text-xs text-red-500" title={c.last_error}>
                      {c.last_error}
                    </div>
                  )}
                </td>
                <td className="px-4 py-3">
                  <StatusBadge status={c.status} />
                </td>
                <td className="px-4 py-3 text-slate-500">
                  {c.consent_expires_at ? c.consent_expires_at.slice(0, 10) : '—'}
                </td>
                <td className="px-4 py-3 text-slate-500">
                  {c.accounts.map((a) => a.name).join(', ') || '—'}
                </td>
                <td className="px-4 py-3 text-right">
                  <button
                    className="mr-2 rounded px-2 py-1 text-xs text-indigo-600 hover:bg-indigo-50"
                    onClick={() => syncOne.mutate(c.id)}
                  >
                    sync
                  </button>
                  <button
                    className="rounded px-2 py-1 text-xs text-red-600 hover:bg-red-50"
                    onClick={() => {
                      if (confirm(`Delete ${c.name} and all its accounts/transactions?`))
                        remove.mutate(c.id)
                    }}
                  >
                    delete
                  </button>
                </td>
              </tr>
            ))}
            {connections.length === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-center text-slate-400">
                  No connections yet. Connect UniCredit/Hype via PSD2 or pair Trade Republic.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {(syncOne.isError || remove.isError) && (
        <p className="text-sm text-red-600">
          {((syncOne.error || remove.error) as Error).message}
        </p>
      )}
      {showBankPicker && <BankPickerDialog onClose={() => setShowBankPicker(false)} />}
      {showTRPairing && (
        <TRPairingDialog
          onClose={() => {
            setShowTRPairing(false)
            onChange()
          }}
        />
      )}
    </section>
  )
}

function BankPickerDialog({ onClose }: { onClose: () => void }) {
  const [filter, setFilter] = useState('')
  const banks = useQuery({
    queryKey: ['eb-banks'],
    queryFn: () => get<{ name: string; country: string }[]>('/api/connections/enablebanking/banks'),
  })
  const connect = useMutation({
    mutationFn: (bank: { name: string; country: string }) =>
      post<{ authorization_url: string }>('/api/connections/enablebanking/connect', {
        aspsp_name: bank.name,
        aspsp_country: bank.country,
      }),
    onSuccess: (data) => {
      window.location.href = data.authorization_url // off to the bank's consent page
    },
  })

  const filtered = (banks.data ?? []).filter((b) =>
    b.name.toLowerCase().includes(filter.toLowerCase()),
  )

  return (
    <div className="fixed inset-0 z-10 flex items-center justify-center bg-black/40" onClick={onClose}>
      <div
        className="flex max-h-[70vh] w-[28rem] flex-col rounded-xl bg-white p-6 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <h3 className="mb-3 font-semibold">Connect a bank via PSD2</h3>
        {banks.isError ? (
          <p className="text-sm text-red-600">
            {(banks.error as Error).message}
            <br />
            <span className="text-slate-500">
              Hint: Enable Banking must be configured in backend/.env (see README).
            </span>
          </p>
        ) : (
          <>
            <input
              autoFocus
              className="mb-3 rounded-lg border border-slate-300 px-3 py-2 text-sm"
              placeholder="Search (e.g. UniCredit, Hype)…"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
            <ul className="flex-1 divide-y divide-slate-100 overflow-y-auto text-sm">
              {filtered.map((b) => (
                <li key={`${b.name}-${b.country}`}>
                  <button
                    className="w-full px-2 py-2.5 text-left hover:bg-indigo-50 disabled:opacity-50"
                    disabled={connect.isPending}
                    onClick={() => connect.mutate(b)}
                  >
                    {b.name} <span className="text-xs text-slate-400">({b.country})</span>
                  </button>
                </li>
              ))}
              {banks.isLoading && <li className="py-6 text-center text-slate-400">Loading banks…</li>}
              {banks.isSuccess && filtered.length === 0 && (
                <li className="py-6 text-center text-slate-400">No bank matches.</li>
              )}
            </ul>
            {connect.isError && (
              <p className="mt-2 text-sm text-red-600">{(connect.error as Error).message}</p>
            )}
          </>
        )}
      </div>
    </div>
  )
}

function TRPairingDialog({ onClose }: { onClose: () => void }) {
  const [phone, setPhone] = useState('+39')
  const [pin, setPin] = useState('')
  const [code, setCode] = useState('')
  const [connectionId, setConnectionId] = useState<number | null>(null)

  const start = useMutation({
    mutationFn: () =>
      post<{ connection_id: number; countdown: number }>('/api/connections/traderepublic/pair', {
        phone_no: phone,
        pin,
      }),
    onSuccess: (d) => setConnectionId(d.connection_id),
  })
  const complete = useMutation({
    mutationFn: () =>
      post('/api/connections/traderepublic/complete', { connection_id: connectionId, code }),
    onSuccess: onClose,
  })

  const error = (start.error || complete.error) as Error | null

  return (
    <div className="fixed inset-0 z-10 flex items-center justify-center bg-black/40" onClick={onClose}>
      <div className="w-96 rounded-xl bg-white p-6 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <h3 className="mb-1 font-semibold">Pair Trade Republic</h3>
        <p className="mb-4 text-xs text-slate-500">
          Uses the unofficial Trade Republic API (read-only). Credentials are stored encrypted on
          this machine only.
        </p>
        {connectionId === null ? (
          <>
            <label className="mb-1 block text-xs text-slate-500">Phone number</label>
            <input
              className="mb-3 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
            />
            <label className="mb-1 block text-xs text-slate-500">PIN</label>
            <input
              type="password"
              className="mb-4 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              value={pin}
              onChange={(e) => setPin(e.target.value)}
            />
            <button
              className="w-full rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
              disabled={start.isPending || !phone || !pin}
              onClick={() => start.mutate()}
            >
              {start.isPending ? 'Contacting Trade Republic…' : 'Send code'}
            </button>
          </>
        ) : (
          <>
            <label className="mb-1 block text-xs text-slate-500">
              4-digit code (app notification or SMS)
            </label>
            <input
              className="mb-4 w-full rounded-lg border border-slate-300 px-3 py-2 text-center font-mono text-lg tracking-widest"
              maxLength={4}
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))}
            />
            <button
              className="w-full rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
              disabled={complete.isPending || code.length !== 4}
              onClick={() => complete.mutate()}
            >
              {complete.isPending ? 'Pairing & first sync…' : 'Confirm'}
            </button>
          </>
        )}
        {error && <p className="mt-3 text-sm text-red-600">{error.message}</p>}
      </div>
    </div>
  )
}

function ManualAccountsSection({
  accounts,
  onChange,
}: {
  accounts: Account[]
  onChange: () => void
}) {
  const [name, setName] = useState('')
  const [kind, setKind] = useState('checking')
  const [balance, setBalance] = useState('0')

  const create = useMutation({
    mutationFn: () =>
      post('/api/accounts', { name, kind, current_balance: balance || '0' }),
    onSuccess: () => {
      setName('')
      setBalance('0')
      onChange()
    },
  })
  const remove = useMutation({
    mutationFn: (id: number) => del(`/api/accounts/${id}`),
    onSuccess: onChange,
  })
  const rename = useMutation({
    mutationFn: ({ id, name }: { id: number; name: string }) =>
      patch(`/api/accounts/${id}`, { name }),
    onSuccess: onChange,
  })
  const updateBalance = useMutation({
    mutationFn: ({ id, current_balance }: { id: number; current_balance: string }) =>
      patch(`/api/accounts/${id}`, { current_balance }),
    onSuccess: onChange,
  })

  const onRename = (a: Account) => {
    const newName = prompt('New account name:', a.name)?.trim()
    if (newName && newName !== a.name) rename.mutate({ id: a.id, name: newName })
  }

  const onSetBalance = (a: Account) => {
    const label = a.kind === 'liability' ? 'Amount owed (€):' : 'Current balance (€):'
    const value = prompt(label, a.current_balance)?.trim().replace(',', '.')
    if (value && !isNaN(Number(value))) updateBalance.mutate({ id: a.id, current_balance: value })
  }

  return (
    <section className="space-y-3">
      <h2 className="font-semibold">All accounts</h2>
      <p className="text-sm text-slate-500">
        Rename any account with ✏️. Add manual accounts for anything without an API: cash, PayPal
        (with CSV imports), loans and money owed (kind “liability”).
      </p>
      <div className="flex flex-wrap items-end gap-3 rounded-xl bg-white p-4 shadow-sm">
        <div>
          <label className="mb-1 block text-xs text-slate-500">Name</label>
          <input
            className="w-56 rounded-lg border border-slate-300 px-3 py-2 text-sm"
            placeholder="e.g. PayPal, Student loan"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div>
          <label className="mb-1 block text-xs text-slate-500">Type</label>
          <select
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            value={kind}
            onChange={(e) => setKind(e.target.value)}
          >
            <option value="checking">Checking</option>
            <option value="wallet">Wallet (PayPal/cash)</option>
            <option value="card">Card</option>
            <option value="investment">Investment</option>
            <option value="liability">Liability (debt)</option>
          </select>
        </div>
        <div>
          <label className="mb-1 block text-xs text-slate-500">
            {kind === 'liability' ? 'Amount owed (€)' : 'Current balance (€)'}
          </label>
          <input
            className="w-36 rounded-lg border border-slate-300 px-3 py-2 text-sm"
            value={balance}
            onChange={(e) => setBalance(e.target.value)}
          />
        </div>
        <button
          className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
          disabled={!name.trim() || create.isPending}
          onClick={() => create.mutate()}
        >
          Add
        </button>
        {create.isError && <p className="text-sm text-red-600">{(create.error as Error).message}</p>}
      </div>

      <div className="overflow-hidden rounded-xl bg-white shadow-sm">
        <table className="w-full text-sm">
          <tbody className="divide-y divide-slate-100">
            {accounts.map((a) => (
              <tr key={a.id}>
                <td className="px-4 py-3 font-medium">
                  {a.name}
                  <button
                    className="ml-2 rounded px-1.5 py-0.5 text-xs text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                    title="Rename account"
                    onClick={() => onRename(a)}
                  >
                    ✏️
                  </button>
                </td>
                <td className="px-4 py-3 text-slate-500">
                  {a.kind}
                  {a.connection_id !== null && (
                    <span className="ml-2 rounded bg-indigo-50 px-1.5 text-xs text-indigo-600">
                      connected
                    </span>
                  )}
                </td>
                <td
                  className={`px-4 py-3 text-right font-medium ${
                    a.kind === 'liability' ? 'text-red-600' : ''
                  }`}
                >
                  {a.kind === 'liability'
                    ? eur(-Number(a.current_balance))
                    : eur(Number(a.current_balance))}
                </td>
                <td className="px-4 py-3 text-right">
                  {a.connection_id === null && (
                    <>
                      <button
                        className="mr-2 rounded px-2 py-1 text-xs text-indigo-600 hover:bg-indigo-50"
                        onClick={() => onSetBalance(a)}
                      >
                        set balance
                      </button>
                      <button
                        className="rounded px-2 py-1 text-xs text-red-600 hover:bg-red-50"
                        onClick={() => {
                          if (confirm(`Delete ${a.name} and its transactions?`)) remove.mutate(a.id)
                        }}
                      >
                        delete
                      </button>
                    </>
                  )}
                </td>
              </tr>
            ))}
            {accounts.length === 0 && (
              <tr>
                <td className="px-4 py-8 text-center text-slate-400">No accounts yet.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {(remove.isError || rename.isError || updateBalance.isError) && (
        <p className="text-sm text-red-600">
          {((remove.error || rename.error || updateBalance.error) as Error).message}
        </p>
      )}
    </section>
  )
}
