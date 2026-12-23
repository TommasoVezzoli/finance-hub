import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { eur, get, postForm, type Account } from '../api'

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
  generic: 'Generic CSV (auto-detect columns)',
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
    <div className="max-w-4xl space-y-6">
      <h1 className="text-2xl font-bold">Import CSV</h1>
      <p className="text-sm text-slate-500">
        Export from PayPal (Activity → Statements), Hype (Lista movimenti), Trade Republic, or any
        bank CSV. Re-importing the same file is safe: duplicates are skipped automatically.
      </p>

      <div className="space-y-4 rounded-xl bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-end gap-4">
          <div>
            <label className="mb-1 block text-xs text-slate-500">File</label>
            <input
              type="file"
              accept=".csv,.tsv,.txt"
              className="text-sm"
              onChange={(e) => onFileChange(e.target.files?.[0] ?? null)}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-500">Format</label>
            <select
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
              value={preset}
              onChange={(e) => setPreset(e.target.value)}
            >
              {Object.entries(PRESET_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-500">Into account</label>
            <select
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
              value={accountId}
              onChange={(e) => setAccountId(e.target.value)}
            >
              <option value="">Choose…</option>
              {accounts.data?.filter((a) => a.kind !== 'asset').map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </select>
          </div>
          <button
            className="rounded-lg border border-indigo-300 px-4 py-2 text-sm font-medium text-indigo-700 hover:bg-indigo-50 disabled:opacity-40"
            disabled={!file || preview.isPending}
            onClick={() => preview.mutate()}
          >
            Preview
          </button>
          <button
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-40"
            disabled={!file || !accountId || commit.isPending}
            onClick={() => commit.mutate()}
          >
            {commit.isPending ? 'Importing…' : 'Import'}
          </button>
        </div>

        {(preview.isError || commit.isError) && (
          <p className="text-sm text-red-600">
            {((preview.error || commit.error) as Error).message}
          </p>
        )}

        {result && (
          <div className="rounded-lg bg-emerald-50 p-4 text-sm text-emerald-800">
            Imported <b>{result.imported}</b> of {result.parsed} parsed transactions
            {result.skipped_duplicates > 0 && <> · {result.skipped_duplicates} duplicates skipped</>}
            .
          </div>
        )}
      </div>

      {preview.data && (
        <div className="space-y-2">
          <div className="text-sm text-slate-600">
            Parsed <b>{preview.data.parsed_count}</b> of {preview.data.row_count} rows. Preview
            (first {preview.data.sample.length}):
          </div>
          <div className="overflow-hidden rounded-xl bg-white shadow-sm">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-2">Date</th>
                  <th className="px-4 py-2">Description</th>
                  <th className="px-4 py-2">Counterparty</th>
                  <th className="px-4 py-2 text-right">Amount</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {preview.data.sample.map((row, i) => (
                  <tr key={i}>
                    <td className="whitespace-nowrap px-4 py-2">{row.booking_date}</td>
                    <td className="max-w-md truncate px-4 py-2">{row.description}</td>
                    <td className="px-4 py-2 text-slate-500">{row.counterparty ?? ''}</td>
                    <td
                      className={`px-4 py-2 text-right font-medium ${
                        row.amount > 0 ? 'text-emerald-600' : ''
                      }`}
                    >
                      {eur(row.amount)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
