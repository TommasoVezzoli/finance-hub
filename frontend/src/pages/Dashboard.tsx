import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { eur, get, KIND_LABELS, type Summary } from '../api'

const PIE_COLORS = [
  '#6366f1', '#f59e0b', '#10b981', '#ef4444', '#8b5cf6',
  '#06b6d4', '#f97316', '#84cc16', '#ec4899', '#64748b',
]

function currentMonth() {
  return new Date().toISOString().slice(0, 7)
}

function shiftMonth(month: string, delta: number) {
  const [y, m] = month.split('-').map(Number)
  const d = new Date(y, m - 1 + delta, 1)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

function StatCard({
  label,
  value,
  accent,
  note,
}: {
  label: string
  value: number
  accent: string
  note?: string
}) {
  return (
    <div className="rounded-xl bg-white p-5 shadow-sm">
      <div className="text-sm text-slate-500">{label}</div>
      <div className={`mt-1 text-2xl font-semibold ${accent}`}>{eur(value)}</div>
      {note && <div className="mt-1 text-xs text-slate-500">{note}</div>}
    </div>
  )
}

export default function Dashboard() {
  const [month, setMonth] = useState(currentMonth())

  const summary = useQuery({ queryKey: ['summary'], queryFn: () => get<Summary>('/api/dashboard/summary') })
  const history = useQuery({
    queryKey: ['networth-history'],
    queryFn: () => get<{ date: string; net_worth: number }[]>('/api/dashboard/networth-history'),
  })
  const spending = useQuery({
    queryKey: ['spending', month],
    queryFn: () =>
      get<{ category: string; icon: string; total: number; count: number }[]>(
        `/api/dashboard/spending?month=${month}`,
      ),
  })
  const monthly = useQuery({
    queryKey: ['monthly'],
    queryFn: () => get<{ month: string; income: number; expenses: number }[]>('/api/dashboard/monthly'),
  })

  const s = summary.data

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">Dashboard</h1>

      {summary.isError && (
        <div className="rounded-lg bg-red-50 p-4 text-sm text-red-700">
          Could not reach the backend: {(summary.error as Error).message}
        </div>
      )}

      <div className="grid grid-cols-2 gap-4 xl:grid-cols-5">
        <div className="col-span-2 xl:col-span-1">
          <StatCard
            label="Net worth"
            value={s?.net_worth ?? 0}
            accent="text-slate-900"
            note={s && `${eur(s.liquid)} without belongings and debts`}
          />
        </div>
        <StatCard label="Cash" value={s?.cash ?? 0} accent="text-emerald-600" />
        <StatCard label="Investments" value={s?.investments ?? 0} accent="text-indigo-600" />
        <StatCard label="Belongings" value={s?.belongings ?? 0} accent="text-amber-600" />
        <StatCard label="Debts" value={s?.debts ? -s.debts : 0} accent="text-red-600" />
      </div>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
        <div className="rounded-xl bg-white p-5 shadow-sm xl:col-span-2">
          <h2 className="mb-3 font-semibold">Net worth over time</h2>
          {history.data && history.data.length > 1 ? (
            <ResponsiveContainer width="100%" height={260}>
              <AreaChart data={history.data}>
                <defs>
                  <linearGradient id="nw" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#6366f1" stopOpacity={0.5} />
                    <stop offset="95%" stopColor="#6366f1" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="date" tick={{ fontSize: 12 }} minTickGap={40} />
                <YAxis tick={{ fontSize: 12 }} width={80} tickFormatter={(v) => eur(v)} />
                <Tooltip formatter={(v) => eur(Number(v))} />
                <Area type="monotone" dataKey="net_worth" stroke="#6366f1" fill="url(#nw)" name="Net worth" />
              </AreaChart>
            </ResponsiveContainer>
          ) : (
            <p className="py-16 text-center text-sm text-slate-400">
              History builds up as daily snapshots are taken after each sync.
            </p>
          )}
        </div>

        <div className="rounded-xl bg-white p-5 shadow-sm">
          <h2 className="mb-3 font-semibold">Accounts</h2>
          <ul className="divide-y divide-slate-100 text-sm">
            {s?.accounts.map((a) => (
              <li key={a.id} className="flex items-center justify-between py-2">
                <div>
                  <div className="font-medium">{a.name}</div>
                  <div className="text-xs text-slate-400">
                    {a.provider === 'manual' ? '' : `${a.provider} · `}
                    {KIND_LABELS[a.kind] ?? a.kind}
                  </div>
                </div>
                <div className={a.kind === 'liability' ? 'text-red-600' : ''}>
                  {a.kind === 'liability' ? eur(-a.value) : eur(a.value)}
                </div>
              </li>
            ))}
            {s && s.accounts.length === 0 && (
              <p className="py-8 text-center text-slate-400">
                No accounts yet — add one from the Accounts page.
              </p>
            )}
          </ul>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        <div className="rounded-xl bg-white p-5 shadow-sm">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="font-semibold">Spending by category</h2>
            <div className="flex items-center gap-2 text-sm">
              <button className="rounded px-2 py-1 hover:bg-slate-100" onClick={() => setMonth(shiftMonth(month, -1))}>
                ←
              </button>
              <span className="font-mono">{month}</span>
              <button
                className="rounded px-2 py-1 hover:bg-slate-100 disabled:opacity-30"
                disabled={month >= currentMonth()}
                onClick={() => setMonth(shiftMonth(month, 1))}
              >
                →
              </button>
            </div>
          </div>
          {spending.data && spending.data.length > 0 ? (
            <div className="flex items-center">
              <ResponsiveContainer width="55%" height={240}>
                <PieChart>
                  <Pie data={spending.data} dataKey="total" nameKey="category" innerRadius={55} outerRadius={90}>
                    {spending.data.map((_, i) => (
                      <Cell key={i} fill={PIE_COLORS[i % PIE_COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip formatter={(v) => eur(Number(v))} />
                </PieChart>
              </ResponsiveContainer>
              <ul className="flex-1 space-y-1 text-sm">
                {spending.data.map((c, i) => (
                  <li key={c.category} className="flex justify-between">
                    <span>
                      <span
                        className="mr-2 inline-block h-2.5 w-2.5 rounded-full"
                        style={{ background: PIE_COLORS[i % PIE_COLORS.length] }}
                      />
                      {c.icon} {c.category}
                    </span>
                    <span className="font-medium">{eur(c.total)}</span>
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <p className="py-16 text-center text-sm text-slate-400">No expenses recorded for {month}.</p>
          )}
        </div>

        <div className="rounded-xl bg-white p-5 shadow-sm">
          <h2 className="font-semibold">Income vs expenses</h2>
          <p className="mb-3 text-xs text-slate-500">
            Without transfers between your accounts and transactions you excluded.
          </p>
          {monthly.data && monthly.data.length > 0 ? (
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={monthly.data}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="month" tick={{ fontSize: 12 }} />
                <YAxis tick={{ fontSize: 12 }} width={70} tickFormatter={(v) => eur(v)} />
                <Tooltip formatter={(v) => eur(Number(v))} />
                <Legend />
                <Bar dataKey="income" fill="#10b981" name="Income" radius={[4, 4, 0, 0]} />
                <Bar dataKey="expenses" fill="#ef4444" name="Expenses" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <p className="py-16 text-center text-sm text-slate-400">Import transactions to see cashflow.</p>
          )}
        </div>
      </div>
    </div>
  )
}
