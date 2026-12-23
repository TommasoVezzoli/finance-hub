import { useState } from 'react'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Search } from 'lucide-react'
import { CategoriesDialog, CategoryDialog } from '../categories'
import {
  eur,
  eurSigned,
  formatDay,
  get,
  patch,
  post,
  type Account,
  type Category,
  type Transaction,
} from '../api'
import {
  CategoryIcon,
  Dialog,
  ErrorText,
  Field,
  PageHeader,
  Segmented,
  Stepper,
} from '../ui'

const PAGE_SIZE = 50
const NEW_CATEGORY = 'new'

type CountsAs = 'counted' | 'transfer' | 'excluded'

const COUNTS_AS_CHANGES: Record<CountsAs, Partial<Transaction>> = {
  counted: { is_internal_transfer: false, excluded_from_analytics: false },
  transfer: { is_internal_transfer: true, excluded_from_analytics: false },
  excluded: { excluded_from_analytics: true },
}

const COUNTS_AS_OPTIONS: { value: CountsAs; label: string }[] = [
  { value: 'counted', label: 'Counted' },
  { value: 'transfer', label: 'Own transfer' },
  { value: 'excluded', label: 'Excluded' },
]

type Show = 'all' | 'uncategorized' | 'not_counted'

const SHOW_OPTIONS: { value: Show; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'uncategorized', label: 'Uncategorized' },
  { value: 'not_counted', label: 'Not counted' },
]

interface MerchantOffer {
  merchant: string
  categoryId: number
  category: string
}

function groupByDay(items: Transaction[]) {
  const days = new Map<string, Transaction[]>()
  for (const tx of items) {
    days.set(tx.booking_date, [...(days.get(tx.booking_date) ?? []), tx])
  }
  return [...days]
}

