import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  eur,
  get,
  patch,
  post,
  type Account,
  type Category,
  type Transaction,
} from '../api'

const PAGE_SIZE = 50

type CountsAs = 'counted' | 'transfer' | 'excluded'

const COUNTS_AS_CHANGES: Record<CountsAs, Partial<Transaction>> = {
  counted: { is_internal_transfer: false, excluded_from_analytics: false },
  transfer: { is_internal_transfer: true, excluded_from_analytics: false },
  excluded: { excluded_from_analytics: true },
}

export default function Transactions() {
  const queryClient = useQueryClient()
  const [page, setPage] = useState(0)
  const [search, setSearch] = useState('')
  const [accountId, setAccountId] = useState('')
  const [onlyUncategorized, setOnlyUncategorized] = useState(false)
  const [onlyNotCounted, setOnlyNotCounted] = useState(false)
  const [ruleFor, setRuleFor] = useState<Transaction | null>(null)

  const accounts = useQuery({ queryKey: ['accounts'], queryFn: () => get<Account[]>('/api/accounts') })
  const categories = useQuery({ queryKey: ['categories'], queryFn: () => get<Category[]>('/api/categories') })

  const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(page * PAGE_SIZE) })
  if (search) params.set('search', search)
  if (accountId) params.set('account_id', accountId)
  if (onlyUncategorized) params.set('uncategorized', 'true')
  if (onlyNotCounted) params.set('not_counted', 'true')

  const txs = useQuery({
    queryKey: ['transactions', page, search, accountId, onlyUncategorized, onlyNotCounted],
    queryFn: () => get<{ items: Transaction[]; total: number }>(`/api/transactions?${params}`),
  })

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ['transactions'] })
    queryClient.invalidateQueries({ queryKey: ['spending'] })
    queryClient.invalidateQueries({ queryKey: ['monthly'] })
  }

  const update = useMutation({
    mutationFn: ({ id, changes }: { id: number; changes: Partial<Transaction> }) =>
      patch(`/api/transactions/${id}`, changes),
    onSuccess: invalidate,
    onError: (error) => alert(error.message),
  })

  const createRule = useMutation({
    mutationFn: (payload: { category_id: number; pattern: string; outgoing_only?: boolean }) =>
      post('/api/rules', payload),
    onSuccess: () => {
      setRuleFor(null)
      invalidate()
    },
  })

  // Labelling a payment for the first time offers to cover the whole merchant.
  // Outgoing only: on incoming money the counterparty may be you, not the sender.
  const chooseCategory = (tx: Transaction, categoryId: number | null) => {
    update.mutate({ id: tx.id, changes: { category_id: categoryId } })
    const merchant = tx.counterparty?.trim()
    if (!categoryId || tx.category_id !== null || !merchant || Number(tx.amount) >= 0) return
    const category = categories.data?.find((c) => c.id === categoryId)?.name
    if (confirm(`Also use "${category}" for other uncategorized and future payments to ${merchant}?`)) {
      createRule.mutate(
        { category_id: categoryId, pattern: merchant, outgoing_only: true },
        { onError: (error) => alert(error.message) },
      )
    }
  }

  // Transfer categories (Internal Transfer, Investments) are never counted either.
  const inTransferCategory = (tx: Transaction) =>
    categories.data?.find((c) => c.id === tx.category_id)?.kind === 'transfer'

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

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold">Transactions</h1>

      <div className="flex flex-wrap items-center gap-3">
        <input
          className="w-64 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          placeholder="Search description / counterparty…"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value)
            setPage(0)
          }}
        />
        <select
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          value={accountId}
          onChange={(e) => {
            setAccountId(e.target.value)
            setPage(0)
          }}
        >
          <option value="">All accounts</option>
          {accounts.data?.filter((a) => a.kind !== 'asset').map((a) => (
            <option key={a.id} value={a.id}>
              {a.name}
            </option>
          ))}
        </select>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={onlyUncategorized}
            onChange={(e) => {
              setOnlyUncategorized(e.target.checked)
              setPage(0)
            }}
          />
          Uncategorized only
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={onlyNotCounted}
            onChange={(e) => {
              setOnlyNotCounted(e.target.checked)
              setPage(0)
            }}
          />
          Not counted only
        </label>
        <span className="ml-auto text-sm text-slate-500">{total} transactions</span>
      </div>

      <div className="overflow-x-auto rounded-xl bg-white shadow-sm">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
            <tr>
              <th className="px-3 py-3">Date</th>
              <th className="px-3 py-3">Description</th>
              <th className="px-3 py-3">Category</th>
              <th className="px-3 py-3">Analytics</th>
              <th className="px-3 py-3 text-right">Amount</th>
              <th className="px-3 py-3" />
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {txs.data?.items.map((t) => (
              <tr key={t.id} className={countsAs(t) === 'counted' ? '' : 'bg-slate-50 text-slate-500'}>
                <td className="whitespace-nowrap px-3 py-2">{t.booking_date}</td>
                <td className="w-full max-w-0 px-3 py-2">
                  <div className="truncate" title={t.description}>{t.description}</div>
                  <div className="truncate text-xs text-slate-500">{accountName(t.account_id)}</div>
                </td>
                <td className="px-3 py-2">
                  <select
                    className="rounded border border-transparent bg-transparent py-1 text-sm hover:border-slate-300"
                    value={t.category_id ?? ''}
                    onChange={(e) =>
                      chooseCategory(t, e.target.value ? Number(e.target.value) : null)
                    }
                  >
                    <option value="">—</option>
                    {categories.data?.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.icon} {c.name}
                      </option>
                    ))}
                  </select>
                </td>
                <td className="px-3 py-2">
                  <select
                    aria-label={`Count ${t.description} in analytics`}
                    className="rounded border border-transparent bg-transparent py-1 text-sm hover:border-slate-300"
                    value={countsAs(t)}
                    onChange={(e) => setCountsAs(t, e.target.value as CountsAs)}
                  >
                    <option value="counted">Counted</option>
                    <option value="transfer">Own transfer</option>
                    <option value="excluded">Excluded</option>
                  </select>
                </td>
                <td
                  className={`whitespace-nowrap px-3 py-2 text-right font-medium ${
                    Number(t.amount) > 0 && countsAs(t) === 'counted' ? 'text-emerald-600' : ''
                  }`}
                >
                  {eur(Number(t.amount))}
                </td>
                <td className="whitespace-nowrap px-2 py-2">
                  <button
                    className="rounded px-2 py-1 text-xs text-indigo-600 hover:bg-indigo-50"
                    title="Create a rule from this transaction"
                    onClick={() => setRuleFor(t)}
                  >
                    + rule
                  </button>
                </td>
              </tr>
            ))}
            {txs.data?.items.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-10 text-center text-slate-400">
                  No transactions match.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="flex items-center justify-end gap-2 text-sm">
        <button
          className="rounded-lg border border-slate-300 px-3 py-1 disabled:opacity-40"
          disabled={page === 0}
          onClick={() => setPage(page - 1)}
        >
          Previous
        </button>
        <span>
          Page {page + 1} / {lastPage + 1}
        </span>
        <button
          className="rounded-lg border border-slate-300 px-3 py-1 disabled:opacity-40"
          disabled={page >= lastPage}
          onClick={() => setPage(page + 1)}
        >
          Next
        </button>
      </div>

      {ruleFor && (
        <RuleDialog
          tx={ruleFor}
          categories={categories.data ?? []}
          onClose={() => setRuleFor(null)}
          onSave={(category_id, pattern) => createRule.mutate({ category_id, pattern })}
          error={createRule.isError ? (createRule.error as Error).message : null}
        />
      )}
    </div>
  )
}

