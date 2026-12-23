import { NavLink, Navigate, Route, Routes } from 'react-router-dom'
import Dashboard from './pages/Dashboard'
import Transactions from './pages/Transactions'
import Investments from './pages/Investments'
import Accounts from './pages/Accounts'
import ImportPage from './pages/Import'
import Advisor from './pages/Advisor'
import { ProtectionStatus } from './LockGate'

const nav = [
  { to: '/dashboard', label: 'Dashboard', icon: '📊' },
  { to: '/transactions', label: 'Transactions', icon: '🧾' },
  { to: '/investments', label: 'Investments', icon: '📈' },
  { to: '/advisor', label: 'Advisor', icon: '🤖' },
  { to: '/accounts', label: 'Accounts', icon: '🏦' },
  { to: '/import', label: 'Import', icon: '📥' },
]

export default function App() {
  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 z-10 flex h-screen w-56 shrink-0 flex-col overflow-y-auto bg-slate-900 text-slate-200">
        <div className="px-5 py-6 text-lg font-bold text-white">💶 Finance Hub</div>
        <nav className="flex flex-col gap-1 px-3">
          {nav.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) =>
                `rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                  isActive ? 'bg-slate-700 text-white' : 'hover:bg-slate-800'
                }`
              }
            >
              <span className="mr-2">{item.icon}</span>
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto px-3">
          <ProtectionStatus />
        </div>
        <div className="px-5 py-4 text-xs text-slate-500">
          Self-hosted · data stays local
        </div>
      </aside>
      <main className="flex-1 overflow-x-hidden p-8">
        <Routes>
          <Route path="/" element={<Navigate to="/dashboard" replace />} />
          <Route path="/dashboard" element={<Dashboard />} />
          <Route path="/transactions" element={<Transactions />} />
          <Route path="/investments" element={<Investments />} />
          <Route path="/advisor" element={<Advisor />} />
          <Route path="/accounts" element={<Accounts />} />
          <Route path="/import" element={<ImportPage />} />
        </Routes>
      </main>
    </div>
  )
}