export default function Transactions() {
  const queryClient = useQueryClient()
  const [page, setPage] = useState(0)
  const [search, setSearch] = useState('')
  const [accountId, setAccountId] = useState('')
  const [show, setShow] = useState<Show>('all')
  const [openTx, setOpenTx] = useState<Transaction | null>(null)
  const [ruleFor, setRuleFor] = useState<Transaction | null>(null)
  const [offer, setOffer] = useState<MerchantOffer | null>(null)
  const [managing, setManaging] = useState(false)
  const [newCategoryFor, setNewCategoryFor] = useState<Transaction | null>(null)

  const accounts = useQuery({ queryKey: ['accounts'], queryFn: () => get<Account[]>('/api/accounts') })
  const categories = useQuery({ queryKey: ['categories'], queryFn: () => get<Category[]>('/api/categories') })

  const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(page * PAGE_SIZE) })
  if (search) params.set('search', search)
  if (accountId) params.set('account_id', accountId)
  if (show !== 'all') params.set(show, 'true')

  const txs = useQuery({
    queryKey: ['transactions', page, search, accountId, show],
    queryFn: () => get<{ items: Transaction[]; total: number }>(`/api/transactions?${params}`),
    placeholderData: keepPreviousData,
  })

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ['transactions'] })
    queryClient.invalidateQueries({ queryKey: ['spending'] })
    queryClient.invalidateQueries({ queryKey: ['monthly'] })
  }

  const update = useMutation({
    mutationFn: ({ id, changes }: { id: number; changes: Partial<Transaction> }) =>
      patch<Transaction>(`/api/transactions/${id}`, changes),
    onSuccess: (saved) => {
      setOpenTx((open) => (open?.id === saved.id ? saved : open))
      invalidate()
    },
  })

  const createRule = useMutation({
    mutationFn: (payload: { category_id: number; pattern: string; outgoing_only?: boolean }) =>
      post('/api/rules', payload),
    onSuccess: () => {
      setRuleFor(null)
      setOffer(null)
      invalidate()
    },
  })

  // Labelling a payment for the first time offers to cover the whole merchant.
  // Outgoing only: on incoming money the counterparty may be you, not the sender.
  const chooseCategory = (tx: Transaction, category: Category | null) => {
    update.mutate({ id: tx.id, changes: { category_id: category?.id ?? null } })
    const merchant = tx.counterparty?.trim()
    if (!category || tx.category_id !== null || !merchant || Number(tx.amount) >= 0) return
    setOpenTx(null)
    createRule.reset()
    setOffer({ merchant, categoryId: category.id, category: category.name })
  }

  // Transfer categories (Internal Transfer, Investments) are never counted either.
  const categoryOf = (tx: Transaction) => categories.data?.find((c) => c.id === tx.category_id)
  const inTransferCategory = (tx: Transaction) => categoryOf(tx)?.kind === 'transfer'

  const countsAs = (tx: Transaction): CountsAs => {
    if (tx.excluded_from_analytics) return 'excluded'
    return tx.is_internal_transfer || inTransferCategory(tx) ? 'transfer' : 'counted'
  }

  const setCountsAs = (tx: Transaction, value: CountsAs) => {
    const changes = { ...COUNTS_AS_CHANGES[value] }
    if (value === 'counted' && inTransferCategory(tx)) changes.category_id = null
    update.mutate({ id: tx.id, changes })
  }

  const accountName = (id: number) => accounts.data?.find((a) => a.id === id)?.name ?? id

  const total = txs.data?.total ?? 0
  const lastPage = Math.max(0, Math.ceil(total / PAGE_SIZE) - 1)

  const categorySelect = (tx: Transaction, className: string, id?: string) => (
    <select
      id={id}
      aria-label={id ? undefined : `Category of ${tx.description}`}
      className={className}
      value={tx.category_id ?? ''}
      onChange={(e) => {
        if (e.target.value === NEW_CATEGORY) {
          setOpenTx(null)
          setNewCategoryFor(tx)
          return
        }
        const id = Number(e.target.value)
        chooseCategory(tx, categories.data?.find((c) => c.id === id) ?? null)
      }}
    >
      <option value="">Uncategorized</option>
      {categories.data?.map((c) => (
        <option key={c.id} value={c.id}>
          {c.name}
        </option>
      ))}
      <option value={NEW_CATEGORY}>New category…</option>
    </select>
  )

  return (
    <div>
      <PageHeader title="Transactions">
        <span className="mr-2 text-sm text-muted">{total.toLocaleString('it-IT')} in total</span>
        <button type="button" className="btn btn-plain" onClick={() => setManaging(true)}>
          Categories
        </button>
      </PageHeader>

      <div className="mb-3 flex flex-col gap-3 md:flex-row">
        <div className="relative flex-1">
          <Search
            size={18}
            aria-hidden="true"
            className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-muted"
          />
          <input
            type="search"
            aria-label="Search transactions"
            className="field pl-10"
            placeholder="Search by shop, person or text"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setPage(0)
            }}
          />
        </div>
        <select
          aria-label="Account"
          className="field md:w-60"
          value={accountId}
          onChange={(e) => {
            setAccountId(e.target.value)
            setPage(0)
          }}
        >
          <option value="">All accounts</option>
          {accounts.data
            ?.filter((a) => a.kind !== 'asset')
            .map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
        </select>
      </div>
      <div className="mb-6 overflow-x-auto">
        <Segmented
          label="Show"
          options={SHOW_OPTIONS}
          value={show}
          onChange={(v) => {
            setShow(v)
            setPage(0)
          }}
        />
      </div>

      <ErrorText error={txs.error ?? (openTx ? null : update.error)} />

      {groupByDay(txs.data?.items ?? []).map(([day, items]) => (
        <section key={day} className="mb-6">
          <h2 className="border-b border-line pb-2 text-sm font-medium text-muted">
            {formatDay(day)}
          </h2>
          <ul>
            {items.map((t) => {
              const counts = countsAs(t)
              const amount = Number(t.amount)
              return (
                <li
                  key={t.id}
                  className="relative flex min-h-16 items-center gap-3 border-b border-line py-2"
                >
                  <CategoryIcon name={categoryOf(t)?.name} icon={categoryOf(t)?.icon} />
                  {/* The button's ::after covers the row, so all of it can be tapped. */}
                  <button
                    type="button"
                    className="min-w-0 flex-1 text-left after:absolute after:inset-0"
                    onClick={() => {
                      update.reset()
                      setOpenTx(t)
                    }}
                  >
                    <span className="block truncate">{t.counterparty || t.description}</span>
                    <span className="block truncate text-sm text-muted">
                      {counts !== 'counted' && (
                        <span className="text-ink">
                          {counts === 'transfer' ? 'Own transfer' : 'Excluded'},{' '}
                        </span>
                      )}
                      <span className="md:hidden">
                        {categoryOf(t)?.name ?? 'Uncategorized'},{' '}
                      </span>
                      {accountName(t.account_id)}
                    </span>
                  </button>
                  {categorySelect(
                    t,
                    'relative z-[1] hidden h-9 w-44 rounded-lg bg-transparent px-2 text-sm text-muted hover:bg-raised hover:text-ink md:block',
                  )}
                  <span
                    className={`shrink-0 text-right font-medium md:w-32 ${
                      counts !== 'counted' ? 'text-muted' : amount > 0 ? 'text-gain' : ''
                    }`}
                  >
                    {eurSigned(amount)}
                  </span>
                </li>
              )
            })}
          </ul>
        </section>
      ))}
      {txs.data?.items.length === 0 && (
        <p className="border-y border-line py-10 text-muted">
          {search || accountId || show !== 'all'
            ? 'Nothing matches these filters.'
            : 'No transactions yet. Connect a bank under Accounts, or import a file.'}
        </p>
      )}

      {lastPage > 0 && (
        <div className="flex justify-center">
          <Stepper
            what="page"
            label={`Page ${page + 1} of ${lastPage + 1}`}
            onPrevious={() => setPage(page - 1)}
            onNext={() => setPage(page + 1)}
            previousDisabled={page === 0}
            nextDisabled={page >= lastPage}
          />
        </div>
      )}

      {openTx && (
        <Dialog
          key={openTx.id}
          title={openTx.counterparty || openTx.description}
          onClose={() => setOpenTx(null)}
        >
          <div className="space-y-5">
            <div>
              <div className="text-3xl font-semibold tracking-tight">
                {eur(Number(openTx.amount))}
              </div>
              <div className="mt-1 text-muted">
                {formatDay(openTx.booking_date)}, {accountName(openTx.account_id)}
              </div>
              {openTx.counterparty && (
                <p className="mt-2 text-sm break-words text-muted">{openTx.description}</p>
              )}
            </div>
            <Field label="Category" htmlFor="tx-category">
              {categorySelect(openTx, 'field', 'tx-category')}
            </Field>
            <div>
              <div className="mb-1.5 text-sm text-muted">In your spending and income</div>
              <Segmented
                label="In your spending and income"
                options={COUNTS_AS_OPTIONS}
                value={countsAs(openTx)}
                onChange={(v) => setCountsAs(openTx, v)}
              />
              <p className="mt-2 text-sm text-muted">
                Choose Excluded for money you lent or got back.
              </p>
            </div>
            <ErrorText error={update.error} />
            <button
              type="button"
              className="btn btn-plain w-full"
              onClick={() => {
                createRule.reset()
                setRuleFor(openTx)
                setOpenTx(null)
              }}
            >
              Make a rule for payments like this
            </button>
          </div>
        </Dialog>
      )}

      {managing && (
        <CategoriesDialog categories={categories.data ?? []} onClose={() => setManaging(false)} />
      )}
      {newCategoryFor && (
        <CategoryDialog
          onClose={() => setNewCategoryFor(null)}
          onSaved={(category) => {
            setNewCategoryFor(null)
            chooseCategory(newCategoryFor, category)
          }}
        />
      )}

      {offer && (
        <Dialog
          title={`Use ${offer.category} for all payments to ${offer.merchant}?`}
          onClose={() => setOffer(null)}
        >
          <p className="mb-5 text-muted">
            This covers future payments and the ones that have no category yet.
          </p>
          <ErrorText error={createRule.error} />
          <div className="mt-3 flex gap-2">
            <button
              type="button"
              className="btn btn-plain flex-1"
              onClick={() => setOffer(null)}
            >
              Only this one
            </button>
            <button
              type="button"
              className="btn btn-primary flex-1"
              disabled={createRule.isPending}
              onClick={() =>
                createRule.mutate({
                  category_id: offer.categoryId,
                  pattern: offer.merchant,
                  outgoing_only: true,
                })
              }
            >
              Use for all
            </button>
          </div>
        </Dialog>
      )}

      {ruleFor && (
        <RuleDialog
          tx={ruleFor}
          categories={categories.data ?? []}
          pending={createRule.isPending}
          onClose={() => setRuleFor(null)}
          onSave={(category_id, pattern) => createRule.mutate({ category_id, pattern })}
          error={createRule.error}
        />
      )}
    </div>
  )
}

