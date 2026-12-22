import { useState } from 'react'
import { call, change, useData } from '../api'
import { day, money, toCents } from '../format'
import { Field, useAction } from '../ui'

const MONTHS = Array.from({ length: 12 }, (_, i) => new Date(2000, i).toLocaleDateString('en-AU', { month: 'long' }))

export default function Settings({ user, refreshUser }) {
  return (
    <>
      <header className="page"><h1>Settings</h1></header>
      <General user={user} refreshUser={refreshUser} />
      <Balances />
      <Accounts />
      <Tokens />
      <Password username={user.username} />
      {user.is_admin && <People />}
    </>
  )
}

function General({ user, refreshUser }) {
  const [run] = useAction()
  return (
    <section className="card">
      <h2>Financial year</h2>
      <Field label="Starts in"><select value={user.fy_start_month} onChange={async (e) => { if (await run(() => change('PUT', '/settings', { fy_start_month: Number(e.target.value) }), 'Saved.')) refreshUser() }}>{MONTHS.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}</select></Field>
    </section>
  )
}

function Balances() {
  const { data = [] } = useData('/balance-anchors')
  const [month, setMonth] = useState('')
  const [amount, setAmount] = useState('')
  const [run, busy] = useAction()
  const add = async (e) => {
    e.preventDefault()
    const ok = await run(async () => {
      const balance = toCents(amount)
      if (balance === null) throw new Error('Enter an amount such as 1,250.00.')
      await change('PUT', `/balance-anchors/${month}-01`, { balance })
    }, 'Balance saved.')
    if (ok) { setMonth(''); setAmount('') }
  }
  return (
    <section className="card">
      <h2>Starting balance</h2>
      <p className="muted">The total across all your accounts at the start of a month. Budgie works out later balances from it. Add another any time to correct drift.</p>
      {data.map((a) => <div key={a.date} className="row between line"><span>{day(a.date)}</span><span>{money(a.balance)}</span><button className="quiet" onClick={() => run(() => change('DELETE', `/balance-anchors/${a.date}`), 'Removed.')}>Remove</button></div>)}
      <form className="row wrap" onSubmit={add}>
        <Field label="Start of"><input type="month" required placeholder="YYYY-MM" pattern="\d{4}-\d{2}" value={month} onChange={(e) => setMonth(e.target.value)} /></Field>
        <Field label="Total balance"><input required inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} /></Field>
        <button disabled={busy}>Add</button>
      </form>
    </section>
  )
}

function Accounts() {
  const { data } = useData('/imports')
  const [run] = useAction()
  if (!data?.accounts.length) return null
  return (
    <section className="card">
      <h2>Account names</h2>
      {data.accounts.map((a) => <input key={a.id + a.name} className="line" aria-label={`Name of ${a.name}`} defaultValue={a.name} onKeyDown={(e) => e.key === 'Enter' && e.target.blur()} onBlur={(e) => { const name = e.target.value.trim(); if (name && name !== a.name) run(() => change('PATCH', `/accounts/${a.id}`, { name }), 'Renamed.') }} />)}
    </section>
  )
}

function Tokens() {
  const { data = [] } = useData('/tokens')
  const [name, setName] = useState('')
  const [write, setWrite] = useState(false)
  const [made, setMade] = useState(null)
  const [run, busy] = useAction()
  const add = async (e) => {
    e.preventDefault()
    if (await run(async () => setMade(await change('POST', '/tokens', { name, can_write: write })))) setName('')
  }
  const origin = window.location.origin
  return (
    <section className="card stack">
      <h2>API and AI assistants</h2>
      <p className="muted">A token lets a script or an assistant such as Claude use your data without your password. A read-only token cannot change anything. The REST API is described at <a href="/api/openapi.json">/api/openapi.json</a>.</p>
      {made && (
        <div className="notice success stack">
          <strong>Copy this token now. It is not shown again.</strong>
          <code>{made.token}</code>
          <span>To connect Claude Code:</span>
          <code>claude mcp add --transport http budgie {origin}/mcp --header &quot;Authorization: Bearer {made.token}&quot;</code>
          <button onClick={() => setMade(null)}>Done</button>
        </div>
      )}
      {data.map((t) => <div key={t.id} className="row between line"><span>{t.name} <span className="muted">…{t.hint} · {t.can_write ? 'can make changes' : 'read-only'} · {t.last_used_at ? `last used ${day(t.last_used_at)}` : 'never used'}</span></span><button className="quiet" onClick={() => window.confirm(`Revoke “${t.name}”? Anything using it stops working.`) && run(() => change('DELETE', `/tokens/${t.id}`), 'Revoked.')}>Revoke</button></div>)}
      <form className="row wrap" onSubmit={add}>
        <Field label="Name"><input required placeholder="Claude" value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <label className="tick"><input type="checkbox" checked={write} onChange={(e) => setWrite(e.target.checked)} />Can make changes</label>
        <button disabled={busy}>Create token</button>
      </form>
    </section>
  )
}

function Password({ username }) {
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [run, busy] = useAction()
  const save = async (e) => {
    e.preventDefault()
    if (await run(() => call('POST', '/password', { current, new: next }), 'Password changed. Other devices are signed out.')) { setCurrent(''); setNext('') }
  }
  return (
    <section className="card">
      <h2>Password</h2>
      <form className="row wrap" onSubmit={save}>
        <input hidden readOnly autoComplete="username" value={username} />
        <Field label="Current password"><input required type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} /></Field>
        <Field label="New password"><input required type="password" minLength={10} autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} /></Field>
        <button disabled={busy}>Change</button>
      </form>
    </section>
  )
}

function People() {
  const { data = [] } = useData('/users')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [run, busy] = useAction()
  const add = async (e) => {
    e.preventDefault()
    if (await run(() => change('POST', '/users', { username, password }), `Added ${username}.`)) { setUsername(''); setPassword('') }
  }
  return (
    <section className="card">
      <h2>People</h2>
      <p className="muted">Everyone has their own separate transactions and budgets. Nobody can see another person’s, including you.</p>
      {data.map((u) => <div key={u.id} className="row between line"><span>{u.username}</span><span className="muted">{u.is_admin ? 'Administrator' : ''}</span></div>)}
      <form className="row wrap" onSubmit={add}>
        <Field label="Username"><input required autoComplete="off" value={username} onChange={(e) => setUsername(e.target.value)} /></Field>
        <Field label="First password"><input required type="password" minLength={10} autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
        <button disabled={busy}>Add person</button>
      </form>
    </section>
  )
}
