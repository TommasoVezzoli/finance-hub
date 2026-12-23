import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronRight, Plus, RefreshCw } from 'lucide-react'
import {
  del,
  eur,
  formatDay,
  get,
  KIND_LABELS,
  parseAmount,
  patch,
  post,
  type Account,
  type Connection,
  type Summary,
} from '../api'
import { DeleteButton, Dialog, ErrorText, Field, PageHeader } from '../ui'

export default function Accounts() {
  const queryClient = useQueryClient()
  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ['accounts'] })
    queryClient.invalidateQueries({ queryKey: ['connections'] })
    queryClient.invalidateQueries({ queryKey: ['summary'] })
    queryClient.invalidateQueries({ queryKey: ['networth-history'] })
    queryClient.invalidateQueries({ queryKey: ['transactions'] })
    queryClient.invalidateQueries({ queryKey: ['monthly'] })
    queryClient.invalidateQueries({ queryKey: ['spending'] })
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
    <div>
      <PageHeader title="Accounts">
        <button
          className="btn btn-plain"
          disabled={syncAll.isPending}
          onClick={() => syncAll.mutate()}
        >
          <RefreshCw
            size={17}
            aria-hidden="true"
            className={syncAll.isPending ? 'motion-safe:animate-spin' : ''}
          />
          {syncAll.isPending ? 'Syncing…' : 'Sync all'}
        </button>
      </PageHeader>
      <ErrorText error={accounts.error ?? connections.error ?? syncAll.error} />

      <div className="space-y-12">
        <OwnAndOwe accounts={accounts.data} onChange={invalidate} />
        <Connections connections={connections.data} onChange={invalidate} />
      </div>
    </div>
  )
}

const STATUS: Record<string, { label: string; color: string }> = {
  active: { label: 'Connected', color: 'bg-gain' },
  pending: { label: 'Not finished', color: 'bg-warn' },
  error: { label: 'Sync failed', color: 'bg-loss' },
  expired: { label: 'Access expired, connect again', color: 'bg-loss' },
}

