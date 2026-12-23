import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ReferenceDot,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { eur, eurWhole, formatDay } from './api'

const axisTick = { fontSize: 12, fill: 'var(--color-muted)' }

function monthLabel(month: string, year = false) {
  return new Date(`${month}-15T12:00:00`).toLocaleDateString('en-GB', {
    month: 'short',
    year: year ? 'numeric' : undefined,
  })
}

function TooltipBox({
  title,
  rows,
}: {
  title: string
  rows: { label: string; value: number; color?: string }[]
}) {
  return (
    <div className="rounded-lg bg-raised px-3 py-2 text-sm">
      <div className="text-muted">{title}</div>
      {rows.map((r) => (
        <div key={r.label} className="flex items-center justify-between gap-4">
          <span className="flex items-center gap-2">
            {r.color && <span className="size-2 rounded-full" style={{ background: r.color }} />}
            {r.label}
          </span>
          <span className="font-semibold">{eur(r.value)}</span>
        </div>
      ))}
    </div>
  )
}

export interface NetWorthPoint {
  date: string
  net_worth: number
}

export function NetWorthChart({ points }: { points: NetWorthPoint[] }) {
  // Real time on the x axis: snapshots are missing on days without a sync.
  const data = points.map((p) => ({ ...p, time: Date.parse(p.date) }))
  const last = data[data.length - 1]
  const values = data.map((p) => p.net_worth)
  const low = Math.min(...values)
  const high = Math.max(...values)
  const margin = (high - low) * 0.08 || Math.abs(high) * 0.05 || 1

  return (
    <figure
      aria-label={`Net worth from ${formatDay(data[0].date)} to ${formatDay(last.date)}: lowest ${eur(low)}, highest ${eur(high)}, now ${eur(last.net_worth)}`}
    >
      <ResponsiveContainer width="100%" height={220}>
        <AreaChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 8 }}>
          <XAxis dataKey="time" type="number" scale="time" domain={['dataMin', 'dataMax']} hide />
          <YAxis domain={[low - margin, high + margin]} hide />
          <Tooltip
            cursor={{ stroke: 'var(--color-edge)', strokeWidth: 1 }}
            content={({ active, payload }) => {
              const point = payload?.[0]?.payload as NetWorthPoint | undefined
              if (!active || !point) return null
              return (
                <TooltipBox
                  title={formatDay(point.date)}
                  rows={[{ label: 'Net worth', value: point.net_worth }]}
                />
              )
            }}
          />
          <Area
            type="linear"
            dataKey="net_worth"
            baseValue="dataMin"
            stroke="var(--color-ink)"
            strokeWidth={2}
            strokeLinejoin="round"
            strokeLinecap="round"
            fill="none"
            isAnimationActive={false}
            activeDot={{ r: 5, fill: 'var(--color-ink)', stroke: 'var(--color-ground)', strokeWidth: 2 }}
          />
          <ReferenceDot
            x={last.time}
            y={last.net_worth}
            r={5}
            fill="var(--color-gain)"
            stroke="var(--color-ground)"
            strokeWidth={2}
          />
        </AreaChart>
      </ResponsiveContainer>
      {/* The line has no axis and does not start at zero, so say what it spans. */}
      <figcaption className="mt-2 flex flex-wrap justify-between gap-x-4 text-sm text-muted">
        <span>{formatDay(data[0].date)}</span>
        <span>
          Low {eurWhole(low)}, high {eurWhole(high)}
        </span>
        <span>{formatDay(last.date)}</span>
      </figcaption>
    </figure>
  )
}

export interface MonthPoint {
  month: string
  income: number
  expenses: number
}

const SERIES = [
  { key: 'income', label: 'In', color: 'var(--color-in)' },
  { key: 'expenses', label: 'Out', color: 'var(--color-out)' },
] as const

export function CashflowChart({ months }: { months: MonthPoint[] }) {
  return (
    <div>
      <ul className="mb-3 flex gap-4 text-sm">
        {SERIES.map((s) => (
          <li key={s.key} className="flex items-center gap-2">
            <span className="size-2.5 rounded-full" style={{ background: s.color }} />
            {s.label}
          </li>
        ))}
      </ul>
      <ResponsiveContainer width="100%" height={220}>
        <BarChart data={months} barGap={2} margin={{ top: 4, right: 0, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} stroke="var(--color-line)" />
          <XAxis
            dataKey="month"
            tick={axisTick}
            tickLine={false}
            axisLine={{ stroke: 'var(--color-line)' }}
            tickFormatter={(m: string) => monthLabel(m)}
          />
          <YAxis
            tick={axisTick}
            tickLine={false}
            axisLine={false}
            width={64}
            tickCount={4}
            tickFormatter={(v: number) => eurWhole(v)}
          />
          <Tooltip
            cursor={{ fill: 'var(--color-panel)' }}
            content={({ active, payload }) => {
              const point = payload?.[0]?.payload as MonthPoint | undefined
              if (!active || !point) return null
              return (
                <TooltipBox
                  title={monthLabel(point.month, true)}
                  rows={[
                    ...SERIES.map((s) => ({ label: s.label, value: point[s.key], color: s.color })),
                    { label: 'Left over', value: point.income - point.expenses },
                  ]}
                />
              )
            }}
          />
          {SERIES.map((s) => (
            <Bar
              key={s.key}
              dataKey={s.key}
              fill={s.color}
              maxBarSize={20}
              radius={[4, 4, 0, 0]}
              isAnimationActive={false}
            />
          ))}
        </BarChart>
      </ResponsiveContainer>
      <details className="mt-3">
        <summary className="inline-flex min-h-9 items-center text-sm text-muted hover:text-ink">
          Show as table
        </summary>
        <table className="mt-2 w-full text-sm">
          <thead className="text-muted">
            <tr className="border-b border-line">
              <th className="py-2 text-left font-medium">Month</th>
              <th className="py-2 text-right font-medium">In</th>
              <th className="py-2 text-right font-medium">Out</th>
              <th className="py-2 text-right font-medium">Left over</th>
            </tr>
          </thead>
          <tbody>
            {[...months].reverse().map((m) => (
              <tr key={m.month} className="border-b border-line">
                <td className="py-2">{monthLabel(m.month, true)}</td>
                <td className="py-2 text-right">{eurWhole(m.income)}</td>
                <td className="py-2 text-right">{eurWhole(m.expenses)}</td>
                <td className="py-2 text-right">{eurWhole(m.income - m.expenses)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  )
}
