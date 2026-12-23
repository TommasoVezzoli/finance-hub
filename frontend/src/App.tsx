import { NavLink, Navigate, Route, Routes } from 'react-router-dom'
import {
  ChartLine,
  Ellipsis,
  FileUp,
  House,
  Landmark,
  ReceiptText,
  Sparkles,
  type LucideIcon,
} from 'lucide-react'
import Dashboard from './pages/Dashboard'
import Transactions from './pages/Transactions'
import Investments from './pages/Investments'
import Accounts from './pages/Accounts'
import ImportPage from './pages/Import'
import Advisor from './pages/Advisor'
import { ProtectionStatus } from './LockGate'
import { Mark, PageHeader } from './ui'

interface NavItem {
  to: string
  label: string
  icon: LucideIcon
}

const MAIN: NavItem[] = [
  { to: '/dashboard', label: 'Overview', icon: House },
  { to: '/transactions', label: 'Transactions', icon: ReceiptText },
  { to: '/investments', label: 'Investments', icon: ChartLine },
  { to: '/accounts', label: 'Accounts', icon: Landmark },
]
const EXTRA: NavItem[] = [
  { to: '/advisor', label: 'Advisor', icon: Sparkles },
  { to: '/import', label: 'Import', icon: FileUp },
]
const MORE: NavItem = { to: '/more', label: 'More', icon: Ellipsis }

export default function App() {
  return (
    <div className="min-h-dvh md:flex">
      <aside className="sticky top-0 hidden h-dvh w-60 shrink-0 flex-col overflow-y-auto border-r border-line px-3 py-6 md:flex">
        <div className="mb-8 flex items-center gap-2.5 px-3 text-lg font-semibold tracking-tight">
          <Mark />
          Finance Hub
        </div>
        <nav aria-label="Main" className="flex flex-col gap-1">
          {[...MAIN, ...EXTRA].map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              className={({ isActive }) =>
                `flex h-11 items-center gap-3 rounded-lg px-3 font-medium transition-colors ${
                  isActive ? 'bg-raised text-ink' : 'text-muted hover:text-ink'
                }`
              }
            >
              <Icon size={19} aria-hidden="true" />
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto pt-6">
          <ProtectionStatus />
        </div>
      </aside>

      <main className="mx-auto w-full max-w-5xl min-w-0 px-4 pt-6 pb-28 md:px-10 md:py-8">
        <Routes>
          <Route path="/" element={<Navigate to="/dashboard" replace />} />
          <Route path="/dashboard" element={<Dashboard />} />
          <Route path="/transactions" element={<Transactions />} />
          <Route path="/investments" element={<Investments />} />
          <Route path="/advisor" element={<Advisor />} />
          <Route path="/accounts" element={<Accounts />} />
          <Route path="/import" element={<ImportPage />} />
          <Route path="/more" element={<More />} />
        </Routes>
      </main>

      <nav
        aria-label="Main"
        className="fixed inset-x-0 bottom-0 z-10 flex border-t border-line bg-ground pb-[env(safe-area-inset-bottom)] md:hidden"
      >
        {[...MAIN, MORE].map(({ to, label, icon: Icon }) => (
          <NavLink
            key={to}
            to={to}
            className={({ isActive }) =>
              `flex h-16 min-w-0 flex-1 flex-col items-center justify-center gap-1 text-[0.6875rem] font-medium ${
                isActive ? 'text-ink' : 'text-muted'
              }`
            }
          >
            <Icon size={21} aria-hidden="true" />
            {label}
          </NavLink>
        ))}
      </nav>
    </div>
  )
}

/** Phones only have room for five tabs; the rest lives here. */
function More() {
  return (
    <>
      <PageHeader title="More" />
      <nav aria-label="More" className="mb-6 border-t border-line">
        {EXTRA.map(({ to, label, icon: Icon }) => (
          <NavLink key={to} to={to} className="row min-h-14 font-medium">
            <Icon size={20} className="text-muted" aria-hidden="true" />
            {label}
          </NavLink>
        ))}
      </nav>
      <ProtectionStatus />
    </>
  )
}
