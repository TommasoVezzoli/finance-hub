import { useEffect } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from 'recharts'
import { eur, get, post, type PositionRow } from '../api'

const PIE_COLORS = ['#6366f1', '#f59e0b', '#10b981', '#ef4444', '#8b5cf6', '#06b6d4', '#f97316']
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
  const totalCost = rows.reduce((acc, p) => acc + (p.cost ?? 0), 0)
  const totalPnl = totalValue - totalCost
  const allocation = rows
    .filter((p) => p.value != null)
    .map((p) => ({ name: p.name, value: p.value! }))

  const lastUpdate = rows
    .map((p) => p.last_price_at)
    .filter(Boolean)
    .sort()
    .at(-1)

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">Investments</h1>
        <div className="flex items-center gap-3 text-sm">
          {lastUpdate && (
            <span className="text-slate-400">
              prices as of {new Date(lastUpdate + 'Z').toLocaleTimeString()}
            </span>
          )}
          <button
            className="rounded-lg bg-indigo-600 px-3 py-2 font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
            disabled={refresh.isPending}
            onClick={() => refresh.mutate()}
          >
            {refresh.isPending ? 'Refreshing…' : '↻ Refresh prices'}
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <div className="rounded-xl bg-white p-5 shadow-sm">
          <div className="text-sm text-slate-500">Portfolio value</div>
          <div className="mt-1 text-2xl font-semibold">{eur(totalValue)}</div>
        </div>
        <div className="rounded-xl bg-white p-5 shadow-sm">
          <div className="text-sm text-slate-500">Invested</div>
          <div className="mt-1 text-2xl font-semibold">{eur(totalCost)}</div>
        </div>
        <div className="rounded-xl bg-white p-5 shadow-sm">
          <div className="text-sm text-slate-500">Unrealized P/L</div>
          <div
            className={`mt-1 text-2xl font-semibold ${totalPnl >= 0 ? 'text-emerald-600' : 'text-red-600'}`}
          >
            {eur(totalPnl)}{' '}
            {totalCost > 0 && (
              <span className="text-base">({((totalPnl / totalCost) * 100).toFixed(2)}%)</span>
            )}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
        <div className="overflow-hidden rounded-xl bg-white shadow-sm xl:col-span-2">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3">Instrument</th>
                <th className="px-4 py-3 text-right">Qty</th>
                <th className="px-4 py-3 text-right">Avg cost</th>
                <th className="px-4 py-3 text-right">Price</th>
                <th className="px-4 py-3 text-right">Value</th>
                <th className="px-4 py-3 text-right">P/L</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((p) => (
                <tr key={p.id}>
                  <td className="px-4 py-3">
                    <div className="font-medium">{p.name}</div>
                    <div className="text-xs text-slate-400">
                      {p.isin}
                      {p.ticker ? ` · ${p.ticker}` : ' · no ticker mapped'}
                    </div>
                  </td>
                  <td className="px-4 py-3 text-right">{p.quantity}</td>
                  <td className="px-4 py-3 text-right">{eur(p.avg_cost)}</td>
                  <td className="px-4 py-3 text-right">
                    {p.last_price != null ? (
                      eur(p.last_price)
                    ) : p.value != null ? (
                      <span className="text-xs text-slate-400" title="No market price — valued at average cost">
                        at cost
                      </span>
                    ) : (
                      '—'
                    )}
                  </td>
                  <td className="px-4 py-3 text-right font-medium">{eur(p.value)}</td>
                  <td
                    className={`px-4 py-3 text-right font-medium ${
                      p.pnl == null ? '' : p.pnl >= 0 ? 'text-emerald-600' : 'text-red-600'
                    }`}
                  >
                    {eur(p.pnl)}
                    {p.pnl_pct != null && (
                      <div className="text-xs font-normal">{p.pnl_pct.toFixed(2)}%</div>
                    )}
                  </td>
                </tr>
              ))}
              {rows.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-12 text-center text-slate-400">
                    No positions yet. Connect Trade Republic from the Accounts page (or import a
                    portfolio CSV).
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        <div className="rounded-xl bg-white p-5 shadow-sm">
          <h2 className="mb-3 font-semibold">Allocation</h2>
          {allocation.length > 0 ? (
            <>
              <ResponsiveContainer width="100%" height={220}>
                <PieChart>
                  <Pie data={allocation} dataKey="value" nameKey="name" innerRadius={50} outerRadius={85}>
                    {allocation.map((_, i) => (
                      <Cell key={i} fill={PIE_COLORS[i % PIE_COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip formatter={(v) => eur(Number(v))} />
                </PieChart>
              </ResponsiveContainer>
              <ul className="mt-2 space-y-1 text-sm">
                {allocation.map((a, i) => (
                  <li key={a.name} className="flex justify-between">
                    <span className="truncate pr-2">
                      <span
                        className="mr-2 inline-block h-2.5 w-2.5 rounded-full"
                        style={{ background: PIE_COLORS[i % PIE_COLORS.length] }}
                      />
                      {a.name}
                    </span>
                    <span>{totalValue > 0 ? ((a.value / totalValue) * 100).toFixed(1) : 0}%</span>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p className="py-16 text-center text-sm text-slate-400">No priced positions yet.</p>
          )}
        </div>
      </div>
    </div>
  )
}