function Connections({
  connections,
  onChange,
}: {
  connections: Connection[] | undefined
  onChange: () => void
}) {
  const [adding, setAdding] = useState<'bank' | 'trade_republic' | null>(null)
  const [openId, setOpenId] = useState<number | null>(null)
  const open = connections?.find((c) => c.id === openId)

  const syncOne = useMutation({
    mutationFn: (id: number) => post(`/api/connections/${id}/sync`),
    onSettled: onChange,
  })
  const remove = useMutation({
    mutationFn: (id: number) => del(`/api/connections/${id}`),
    onSuccess: () => {
      setOpenId(null)
      onChange()
    },
  })

  return (
    <section>
      <h2 className="mb-2">Bank connections</h2>
      {connections?.map((c) => {
        const status = STATUS[c.status] ?? { label: c.status, color: 'bg-edge' }
        return (
          <button
            key={c.id}
            className="row min-h-16"
            onClick={() => {
              syncOne.reset()
              remove.reset()
              setOpenId(c.id)
            }}
          >
            <span className="min-w-0 flex-1">
              <span className="block truncate font-medium">{c.name}</span>
              <span className="flex items-center gap-2 text-sm text-muted">
                <span className={`size-2 shrink-0 rounded-full ${status.color}`} />
                <span className="truncate">{status.label}</span>
              </span>
            </span>
            <ChevronRight size={18} aria-hidden="true" className="text-muted" />
          </button>
        )
      })}
      {connections?.length === 0 && (
        <p className="border-y border-line py-6 text-muted">
          Connect a bank to bring in balances and transactions automatically.
        </p>
      )}
      <div className="mt-4 flex flex-wrap gap-2">
        <button className="btn btn-plain" onClick={() => setAdding('bank')}>
          Connect a bank
        </button>
        <button className="btn btn-plain" onClick={() => setAdding('trade_republic')}>
          Pair Trade Republic
        </button>
      </div>

      {open && (
        <Dialog title={open.name} onClose={() => setOpenId(null)}>
          <div className="space-y-4">
            {open.last_error && <p className="text-sm break-words text-loss">{open.last_error}</p>}
            <dl>
              <div className="flex justify-between gap-6 border-b border-line py-3">
                <dt className="text-muted">Accounts</dt>
                <dd className="text-right">
                  {open.accounts.map((a) => a.name).join(', ') || 'None yet'}
                </dd>
              </div>
              {open.consent_expires_at && (
                <div className="flex justify-between gap-6 border-b border-line py-3">
                  <dt className="text-muted">Access until</dt>
                  <dd>{formatDay(open.consent_expires_at)}</dd>
                </div>
              )}
            </dl>
            <ErrorText error={syncOne.error ?? remove.error} />
            <button
              className="btn btn-primary w-full"
              disabled={syncOne.isPending}
              onClick={() => syncOne.mutate(open.id)}
            >
              {syncOne.isPending ? 'Syncing…' : 'Sync now'}
            </button>
            <DeleteButton
              label="Remove connection"
              warning={`This deletes ${open.name}, its accounts and all their transactions from Finance Hub. Your bank is not affected.`}
              pending={remove.isPending}
              onDelete={() => remove.mutate(open.id)}
            />
          </div>
        </Dialog>
      )}
      {adding === 'bank' && <BankPickerDialog onClose={() => setAdding(null)} />}
      {adding === 'trade_republic' && (
        <TRPairingDialog
          onClose={() => {
            setAdding(null)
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
    <Dialog title="Connect a bank" onClose={onClose}>
      {banks.isError ? (
        <div className="space-y-2">
          <ErrorText error={banks.error} />
          <p className="text-sm text-muted">
            Enable Banking has to be set up in backend/.env first. The README explains how.
          </p>
        </div>
      ) : (
        <>
          <input
            type="search"
            aria-label="Search banks"
            autoFocus
            className="field"
            placeholder="Search for your bank"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          />
          <ul className="mt-2 h-[45dvh] overflow-y-auto">
            {filtered.map((b) => (
              <li key={`${b.name}-${b.country}`}>
                <button
                  className="row min-h-12 disabled:opacity-40"
                  disabled={connect.isPending}
                  onClick={() => connect.mutate(b)}
                >
                  <span className="flex-1">{b.name}</span>
                  <span className="pr-2 text-sm text-muted">{b.country}</span>
                </button>
              </li>
            ))}
            {banks.isLoading && <li className="py-6 text-muted">Loading banks…</li>}
            {banks.isSuccess && filtered.length === 0 && (
              <li className="py-6 text-muted">No bank with that name.</li>
            )}
          </ul>
          <ErrorText error={connect.error} />
        </>
      )}
    </Dialog>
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

  const askingForCode = connectionId !== null
  const ready = askingForCode ? code.length === 4 : phone !== '' && pin !== ''
  const pending = start.isPending || complete.isPending

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!ready || pending) return
    if (askingForCode) complete.mutate()
    else start.mutate()
  }

  return (
    <Dialog title="Pair Trade Republic" onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        <p className="text-sm text-muted">
          This uses an unofficial connection that only reads your data. Your login is stored
          encrypted on this computer.
        </p>
        {askingForCode ? (
          <Field label="4-digit code from the app or SMS" htmlFor="tr-code">
            <input
              id="tr-code"
              inputMode="numeric"
              autoComplete="one-time-code"
              autoFocus
              className="field"
              maxLength={4}
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))}
            />
          </Field>
        ) : (
          <>
            <Field label="Phone number" htmlFor="tr-phone">
              <input
                id="tr-phone"
                type="tel"
                className="field"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
              />
            </Field>
            <Field label="PIN" htmlFor="tr-pin">
              <input
                id="tr-pin"
                type="password"
                inputMode="numeric"
                className="field"
                value={pin}
                onChange={(e) => setPin(e.target.value)}
              />
            </Field>
          </>
        )}
        <ErrorText error={start.error ?? complete.error} />
        <button className="btn btn-primary w-full" disabled={!ready || pending}>
          {askingForCode
            ? pending
              ? 'Pairing…'
              : 'Pair'
            : pending
              ? 'Contacting Trade Republic…'
              : 'Send code'}
        </button>
      </form>
    </Dialog>
  )
}

type EntryType = 'cash' | 'liability' | 'asset' | 'checking' | 'wallet' | 'card' | 'investment'

const ENTRY_TYPES: { value: EntryType; label: string; amount: string; example: string }[] = [
  { value: 'cash', label: 'Cash', amount: 'Amount (€)', example: 'Cash at home' },
  { value: 'liability', label: 'Debt', amount: 'Amount owed (€)', example: 'Student loan' },
  { value: 'asset', label: 'Belonging', amount: 'Value (€)', example: 'Car' },
  { value: 'checking', label: 'Bank account', amount: 'Balance (€)', example: 'Savings account' },
  { value: 'wallet', label: 'Online wallet', amount: 'Balance (€)', example: 'PayPal' },
  { value: 'card', label: 'Card', amount: 'Balance (€)', example: 'Credit card' },
  { value: 'investment', label: 'Investment', amount: 'Balance (€)', example: 'Scalable Capital' },
]

// Local calendar day; toISOString() would give yesterday shortly after midnight.
const today = () => new Date().toLocaleDateString('sv-SE')

