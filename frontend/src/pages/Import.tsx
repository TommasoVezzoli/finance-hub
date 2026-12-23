import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { eur, formatDay, get, postForm, type Account } from '../api'
import { ErrorText, Field, PageHeader } from '../ui'

interface Preview {
  header: string[]
  row_count: number
  parsed_count: number
  sample: {
    booking_date: string
    amount: number
    currency: string
    description: string
    counterparty: string | null
  }[]
}

interface CommitResult {
  parsed: number
  imported: number
  skipped_duplicates: number
}

const PRESET_LABELS: Record<string, string> = {
  paypal: 'PayPal (activity export)',
  hype: 'Hype (lista movimenti)',
  trade_republic: 'Trade Republic (transactions export)',
  generic: 'Any other bank (finds the columns itself)',
}

export default function ImportPage() {
  const queryClient = useQueryClient()
  const [file, setFile] = useState<File | null>(null)
  const [preset, setPreset] = useState('generic')
  const [accountId, setAccountId] = useState('')
  const [result, setResult] = useState<CommitResult | null>(null)

  const accounts = useQuery({ queryKey: ['accounts'], queryFn: () => get<Account[]>('/api/accounts') })

  const buildForm = () => {
    const form = new FormData()
    form.append('file', file!)
    form.append('preset', preset)
    return form
  }

  const preview = useMutation({
    mutationFn: () => postForm<Preview>('/api/import/preview', buildForm()),
    onSuccess: () => setResult(null),
  })

  const commit = useMutation({
    mutationFn: () => {
      const form = buildForm()
      form.append('account_id', accountId)
      return postForm<CommitResult>('/api/import/commit', form)
    },
    onSuccess: (r) => {
      setResult(r)
      queryClient.invalidateQueries()
    },
  })

  const onFileChange = (f: File | null) => {
    setFile(f)
    setResult(null)
    preview.reset()
  }

  return (
    <div className="max-w-2xl">
      <PageHeader title="Import a file" />
      <p className="mb-6 text-muted">
        Use a CSV export from PayPal, Hype, Trade Republic or your bank. You can import the same
        file twice: transactions you already have are skipped.
      </p>

      <div className="space-y-4">
        <Field label="File" htmlFor="import-file">
          <input
            id="import-file"
            type="file"
            accept=".csv,.tsv,.txt"
            className="w-full text-sm text-muted file:mr-4 file:h-11 file:cursor-pointer file:rounded-lg file:border-0 file:bg-raised file:px-4 file:font-semibold file:text-ink"
            onChange={(e) => onFileChange(e.target.files?.[0] ?? null)}
          />
        </Field>
        <div className="grid gap-4 md:grid-cols-2">
          <Field label="Where the file is from" htmlFor="import-preset">
            <select
              id="import-preset"
              className="field"
              value={preset}
              onChange={(e) => {
                setPreset(e.target.value)
                preview.reset()
              }}
            >
              {Object.entries(PRESET_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Add to account" htmlFor="import-account">
            <select
              id="import-account"
              className="field"
              value={accountId}
              onChange={(e) => setAccountId(e.target.value)}
            >
              <option value="">Choose an account</option>
              {accounts.data
                ?.filter((a) => a.kind !== 'asset')
                .map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
            </select>
          </Field>
        </div>
        <div className="flex gap-2">
          <button
            className="btn btn-plain flex-1 md:flex-none"
            disabled={!file || preview.isPending}
            onClick={() => preview.mutate()}
          >
            Preview
          </button>
          <button
            className="btn btn-primary flex-1 md:flex-none"
            disabled={!file || !accountId || commit.isPending}
            onClick={() => commit.mutate()}
          >
            {commit.isPending ? 'Importing…' : 'Import'}
          </button>
        </div>
        <ErrorText error={preview.error ?? commit.error} />
        {result && (
          <p role="status" className="text-gain">
            Imported {result.imported} of {result.parsed} transactions.
            {result.skipped_duplicates > 0 &&
              ` You already had ${result.skipped_duplicates}, so they were skipped.`}
          </p>
        )}
      </div>

      {preview.data && (
        <section className="mt-10">
          <h2>Preview</h2>
          <p className="mb-2 text-sm text-muted">
            {preview.data.parsed_count} of {preview.data.row_count} rows can be read. These are the
            first {preview.data.sample.length}.
          </p>
          <ul>
            {preview.data.sample.map((row, i) => (
              <li key={i} className="row">
                <div className="min-w-0 flex-1">
                  <div className="truncate">{row.counterparty || row.description}</div>
                  <div className="truncate text-sm text-muted">
                    {formatDay(row.booking_date)}
                    {row.counterparty && `, ${row.description}`}
                  </div>
                </div>
                <span className={`shrink-0 font-medium ${row.amount > 0 ? 'text-gain' : ''}`}>
                  {eur(row.amount)}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}
