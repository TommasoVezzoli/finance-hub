import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Lock } from 'lucide-react'
import { ApiError, LOCKED_EVENT, get, post } from './api'
import { Dialog, ErrorText, Field, Mark } from './ui'

interface AuthStatus {
  protected: boolean
  unlocked: boolean
}

const MIN_LENGTH = 12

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
      <p className="text-muted">
        {outdated
          ? 'It is still running an older version. Press Ctrl+C in its window, then start it again.'
          : 'Finance Hub cannot reach its backend yet. This page continues by itself once it is running.'}
      </p>
    </Screen>
  )
}

function Screen({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="flex min-h-dvh items-center justify-center p-6">
      <div className="w-full max-w-sm">
        <Mark size={44} />
        <h1 className="mt-5 mb-6">{title}</h1>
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
      <form onSubmit={submit} className="space-y-4">
        <Field label="Password" htmlFor="password">
          <input
            id="password"
            type="password"
            autoComplete="current-password"
            autoFocus
            className="field"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </Field>
        <ErrorText error={unlock.error} />
        <button className="btn btn-primary w-full" disabled={!password || unlock.isPending}>
          {unlock.isPending ? 'Unlocking…' : 'Unlock'}
        </button>
      </form>
    </Screen>
  )
}

/** Navigation control: set a password, or lock now. */
export function ProtectionStatus() {
  const status = useAuthStatus()
  const [settingUp, setSettingUp] = useState(false)
  const lock = useMutation({
    mutationFn: () => post('/api/auth/lock'),
    onSuccess: () => window.dispatchEvent(new Event(LOCKED_EVENT)),
  })

  return (
    <>
      {status.data?.protected ? (
        <button
          className="flex h-11 w-full items-center gap-3 rounded-lg px-3 font-medium text-muted hover:text-ink"
          onClick={() => lock.mutate()}
        >
          <Lock size={19} aria-hidden="true" />
          Lock now
        </button>
      ) : (
        <button
          className="btn w-full bg-warn text-ground hover:brightness-110"
          onClick={() => setSettingUp(true)}
        >
          <Lock size={18} aria-hidden="true" />
          Set a password
        </button>
      )}
      <ErrorText error={lock.error} />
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

  if (setup.data) {
    return (
      <Dialog title="Your data is encrypted" onClose={onClose}>
        <p className="mb-5 text-muted">
          These readable files could not be removed. Stop the backend and delete them from
          backend/data: {setup.data.leftovers.join(', ')}
        </p>
        <button className="btn btn-primary w-full" onClick={onClose}>
          Close
        </button>
      </Dialog>
    )
  }

  return (
    <Dialog title="Protect your data with a password" onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        <p className="text-muted">
          This encrypts your transactions, bank connections and keys, and removes the readable
          files. You will enter the password whenever the app starts or has been idle for 30
          minutes.
        </p>
        <Field label="New password" htmlFor="new-password">
          <input
            id="new-password"
            type="password"
            autoComplete="new-password"
            autoFocus
            className="field"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </Field>
        <Field label="Repeat password" htmlFor="repeat-password">
          <input
            id="repeat-password"
            type="password"
            autoComplete="new-password"
            className="field"
            value={repeat}
            onChange={(e) => setRepeat(e.target.value)}
          />
        </Field>
        <label className="flex items-start gap-3">
          <input
            type="checkbox"
            className="mt-1 size-4 shrink-0"
            checked={understood}
            onChange={(e) => setUnderstood(e.target.checked)}
          />
          I understand that nobody can reset this password. If I forget it, everything stored here
          is lost.
        </label>
        {password && problem && <p className="text-sm text-muted">{problem}</p>}
        <ErrorText error={setup.error} />
        <button
          className="btn btn-primary w-full"
          disabled={!!problem || !understood || setup.isPending}
        >
          {setup.isPending ? 'Encrypting…' : 'Encrypt my data'}
        </button>
      </form>
    </Dialog>
  )
}