function AddEntryForm({ onAdded }: { onAdded: () => void }) {
  const [type, setType] = useState<EntryType>('cash')
  const [name, setName] = useState('')
  const [amount, setAmount] = useState('')
  const [changes, setChanges] = useState(false)
  const [startDate, setStartDate] = useState(today())
  const [rate, setRate] = useState('')
  const [payment, setPayment] = useState('')

  const entry = ENTRY_TYPES.find((t) => t.value === type)!
  const isDebt = type === 'liability'
  const canChange = isDebt || type === 'asset'
  const scheduled = canChange && changes
  const parsed = {
    amount: parseAmount(amount),
    rate: rate.trim() ? parseAmount(rate) : '0',
    payment: payment.trim() ? parseAmount(payment) : '0',
  }
  const valid =
    name.trim() !== '' &&
    parsed.amount !== null &&
    (!scheduled || (startDate !== '' && parsed.rate !== null && parsed.payment !== null))

  const create = useMutation({
    mutationFn: () =>
      post('/api/accounts', {
        name: name.trim(),
        kind: type === 'cash' ? 'wallet' : type,
        current_balance: parsed.amount,
        ...(scheduled && {
          start_date: startDate,
          yearly_rate_pct: parsed.rate,
          ...(isDebt && { monthly_payment: parsed.payment }),
        }),
      }),
    onSuccess: onAdded,
  })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (valid && !create.isPending) create.mutate()
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      <Field label="Type" htmlFor="entry-type">
        <select
          id="entry-type"
          className="field"
          value={type}
          onChange={(e) => {
            setType(e.target.value as EntryType)
            setChanges(false)
          }}
        >
          {ENTRY_TYPES.map((t) => (
            <option key={t.value} value={t.value}>
              {t.label}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Name" htmlFor="entry-name">
        <input
          id="entry-name"
          className="field"
          placeholder={entry.example}
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
      </Field>
      <Field
        label={!scheduled ? entry.amount : isDebt ? 'Owed on that date (€)' : 'Price paid (€)'}
        htmlFor="entry-amount"
      >
        <input
          id="entry-amount"
          inputMode="decimal"
          className="field"
          placeholder="0,00"
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
        />
      </Field>

      {canChange && (
        <label className="flex items-start gap-3">
          <input
            type="checkbox"
            className="mt-1 size-4 shrink-0"
            checked={changes}
            onChange={(e) => setChanges(e.target.checked)}
          />
          {isDebt
            ? 'I pay this back monthly, so lower the amount automatically'
            : 'This loses value over time, so lower the amount automatically'}
        </label>
      )}

      {scheduled && (
        <>
          <Field label={isDebt ? 'Date of that amount' : 'Bought on'} htmlFor="entry-date">
            <input
              id="entry-date"
              type="date"
              max={today()}
              className="field"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
            />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field
              label={isDebt ? 'Interest per year (%)' : 'Value lost per year (%)'}
              htmlFor="entry-rate"
            >
              <input
                id="entry-rate"
                inputMode="decimal"
                className="field"
                placeholder={isDebt ? '4' : '15'}
                value={rate}
                onChange={(e) => setRate(e.target.value)}
              />
            </Field>
            {isDebt && (
              <Field label="Monthly payment (€)" htmlFor="entry-payment">
                <input
                  id="entry-payment"
                  inputMode="decimal"
                  className="field"
                  placeholder="200"
                  value={payment}
                  onChange={(e) => setPayment(e.target.value)}
                />
              </Field>
            )}
          </div>
        </>
      )}
      <ErrorText error={create.error} />
      <button className="btn btn-primary w-full" disabled={!valid || create.isPending}>
        {create.isPending ? 'Adding…' : 'Add'}
      </button>
    </form>
  )
}

function scheduleNote(a: Account) {
  if (!a.start_date) return null
  const start = `${eur(Number(a.start_value))} on ${formatDay(a.start_date)}`
  const rate = Number(a.yearly_rate_pct)
  if (a.kind === 'asset') return `${start}, loses ${rate}% a year`
  return `${start}, pays ${eur(Number(a.monthly_payment))} a month${rate ? ` at ${rate}% interest` : ''}`
}

const GROUPS: { label: string; kinds: Account['kind'][] }[] = [
  { label: 'Cash and bank accounts', kinds: ['checking', 'card', 'wallet'] },
  { label: 'Investments', kinds: ['investment'] },
  { label: 'Belongings', kinds: ['asset'] },
  { label: 'Debts', kinds: ['liability'] },
]

function OwnAndOwe({
  accounts,
  onChange,
}: {
  accounts: Account[] | undefined
  onChange: () => void
}) {
  const [adding, setAdding] = useState(false)
  const [openId, setOpenId] = useState<number | null>(null)
  const open = accounts?.find((a) => a.id === openId)

  // The summary knows what a broker's holdings are worth; the account only knows its cash.
  const summary = useQuery({
    queryKey: ['summary'],
    queryFn: () => get<Summary>('/api/dashboard/summary'),
  })
  const valueOf = (a: Account) => {
    const value =
      summary.data?.accounts.find((x) => x.id === a.id)?.value ?? Number(a.value_today)
    return a.kind === 'liability' ? -value : value
  }

  return (
    <section>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h2>Everything you own and owe</h2>
        <button className="btn btn-primary" onClick={() => setAdding(true)}>
          <Plus size={18} aria-hidden="true" />
          Add
        </button>
      </div>

      <div className="space-y-8">
        {GROUPS.map(({ label, kinds }) => {
          const group = accounts?.filter((a) => kinds.includes(a.kind)) ?? []
          if (group.length === 0) return null
          return (
            <div key={label}>
              <h3 className="border-b border-line pb-2 text-sm font-medium text-muted">{label}</h3>
              {group.map((a) => (
                <button key={a.id} className="row min-h-16" onClick={() => setOpenId(a.id)}>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{a.name}</span>
                    <span className="block text-sm text-muted">
                      {scheduleNote(a) ??
                        `${KIND_LABELS[a.kind]}${a.connection_id !== null ? ', updates by itself' : ''}`}
                    </span>
                  </span>
                  <span
                    className={`shrink-0 font-semibold ${a.kind === 'liability' ? 'text-loss' : ''}`}
                  >
                    {eur(valueOf(a))}
                  </span>
                  <ChevronRight size={18} aria-hidden="true" className="shrink-0 text-muted" />
                </button>
              ))}
            </div>
          )
        })}
      </div>
      {accounts?.length === 0 && (
        <p className="border-y border-line py-6 text-muted">
          Add what your banks don’t know about: cash, debts, and belongings such as a car.
        </p>
      )}

      {adding && (
        <Dialog title="Add something you own or owe" onClose={() => setAdding(false)}>
          <AddEntryForm
            onAdded={() => {
              setAdding(false)
              onChange()
            }}
          />
        </Dialog>
      )}
      {open && (
        <EditDialog
          key={open.id}
          account={open}
          onClose={() => setOpenId(null)}
          onChange={() => {
            setOpenId(null)
            onChange()
          }}
        />
      )}
    </section>
  )
}

function EditDialog({
  account,
  onClose,
  onChange,
}: {
  account: Account
  onClose: () => void
  onChange: () => void
}) {
  const manual = account.connection_id === null
  // An investment's own balance is the money not invested; its holdings are valued separately.
  const editable = account.kind === 'investment' ? account.current_balance : account.value_today
  const shown = Number(editable).toLocaleString('it-IT', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })
  const [name, setName] = useState(account.name)
  const [amount, setAmount] = useState(shown)
  const parsed = parseAmount(amount)

  // Send only what changed: a new amount restarts the schedule of a car or loan.
  const changes: { name?: string; current_balance?: string } = {}
  if (name.trim() !== account.name) changes.name = name.trim()
  if (manual && amount !== shown && parsed !== null) changes.current_balance = parsed
  const valid =
    name.trim() !== '' && (!manual || parsed !== null) && Object.keys(changes).length > 0

  const save = useMutation({
    mutationFn: () => patch(`/api/accounts/${account.id}`, changes),
    onSuccess: onChange,
  })
  const remove = useMutation({
    mutationFn: () => del(`/api/accounts/${account.id}`),
    onSuccess: onChange,
  })

  return (
    <Dialog title={account.name} onClose={onClose}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault()
          if (valid && !save.isPending) save.mutate()
        }}
      >
        <Field label="Name" htmlFor="edit-name">
          <input
            id="edit-name"
            className="field"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        {manual && (
          <Field
            label={
              account.kind === 'liability'
                ? 'Owed today (€)'
                : account.kind === 'investment'
                  ? 'Balance without holdings (€)'
                  : 'Value today (€)'
            }
            htmlFor="edit-amount"
          >
            <input
              id="edit-amount"
              inputMode="decimal"
              className="field"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          </Field>
        )}
        {account.start_date && (
          <p className="text-sm text-muted">
            {scheduleNote(account)}. A new amount restarts this from today.
          </p>
        )}
        {!manual && (
          <p className="text-sm text-muted">
            The balance comes from your bank. To remove this account, remove its bank connection.
          </p>
        )}
        <ErrorText error={save.error ?? remove.error} />
        <button className="btn btn-primary w-full" disabled={!valid || save.isPending}>
          {save.isPending ? 'Saving…' : 'Save'}
        </button>
        {manual && (
          <DeleteButton
            label="Delete"
            warning={`This deletes ${account.name} and its transactions.`}
            pending={remove.isPending}
            onDelete={() => remove.mutate()}
          />
        )}
      </form>
    </Dialog>
  )
}
