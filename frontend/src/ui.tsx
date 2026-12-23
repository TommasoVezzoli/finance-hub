import { useEffect, useRef, useState, type ReactNode } from 'react'
import {
  ArrowLeftRight,
  Banknote,
  Briefcase,
  ChevronLeft,
  ChevronRight,
  Coins,
  HeartPulse,
  House,
  Lightbulb,
  Plane,
  Receipt,
  Repeat,
  ShoppingBag,
  ShoppingBasket,
  Tag,
  TrainFront,
  TrendingUp,
  Utensils,
  X,
  type LucideIcon,
} from 'lucide-react'
import { eur } from './api'

export function Mark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <path
        d="M4 23l7-6 5 3 9-10"
        fill="none"
        stroke="var(--color-ink)"
        strokeWidth="2.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="26" cy="9" r="3.5" fill="var(--color-gain)" />
    </svg>
  )
}

/** An amount with quieter cents, so the part that matters reads first. */
export function Money({ value, className = '' }: { value: number | undefined; className?: string }) {
  if (value === undefined) return <span className={`text-muted ${className}`}>—</span>
  const [whole, cents] = eur(value).split(',')
  return (
    <span className={`whitespace-nowrap ${className}`}>
      {whole}
      <span className="text-[0.6em] tracking-normal text-muted">,{cents}</span>
    </span>
  )
}

export function PageHeader({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <header className="mb-6 flex min-h-11 flex-wrap items-center justify-between gap-3">
      <h1>{title}</h1>
      {children && <div className="flex items-center gap-2">{children}</div>}
    </header>
  )
}

export function ErrorText({ error }: { error: Error | null }) {
  if (!error) return null
  return (
    <p role="alert" className="text-sm text-loss">
      {error.message}
    </p>
  )
}

export function Field({
  label,
  htmlFor,
  children,
}: {
  label: string
  htmlFor: string
  children: ReactNode
}) {
  return (
    <div className="min-w-0">
      <label htmlFor={htmlFor} className="mb-1.5 block text-sm text-muted">
        {label}
      </label>
      {children}
    </div>
  )
}

export function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string
  options: { value: T; label: string }[]
  value: T
  onChange: (value: T) => void
}) {
  return (
    <div role="group" aria-label={label} className="flex gap-1">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={o.value === value}
          className={`h-9 rounded-lg px-3 text-sm font-semibold whitespace-nowrap transition-colors ${
            o.value === value ? 'bg-raised text-ink' : 'text-muted hover:text-ink'
          }`}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function Stepper({
  label,
  onPrevious,
  onNext,
  previousDisabled,
  nextDisabled,
  what,
}: {
  label: string
  what: string
  onPrevious: () => void
  onNext: () => void
  previousDisabled?: boolean
  nextDisabled?: boolean
}) {
  const button =
    'flex size-10 items-center justify-center rounded-lg text-muted hover:bg-raised hover:text-ink disabled:pointer-events-none disabled:opacity-30'
  return (
    <div className="flex items-center">
      <button
        type="button"
        aria-label={`Previous ${what}`}
        className={button}
        disabled={previousDisabled}
        onClick={onPrevious}
      >
        <ChevronLeft size={18} />
      </button>
      <span aria-live="polite" className="min-w-20 text-center text-sm">
        {label}
      </span>
      <button
        type="button"
        aria-label={`Next ${what}`}
        className={button}
        disabled={nextDisabled}
        onClick={onNext}
      >
        <ChevronRight size={18} />
      </button>
    </div>
  )
}

/** Modal built on <dialog>: a sheet from the bottom on phones, centred on larger screens. */
export function Dialog({
  title,
  onClose,
  children,
}: {
  title: string
  onClose: () => void
  children: ReactNode
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current
    if (dialog && !dialog.open) dialog.showModal()
  }, [])

  return (
    <dialog
      ref={ref}
      aria-label={title}
      className="m-0 mt-auto max-h-[90dvh] w-full max-w-none overflow-y-auto overscroll-contain rounded-t-2xl bg-panel text-ink backdrop:bg-black/70 md:m-auto md:w-[28rem] md:rounded-2xl"
      onClose={onClose}
      onMouseDown={(e) => {
        if (e.target === ref.current) onClose()
      }}
    >
      <div className="p-5 pb-[max(1.25rem,env(safe-area-inset-bottom))] md:p-6">
      <div className="mb-4 flex items-start justify-between gap-4">
        <h2 className="min-w-0 pt-1.5 text-lg break-words">{title}</h2>
        <button
          type="button"
          aria-label="Close"
          className="-mr-2 flex size-10 shrink-0 items-center justify-center rounded-lg text-muted hover:bg-raised hover:text-ink"
          onClick={onClose}
        >
          <X size={20} />
        </button>
      </div>
      {children}
      </div>
    </dialog>
  )
}

const CATEGORY_ICONS: Record<string, LucideIcon> = {
  Groceries: ShoppingBasket,
  Dining: Utensils,
  Transport: TrainFront,
  Housing: House,
  Utilities: Lightbulb,
  Subscriptions: Repeat,
  Health: HeartPulse,
  Travel: Plane,
  Shopping: ShoppingBag,
  'Cash Withdrawal': Banknote,
  Fees: Receipt,
  Salary: Briefcase,
  'Other Income': Coins,
  'Internal Transfer': ArrowLeftRight,
  Investments: TrendingUp,
}

export function CategoryIcon({ name }: { name: string | undefined }) {
  const Icon = (name && CATEGORY_ICONS[name]) || Tag
  return (
    <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-panel text-muted">
      <Icon size={18} aria-hidden="true" />
    </span>
  )
}

/** Ranked amounts as thin bars: one hue, because the length already says how much. */
export function BarList({
  rows,
}: {
  rows: { key: string; label: string; icon?: string; value: number; note?: string }[]
}) {
  const largest = Math.max(...rows.map((r) => r.value), 0)
  return (
    <ul className="space-y-4">
      {rows.map((r) => (
        <li key={r.key} className="flex items-center gap-3">
          {r.icon !== undefined && <CategoryIcon name={r.icon} />}
          <div className="min-w-0 flex-1">
            <div className="mb-1.5 flex items-baseline justify-between gap-3">
              <span className="truncate">{r.label}</span>
              <span className="shrink-0">
                {r.note && <span className="mr-3 text-sm text-muted">{r.note}</span>}
                {eur(r.value)}
              </span>
            </div>
            <div className="h-1 rounded-full bg-raised">
              <div
                className="h-1 rounded-full bg-out"
                style={{ width: `${largest > 0 ? (r.value / largest) * 100 : 0}%` }}
              />
            </div>
          </div>
        </li>
      ))}
    </ul>
  )
}

/** Delete button that asks once more in place. */
export function DeleteButton({
  label,
  warning,
  pending,
  onDelete,
}: {
  label: string
  warning: string
  pending: boolean
  onDelete: () => void
}) {
  const [asking, setAsking] = useState(false)
  if (!asking) {
    return (
      <button
        type="button"
        className="btn w-full text-loss hover:bg-raised"
        onClick={() => setAsking(true)}
      >
        {label}
      </button>
    )
  }
  return (
    <div role="alert" className="space-y-3 border-t border-line pt-4">
      <p>{warning}</p>
      <div className="flex gap-2">
        <button type="button" className="btn btn-plain flex-1" onClick={() => setAsking(false)}>
          Keep it
        </button>
        <button
          type="button"
          className="btn btn-danger flex-1"
          disabled={pending}
          onClick={onDelete}
        >
          {pending ? 'Deleting…' : 'Delete'}
        </button>
      </div>
    </div>
  )
}
