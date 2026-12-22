import { useState } from 'react'
import { call, clearCache } from '../api'
import { Field, useAction } from '../ui'
import { plural } from '../format'

export default function SignIn({ session, onDone }) {
  const [creating, setCreating] = useState(session.first_run)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [run, busy] = useAction()

  const submit = async (e) => {
    e.preventDefault()
    const ok = await run(
      () => call('POST', creating ? '/register' : '/login', { username, password }),
      (r) => (r?.migrated ? `Brought across ${plural(r.migrated, 'transaction')}.` : null),
    )
    if (ok) { clearCache(); onDone() }
  }
  return (
    <main className="signin">
      <form className="card stack" onSubmit={submit}>
        <div className="brand"><img src="/icon.svg" alt="" width="32" height="32" />Budgie</div>
        {session.first_run && <p className="muted">Create the first account. It can add others later.</p>}
        {session.has_legacy_data && <p className="notice">Your existing Budgie data will be copied into this account.</p>}
        <Field label="Username"><input required autoFocus autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} /></Field>
        <Field label="Password" hint={creating ? 'At least 10 characters' : undefined}>
          <input required type="password" minLength={creating ? 10 : undefined} autoComplete={creating ? 'new-password' : 'current-password'} value={password} onChange={(e) => setPassword(e.target.value)} />
        </Field>
        <button className="primary" disabled={busy}>{creating ? 'Create account' : 'Sign in'}</button>
        {!session.first_run && session.can_register && (
          <button type="button" className="quiet" onClick={() => setCreating(!creating)}>{creating ? 'Sign in instead' : 'Create an account'}</button>
        )}
      </form>
    </main>
  )
}
