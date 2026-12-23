import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ChevronDown } from 'lucide-react'
import { eur, eurSigned, formatDay, get, type Summary } from '../api'
import { CashflowChart, NetWorthChart, type MonthPoint, type NetWorthPoint } from '../charts'
import { BarList, ErrorText, Money, Segmented, Stepper } from '../ui'

type Range = '1M' | '3M' | '1Y'
const RANGE_DAYS: Record<Range, number> = { '1M': 31, '3M': 92, '1Y': 366 }
const RANGES = (Object.keys(RANGE_DAYS) as Range[]).map((r) => ({ value: r, label: r }))

// Local calendar day; toISOString() would give yesterday shortly after midnight.
const localDay = (d: Date) => d.toLocaleDateString('sv-SE')
const currentMonth = () => localDay(new Date()).slice(0, 7)

function shiftMonth(month: string, delta: number) {
  const [y, m] = month.split('-').map(Number)
  return localDay(new Date(y, m - 1 + delta, 1)).slice(0, 7)
}

function pointsSince(points: NetWorthPoint[], days: number) {
  const start = new Date()
  start.setDate(start.getDate() - days)
  const from = localDay(start)
  return points.filter((p) => p.date >= from)
}

export default function Dashboard() {
  const [month, setMonth] = useState(currentMonth())
  const [range, setRange] = useState<Range>('3M')

  const summary = useQuery({
    queryKey: ['summary'],
    queryFn: () => get<Summary>('/api/dashboard/summary'),
  })
  const history = useQuery({
    queryKey: ['networth-history'],
    queryFn: () => get<NetWorthPoint[]>('/api/dashboard/networth-history'),
  })
  const spending = useQuery({
    queryKey: ['spending', month],
    queryFn: () =>
      get<{ category: string; icon: string | null; total: number; count: number }[]>(
        `/api/dashboard/spending?month=${month}`,
      ),
  })
  const monthly = useQuery({
    queryKey: ['monthly'],
    queryFn: () => get<MonthPoint[]>('/api/dashboard/monthly'),
  })

  const s = summary.data
  const points = pointsSince(history.data ?? [], RANGE_DAYS[range])
  const change = s && points.length > 1 ? s.net_worth - points[0].net_worth : null
  const spent = spending.data?.reduce((sum, c) => sum + c.total, 0) ?? 0
  const monthName = new Date(`${month}-15T12:00:00`).toLocaleDateString('en-GB', {
    month: 'long',
    year: 'numeric',
  })

  return (
    <div className="space-y-12">
      <section aria-label="Net worth">
        <h1 className="mb-1 text-base font-medium tracking-normal text-muted">Net worth</h1>
        <Money
          value={s?.net_worth}
          className="block text-5xl leading-tight font-semibold tracking-tight md:text-6xl"
        />
        <p className="mt-1 min-h-6">
          {change !== null && (
            <>
              <span className={change >= 0 ? 'text-gain' : 'text-loss'}>{eurSigned(change)}</span>
              <span className="text-muted"> since {formatDay(points[0].date)}</span>
            </>
          )}
        </p>
        <ErrorText error={summary.error} />
        <div className="mt-6">
          {points.length > 1 ? (
            <NetWorthChart points={points} />
          ) : (
            history.data && (
              <p className="border-y border-line py-10 text-muted">
                Your chart starts once there are two days of balances. One is saved after every
                sync.
              </p>
            )
          )}
        </div>
        <div className="mt-3 -ml-3">
          <Segmented label="Period" options={RANGES} value={range} onChange={setRange} />
        </div>
      </section>

      <div className="grid grid-cols-1 gap-12 lg:grid-cols-2 lg:gap-16">
        <section>
          <h2 className="mb-2 flex min-h-10 items-center">What it is made of</h2>
          {s && <Breakdown summary={s} />}
        </section>

        <section>
          <div className="mb-2 flex min-h-10 flex-wrap items-center justify-between gap-2">
            <h2>Spending</h2>
            <Stepper
              what="month"
              label={monthName}
              onPrevious={() => setMonth(shiftMonth(month, -1))}
              onNext={() => setMonth(shiftMonth(month, 1))}
              nextDisabled={month >= currentMonth()}
            />
          </div>
          {spending.data && spending.data.length > 0 ? (
            <>
              <Money value={spent} className="mb-6 block text-3xl font-semibold tracking-tight" />
              <BarList
                rows={spending.data.map((c) => ({
                  key: c.category,
                  label: c.category,
                  category: { name: c.category, icon: c.icon },
                  value: c.total,
                }))}
              />
            </>
          ) : (
            spending.data && <p className="py-6 text-muted">Nothing spent in {monthName}.</p>
          )}
          <ErrorText error={spending.error} />
        </section>
      </div>

      <section>
        <h2>Money in and out</h2>
        <p className="mb-4 text-sm text-muted">
          Leaves out transfers between your accounts and transactions you excluded.
        </p>
        {monthly.data && monthly.data.length > 0 ? (
          <CashflowChart months={monthly.data} />
        ) : (
          monthly.data && (
            <p className="py-6 text-muted">This fills in once you have transactions.</p>
          )
        )}
        <ErrorText error={monthly.error} />
      </section>
    </div>
  )
}

interface Part {
  label: string
  total: number
  accounts: { id: number; name: string; value: number }[]
}

function partsOf(s: Summary): Part[] {
  const ofKind = (...kinds: string[]) => s.accounts.filter((a) => kinds.includes(a.kind))
  const brokers = ofKind('investment')
  const parts: Part[] = [
    {
      label: 'Cash',
      total: s.cash,
      accounts: [
        ...ofKind('checking', 'card', 'wallet'),
        // Money waiting at a broker is cash, so it is listed here too.
        ...brokers
          .filter((a) => a.broker_cash)
          .map((a) => ({ ...a, name: `${a.name} (uninvested)`, value: a.broker_cash! })),
      ],
    },
    {
      label: 'Investments',
      total: s.investments,
      accounts: brokers.map((a) => ({ ...a, value: a.value - (a.broker_cash ?? 0) })),
    },
    { label: 'Belongings', total: s.belongings, accounts: ofKind('asset') },
    {
      label: 'Debts',
      total: -s.debts,
      accounts: ofKind('liability').map((a) => ({ ...a, value: -a.value })),
    },
  ]
  return parts.filter((p) => p.accounts.length > 0)
}

function Breakdown({ summary }: { summary: Summary }) {
  const parts = partsOf(summary)
  if (parts.length === 0) {
    return (
      <div className="py-6">
        <p className="mb-4 text-muted">Connect a bank or add what you own to see it here.</p>
        <Link to="/accounts" className="btn btn-primary">
          Go to accounts
        </Link>
      </div>
    )
  }
  return (
    <div>
      {parts.map((p) => (
        <details key={p.label} className="group border-b border-line">
          <summary className="flex min-h-16 list-none items-center gap-3 [&::-webkit-details-marker]:hidden">
            <span className="flex-1 font-medium">{p.label}</span>
            <span className={`font-semibold ${p.total < 0 ? 'text-loss' : ''}`}>
              {eur(p.total)}
            </span>
            <ChevronDown
              size={18}
              aria-hidden="true"
              className="text-muted group-open:rotate-180"
            />
          </summary>
          <ul className="pb-3">
            {p.accounts.map((a) => (
              <li key={a.id} className="flex justify-between gap-4 py-2 pr-[1.875rem] text-muted">
                <span className="min-w-0 truncate">{a.name}</span>
                <span className="shrink-0">{eur(a.value)}</span>
              </li>
            ))}
          </ul>
        </details>
      ))}
    </div>
  )
}
