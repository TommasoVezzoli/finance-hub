import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError, LOCKED_EVENT, get, post } from './api'

interface AuthStatus {
  protected: boolean
  unlocked: boolean
}

const MIN_LENGTH = 12
const inputClass = 'mb-4 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm'
const buttonClass =
  'w-full rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50'

function useAuthStatus() {
  return useQuery({
    queryKey: ['auth-status'],
    queryFn: () => get<AuthStatus>('/api/auth/status'),
    staleTime: Infinity,
    // Keep looking while the backend is starting up.
    refetchInterval: (query) => (query.state.status === 'error' ? 3000 : false),
  })
}

/** Shows the app only when the backend is reachable and unlocked. */
export default function LockGate({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const status = useAuthStatus()

  useEffect(() => {
    const onLocked = () => {
      // Drop everything already loaded, so no figures stay in memory behind the lock.
      queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== 'auth-status' })
      queryClient.setQueryData<AuthStatus>(['auth-status'], { protected: true, unlocked: false })
    }
    window.addEventListener(LOCKED_EVENT, onLocked)
    return () => window.removeEventListener(LOCKED_EVENT, onLocked)
  }, [queryClient])

  if (status.data?.unlocked) return children
  if (status.data) return <UnlockScreen />
  if (status.isPending) return null

  const outdated = status.error instanceof ApiError && status.error.status === 404
  return (
    <Screen title={outdated ? 'Restart the backend' : 'Waiting for the backend'}>
      <p className="text-sm text-slate-600">
        {outdated
          ? 'It is still running an older version. Press Ctrl+C in its window, then start it again.'
          : 'Finance Hub cannot reach its backend yet. This page continues by itself once it is running.'}
      </p>
    </Screen>
  )
}

function Screen({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-900 p-4">
      <div className="w-96 rounded-xl bg-white p-6 shadow-xl">
        <h1 className="mb-4 text-lg font-semibold">{title}</h1>
        {children}
      </div>
    </main>
  )
}

function UnlockScreen() {
  const queryClient = useQueryClient()
  const [password, setPassword] = useState('')
  const unlock = useMutation({
    mutationFn: () => post('/api/auth/unlock', { password }),
    onSuccess: () =>
      queryClient.setQueryData<AuthStatus>(['auth-status'], { protected: true, unlocked: true }),
  })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (password) unlock.mutate()
  }

  return (
    <Screen title="Finance Hub is locked">
      <form onSubmit={submit}>
        <label htmlFor="password" className="mb-1 block text-xs text-slate-500">
          Password
        </label>
        <input
          id="password"
          type="password"
          autoComplete="current-password"
          autoFocus
          className={inputClass}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        {unlock.isError && (
          <p role="alert" className="mb-3 text-sm text-red-600">
            {unlock.error.message}
          </p>
        )}
        <button className={buttonClass} disabled={!password || unlock.isPending}>
          {unlock.isPending ? 'Unlocking…' : 'Unlock'}
        </button>
      </form>
    </Screen>
  )
}

/** Sidebar control: set a password, or lock now. */
export function ProtectionStatus() {
  const status = useAuthStatus()
  const [settingUp, setSettingUp] = useState(false)
  const lock = useMutation({
    mutationFn: () => post('/api/auth/lock'),
    onSuccess: () => window.dispatchEvent(new Event(LOCKED_EVENT)),
  })

  const itemClass = 'w-full rounded-lg px-3 py-2 text-left text-sm font-medium'
  return (
    <>
      {status.data?.protected ? (
        <button className={`${itemClass} hover:bg-slate-800`} onClick={() => lock.mutate()}>
          <span className="mr-2">🔒</span>Lock now
        </button>
      ) : (
        <button
          className={`${itemClass} bg-amber-400 text-slate-900 hover:bg-amber-300`}
          onClick={() => setSettingUp(true)}
        >
          Set a password
        </button>
      )}
      {settingUp && <SetupDialog onClose={() => setSettingUp(false)} />}
    </>
  )
}

function SetupDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient()
  const [password, setPassword] = useState('')
  const [repeat, setRepeat] = useState('')
  const [understood, setUnderstood] = useState(false)

  const setup = useMutation({
    mutationFn: () => post<{ leftovers: string[] }>('/api/auth/setup', { password }),
    onSuccess: ({ leftovers }) => {
      queryClient.setQueryData<AuthStatus>(['auth-status'], { protected: true, unlocked: true })
      if (leftovers.length === 0) onClose()
    },
  })

  const problem =
    password.length < MIN_LENGTH
      ? `Use at least ${MIN_LENGTH} characters; a few random words work well.`
      : repeat !== password
        ? 'The two passwords are not the same yet.'
        : null

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!problem && understood) setup.mutate()
  }

  return (
    <div className="fixed inset-0 z-10 flex items-center justify-center bg-black/40 text-slate-900">
      <div role="dialog" aria-modal="true" aria-labelledby="setup-title" className="w-96 rounded-xl bg-white p-6 shadow-xl">
        <h2 id="setup-title" className="mb-2 font-semibold">
          Protect your data with a password
        </h2>
        {setup.data ? (
          <>
            <p className="mb-4 text-sm">
              Your data is now encrypted, but these readable files could not be removed. Stop the
              backend and delete them from backend/data: {setup.data.leftovers.join(', ')}
            </p>
            <button className={buttonClass} onClick={onClose}>
              Close
            </button>
          </>
        ) : (
          <form onSubmit={submit}>
            <p className="mb-4 text-sm text-slate-600">
              This encrypts your transactions, bank connections and keys, and removes the readable
              files. You will enter the password whenever the app starts or has been idle for 30
              minutes.
            </p>
            <label htmlFor="new-password" className="mb-1 block text-xs text-slate-500">
              New password
            </label>
            <input
              id="new-password"
              type="password"
              autoComplete="new-password"
              autoFocus
              className={inputClass}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            <label htmlFor="repeat-password" className="mb-1 block text-xs text-slate-500">
              Repeat password
            </label>
            <input
              id="repeat-password"
              type="password"
              autoComplete="new-password"
              className={inputClass}
              value={repeat}
              onChange={(e) => setRepeat(e.target.value)}
            />
            <label className="mb-4 flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                className="mt-1"
                checked={understood}
                onChange={(e) => setUnderstood(e.target.checked)}
              />
              I understand that nobody can reset this password. If I forget it, everything stored
              here is lost.
            </label>
            {password && problem && <p className="mb-3 text-sm text-slate-600">{problem}</p>}
            {setup.isError && (
              <p role="alert" className="mb-3 text-sm text-red-600">
                {setup.error.message}
              </p>
            )}
            <button className={buttonClass} disabled={!!problem || !understood || setup.isPending}>
              {setup.isPending ? 'Encrypting…' : 'Encrypt my data'}
            </button>
            <button
              type="button"
              className="mt-2 w-full rounded-lg px-3 py-2 text-sm hover:bg-slate-100"
              onClick={onClose}
              disabled={setup.isPending}
            >
              Cancel
            </button>
          </form>
        )}
      </div>
    </div>
  )
}
