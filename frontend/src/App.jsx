import { useEffect, useState } from 'react'
import { ChartColumn, LayoutDashboard, List, LogOut, Repeat, Settings as Cog, Tags, Upload, Wallet } from 'lucide-react'
import { call, clearCache, link, setSignedOutHandler, useRoute } from './api'
import { ToastProvider } from './ui'
import SignIn from './pages/SignIn'
import Overview from './pages/Overview'
import Transactions from './pages/Transactions'
import Budget from './pages/Budget'
import Trends from './pages/Trends'
import Recurring from './pages/Recurring'
import Import from './pages/Import'
import Categories from './pages/Categories'
import Settings from './pages/Settings'

const PAGES = {
  overview: ['Overview', LayoutDashboard, Overview],
  transactions: ['Transactions', List, Transactions],
  budget: ['Budget', Wallet, Budget],
  trends: ['Trends', ChartColumn, Trends],
  recurring: ['Recurring', Repeat, Recurring],
  categories: ['Categories', Tags, Categories],
  import: ['Import', Upload, Import],
  settings: ['Settings', Cog, Settings],
}

export default function App() {
  const [session, setSession] = useState(null)
  const [error, setError] = useState(null)
  const route = useRoute()

  const refresh = () => call('GET', '/session').then(setSession, (e) => setError(e.message))
  useEffect(() => {
    setSignedOutHandler(() => { clearCache(); refresh() })
    refresh()
  }, [])

  if (error) return <main className="signin"><p className="notice error">{error}</p></main>
  if (!session) return null
  if (!session.user) return <ToastProvider><SignIn session={session} onDone={refresh} /></ToastProvider>

  const page = PAGES[route.page] ? route.page : 'overview'
  const Page = PAGES[page][2]
  const signOut = async () => {
    await call('POST', '/logout')
    clearCache()
    window.location.hash = ''
    refresh()
  }
  return (
    <ToastProvider>
      <div className="shell">
        <nav aria-label="Main">
          <div className="brand"><img src="/icon.svg" alt="" width="28" height="28" />Budgie</div>
          {Object.entries(PAGES).map(([key, [name, Icon]]) => (
            <a key={key} href={link(key)} aria-current={key === page ? 'page' : undefined}><Icon size={18} aria-hidden /><span>{name}</span></a>
          ))}
          <button className="quiet signout" onClick={signOut}><LogOut size={18} aria-hidden /><span>Sign out {session.user.username}</span></button>
        </nav>
        <main><Page key={page} route={route} user={session.user} refreshUser={refresh} /></main>
      </div>
    </ToastProvider>
  )
}
