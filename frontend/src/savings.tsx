import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { eurSigned, formatDay, get, type Account } from './api'
import { ErrorText, Field } from './ui'

interface SavingsTexts {
  suggestions: { text: string; count: number }[]
  count: number
  examples: { booking_date: string; description: string; amount: string }[]
}

export interface SavingsLink {
  linked_account_id: number
  linked_texts: string
}

/** null: nothing to follow. "incomplete": an account is chosen, but not its transfers. */
export type SavingsChoice = SavingsLink | null | 'incomplete'

/** Choose the transfers on a bank account that go to savings the bank does not share. */
export function FollowTransfers({
  accounts,
  onChange,
}: {
  accounts: Account[]
  onChange: (choice: SavingsChoice) => void
}) {
  const [accountId, setAccountId] = useState('')
  const [chosen, setChosen] = useState<string[]>([])
  const [other, setOther] = useState('')

  const report = (id: string, texts: string[], extra: string) => {
    const all = [...texts, extra.trim()].filter(Boolean).join('\n')
    if (!id) onChange(null)
    else onChange(all ? { linked_account_id: Number(id), linked_texts: all } : 'incomplete')
  }
  const texts = [...chosen, other.trim()].filter(Boolean).join('\n')

  const found = useQuery({
    queryKey: ['savings-texts', accountId, texts],
    queryFn: () =>
      get<SavingsTexts>(
        `/api/accounts/${accountId}/savings-texts?${new URLSearchParams({ texts })}`,
      ),
    enabled: accountId !== '',
    // Keep the list still while typing, but not when switching to another account.
    placeholderData: (previous, query) =>
      query?.queryKey[1] === accountId ? previous : undefined,
  })

  return (
    <div className="space-y-4">
      <Field label="Keep it up to date from the transfers on" htmlFor="savings-account">
        <select
          id="savings-account"
          className="field"
          value={accountId}
          onChange={(e) => {
            setAccountId(e.target.value)
            setChosen([])
            setOther('')
            report(e.target.value, [], '')
          }}
        >
          <option value="">No account, I update it by hand</option>
          {accounts
            .filter((a) => a.kind === 'checking' && a.connection_id !== null)
            .map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
        </select>
      </Field>

      {accountId && (
        <>
          <ErrorText error={found.error} />
          {found.data && found.data.suggestions.length > 0 && (
            <fieldset className="space-y-2">
              <legend className="mb-1.5 text-sm text-muted">
                Which of these are transfers to or from your savings?
              </legend>
              {found.data.suggestions.map((s) => (
                <label key={s.text} className="flex items-start gap-3">
                  <input
                    type="checkbox"
                    className="mt-1 size-4 shrink-0"
                    checked={chosen.includes(s.text)}
                    onChange={(e) => {
                      const next = e.target.checked
                        ? [...chosen, s.text]
                        : chosen.filter((t) => t !== s.text)
                      setChosen(next)
                      report(accountId, next, other)
                    }}
                  />
                  <span className="min-w-0 flex-1 break-words">{s.text}</span>
                  <span className="shrink-0 text-sm text-muted">{s.count}×</span>
                </label>
              ))}
            </fieldset>
          )}
          <Field
            label={
              found.data?.suggestions.length
                ? 'Another text they start with (optional)'
                : 'How do these transfers start under Transactions?'
            }
            htmlFor="savings-text"
          >
            <input
              id="savings-text"
              className="field"
              placeholder="To EUR Savings"
              value={other}
              onChange={(e) => {
                setOther(e.target.value)
                report(accountId, chosen, e.target.value)
              }}
            />
          </Field>
          {texts && found.data && (
            <div aria-live="polite" className="text-sm text-muted">
              <p>
                {found.data.count === 0
                  ? 'No transaction starts with this yet.'
                  : `${found.data.count === 1 ? '1 transaction matches and counts' : `${found.data.count} transactions match and count`} as your own transfers. The latest:`}
              </p>
              <ul className="mt-1">
                {found.data.examples.map((e, i) => (
                  <li key={i} className="flex justify-between gap-3">
                    <span className="min-w-0 truncate">
                      {formatDay(e.booking_date)}, {e.description}
                    </span>
                    <span className="shrink-0">{eurSigned(Number(e.amount))}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <p className="text-sm text-muted">
            Sync the bank first, then enter the balance its app shows now. Interest is not seen, so
            correct the amount from time to time.
          </p>
        </>
      )}
    </div>
  )
}