function RuleDialog({
  tx,
  categories,
  pending,
  onClose,
  onSave,
  error,
}: {
  tx: Transaction
  categories: Category[]
  pending: boolean
  onClose: () => void
  onSave: (categoryId: number, pattern: string) => void
  error: Error | null
}) {
  const [pattern, setPattern] = useState(tx.counterparty || tx.description.slice(0, 30))
  const [categoryId, setCategoryId] = useState(tx.category_id ?? categories[0]?.id)

  return (
    <Dialog title="Categorize payments like this" onClose={onClose}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault()
          if (categoryId && pattern.trim()) onSave(categoryId, pattern.trim())
        }}
      >
        <Field label="When the text contains" htmlFor="rule-pattern">
          <input
            id="rule-pattern"
            className="field"
            value={pattern}
            onChange={(e) => setPattern(e.target.value)}
          />
        </Field>
        <Field label="Use this category" htmlFor="rule-category">
          <select
            id="rule-category"
            className="field"
            value={categoryId}
            onChange={(e) => setCategoryId(Number(e.target.value))}
          >
            {categories.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </Field>
        <ErrorText error={error} />
        <button
          className="btn btn-primary w-full"
          disabled={!pattern.trim() || !categoryId || pending}
        >
          {pending ? 'Saving…' : 'Save rule'}
        </button>
      </form>
    </Dialog>
  )
}