function RuleDialog({
  tx,
  categories,
  onClose,
  onSave,
  error,
}: {
  tx: Transaction
  categories: Category[]
  onClose: () => void
  onSave: (categoryId: number, pattern: string) => void
  error: string | null
}) {
  const [pattern, setPattern] = useState(tx.counterparty || tx.description.slice(0, 30))
  const [categoryId, setCategoryId] = useState(tx.category_id ?? categories[0]?.id)

  return (
    <div className="fixed inset-0 z-10 flex items-center justify-center bg-black/40" onClick={onClose}>
      <div className="w-96 rounded-xl bg-white p-6 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <h3 className="mb-4 font-semibold">Create categorization rule</h3>
        <label className="mb-1 block text-xs text-slate-500">When description contains</label>
        <input
          className="mb-3 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          value={pattern}
          onChange={(e) => setPattern(e.target.value)}
        />
        <label className="mb-1 block text-xs text-slate-500">Assign category</label>
        <select
          className="mb-4 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          value={categoryId}
          onChange={(e) => setCategoryId(Number(e.target.value))}
        >
          {categories.map((c) => (
            <option key={c.id} value={c.id}>
              {c.icon} {c.name}
            </option>
          ))}
        </select>
        {error && <p className="mb-3 text-sm text-red-600">{error}</p>}
        <div className="flex justify-end gap-2">
          <button className="rounded-lg px-3 py-2 text-sm hover:bg-slate-100" onClick={onClose}>
            Cancel
          </button>
          <button
            className="rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700"
            disabled={!pattern.trim() || !categoryId}
            onClick={() => onSave(categoryId!, pattern.trim())}
          >
            Save & apply
          </button>
        </div>
      </div>
    </div>
  )
}
