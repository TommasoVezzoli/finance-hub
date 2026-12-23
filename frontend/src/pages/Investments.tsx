import { useEffect } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronDown, RefreshCw } from 'lucide-react'
import { eur, eurSigned, get, post, type PositionRow } from '../api'
import { BarList, ErrorText, Money, PageHeader } from '../ui'

const REFRESH_MS = 60_000

export default function Investments() {
  const queryClient = useQueryClient()

  const positions = useQuery({
    queryKey: ['positions'],
    queryFn: () => get<PositionRow[]>('/api/investments/positions'),
  })

  const refresh = useMutation({
    mutationFn: () => post<{ updated: number }>('/api/investments/refresh'),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['positions'] })
      queryClient.invalidateQueries({ queryKey: ['summary'] })
      queryClient.invalidateQueries({ queryKey: ['networth-history'] })
    },
  })

  // Live mode: refresh prices every minute while this page is open.
  useEffect(() => {
    const id = setInterval(() => refresh.mutate(), REFRESH_MS)
    return () => clearInterval(id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const rows = positions.data ?? []
  const totalValue = rows.reduce((acc, p) => acc + (p.value ?? 0), 0)
  // Positions without a known purchase price cannot have a gain, so leave them out of it.
  const withGain = rows.filter((p) => p.pnl != null && p.cost != null)
  const cost = withGain.reduce((acc, p) => acc + p.cost!, 0)
  const gain = withGain.reduce((acc, p) => acc + p.pnl!, 0)

  const lastUpdate = rows
    .map((p) => p.last_price_at)
    .filter(Boolean)
    .sort()
    .at(-1)

  return (
    <div>
      <PageHeader title="Investments">
        <button
          className="btn btn-plain"
          disabled={refresh.isPending}
          onClick={() => refresh.mutate()}
        >
          <RefreshCw
            size={17}
            aria-hidden="true"
            className={refresh.isPending ? 'motion-safe:animate-spin' : ''}
          />
          Update prices
        </button>
      </PageHeader>

      <Money
        value={positions.data && totalValue}
        className="block text-5xl leading-tight font-semibold tracking-tight"
      />
      {cost > 0 && (
        <p className="mt-1">
          <span className={gain >= 0 ? 'text-gain' : 'text-loss'}>
            {eurSigned(gain)} ({percent((gain / cost) * 100)})
          </span>
          <span className="text-muted"> on {eur(cost)} invested</span>
        </p>
      )}
      {lastUpdate && (
        <p className="mt-1 text-sm text-muted">
          Prices from{' '}
          {new Date(lastUpdate + 'Z').toLocaleString('en-GB', {
            day: 'numeric',
            month: 'short',
            hour: '2-digit',
            minute: '2-digit',
          })}
        </p>
      )}
      <ErrorText error={positions.error ?? refresh.error} />

      {rows.length > 0 ? (
        <div className="mt-10 grid grid-cols-1 gap-12 lg:grid-cols-2 lg:gap-16">
          <section>
            <h2 className="mb-2">Holdings</h2>
            {rows.map((p) => (
              <Holding key={p.id} position={p} />
            ))}
          </section>
          {totalValue > 0 && (
            <section>
              <h2 className="mb-5">Share of your portfolio</h2>
              <BarList
                rows={rows
                  .filter((p) => p.value != null)
                  .sort((a, b) => b.value! - a.value!)
                  .map((p) => ({
                    key: String(p.id),
                    label: p.name,
                    value: p.value!,
                    note: `${((p.value! / totalValue) * 100).toLocaleString('it-IT', { maximumFractionDigits: 1 })}%`,
                  }))}
              />
            </section>
          )}
        </div>
      ) : (
        positions.data && (
          <p className="mt-10 border-y border-line py-10 text-muted">
            No shares or funds yet. Connect Scalable Capital or Trade Republic under Accounts to see them here. Savings accounts are listed under Accounts.
          </p>
        )
      )}
    </div>
  )
}

const percent = (value: number) =>
  `${value > 0 ? '+' : ''}${value.toLocaleString('it-IT', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).replace('-', '−')}%`

function Holding({ position: p }: { position: PositionRow }) {
  const details = [
    ['Quantity', p.quantity.toLocaleString('it-IT', { maximumFractionDigits: 6 })],
    ['Average price paid', eur(p.avg_cost)],
    ['Price now', p.last_price != null ? eur(p.last_price) : 'Not available, valued at what you paid'],
    ['Account', p.account],
    ['ISIN', p.isin],
    ['Ticker', p.ticker ?? 'Not found'],
  ]
  return (
    <details className="group border-b border-line">
      <summary className="flex min-h-16 list-none items-center gap-3 py-2 [&::-webkit-details-marker]:hidden">
        <span className="min-w-0 flex-1 truncate font-medium">{p.name}</span>
        <span className="shrink-0 text-right">
          <span className="block font-semibold">{eur(p.value)}</span>
          {p.pnl != null && (
            <span className={`block text-sm ${p.pnl >= 0 ? 'text-gain' : 'text-loss'}`}>
              {eurSigned(p.pnl)}
              {p.pnl_pct != null && ` (${percent(p.pnl_pct)})`}
            </span>
          )}
        </span>
        <ChevronDown
          size={18}
          aria-hidden="true"
          className="shrink-0 text-muted group-open:rotate-180"
        />
      </summary>
      <dl className="pb-4 text-sm">
        {details.map(([label, value]) => (
          <div key={label} className="flex justify-between gap-4 py-1.5">
            <dt className="text-muted">{label}</dt>
            <dd className="text-right">{value}</dd>
          </div>
        ))}
      </dl>
    </details>
  )
}
