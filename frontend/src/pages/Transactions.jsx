import { useEffect, useState } from 'react'
import { Download, Hand, ArrowLeftRight } from 'lucide-react'
import { change, query, useData } from '../api'
import { day, fromCents, money, plural, signed, toCents } from '../format'
import { CategorySelect, Dialog, Empty, Field, Loaded, useAction, useToast } from '../ui'
import { RuleForm } from './Categories'

const KEYS = ['q', 'date_from', 'date_to', 'category', 'account_id', 'import_id', 'kind', 'min_amount', 'max_amount', 'deleted']
const PAGE = 100

export default function Transactions({ route }) {
  const { params, go } = route
  const filters = Object.fromEntries(KEYS.filter((k) => params[k]).map((k) => [k, params[k]]))
  const sort = params.sort || 'date'
  const descending = params.descending !== 'false'
  const [text, setText] = useState(params.q || '')
  const [limit, setLimit] = useState(PAGE)
  const [picked, setPicked] = useState(new Set())
  const [open, setOpen] = useState(null)
  const { data: imports } = useData('/imports')
  const from = useData('/transactions' + query({ ...filters, sort, descending: String(descending), limit }))
  const signature = JSON.stringify([filters, sort, descending])
  const [seen, setSeen] = useState(signature)
  if (seen !== signature) {
    setSeen(signature)
    setPicked(new Set())
    setLimit(PAGE)
    if ((params.q || '') !== text.trim()) setText(params.q || '')
  }

  const set = (patch) => go('transactions', { ...params, ...patch }, true)
  useEffect(() => {
    if (text.trim() === (params.q || '')) return
    const timer = setTimeout(() => go('transactions', { ...params, q: text.trim() }, true), 200)
    return () => clearTimeout(timer)
    // Only typing starts the timer: a change of address resets the text instead.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text])

  const header = (key, name, cls) => (
    <th className={cls} aria-sort={sort === key ? (descending ? 'descending' : 'ascending') : undefined}>
      <button onClick={() => set({ sort: key, descending: String(sort === key ? !descending : key === 'date' || key === 'amount') })}>{name}{sort === key && (descending ? ' ↓' : ' ↑')}</button>
    </th>
  )
  const toggle = (id) => setPicked((p) => { const n = new Set(p); if (!n.delete(id)) n.add(id); return n })
  return (
    <>
      <header className="page">
        <h1>{filters.deleted ? 'Deleted transactions' : 'Transactions'}</h1>
        <a className="button" href={'/api/transactions/export.csv' + query(filters)}><Download size={16} aria-hidden />Export CSV</a>
      </header>
      <div className="filters">
        <input type="search" placeholder="Search" aria-label="Search" value={text} onChange={(e) => setText(e.target.value)} />
        <CategorySelect none placeholder="All categories" value={params.category} onChange={(category) => set({ category })} />
        <select aria-label="Direction" value={params.kind || ''} onChange={(e) => set({ kind: e.target.value })}>
          <option value="">In and out</option><option value="expense">Money out</option><option value="income">Money in</option>
        </select>
        {imports?.accounts.length > 1 && (
          <select aria-label="Account" value={params.account_id || ''} onChange={(e) => set({ account_id: e.target.value })}>
            <option value="">All accounts</option>{imports.accounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
        )}
        <span className="pair"><input type="date" aria-label="From date" value={params.date_from || ''} onChange={(e) => set({ date_from: e.target.value })} />–<input type="date" aria-label="To date" value={params.date_to || ''} onChange={(e) => set({ date_to: e.target.value })} /></span>
        <span className="pair"><Amount label="Least amount" placeholder="Min $" value={params.min_amount} onChange={(min_amount) => set({ min_amount })} />–<Amount label="Most amount" placeholder="Max $" value={params.max_amount} onChange={(max_amount) => set({ max_amount })} /></span>
        {Object.keys(filters).length > 0 ? <button className="quiet" onClick={() => go('transactions', {}, true)}>Clear</button>
          : <button className="quiet" onClick={() => go('transactions', { deleted: 'true' }, true)}>Show deleted</button>}
      </div>
      <Loaded from={from}>
        {(d) => (
          <>
            {picked.size > 0
              ? <Bulk ids={[...picked]} deleted={!!filters.deleted} done={() => setPicked(new Set())} />
              : <p className="muted summary">{plural(d.count, 'transaction')} · {money(d.expenses)} out · {money(d.income)} in <span title="Transfers matched between your accounts are listed but not added up">(excluding transfers)</span></p>}
            {d.count === 0 ? <Empty title="No transactions match"><p>Try fewer filters.</p></Empty> : (
              <div className="table-wrap">
                <table>
                  <thead><tr>
                    <th className="check"><input type="checkbox" aria-label="Select all shown" checked={picked.size > 0 && picked.size === d.items.length} onChange={(e) => setPicked(new Set(e.target.checked ? d.items.map((t) => t.id) : []))} /></th>
                    {header('date', 'Date', 'desk')}{header('description', 'Description')}{header('category', 'Category', 'desk')}{header('amount', 'Amount', 'num')}
                  </tr></thead>
                  <tbody>
                    {d.items.map((t) => (
                      <tr key={t.id} className={picked.has(t.id) ? 'picked' : undefined}>
                        <td className="check"><input type="checkbox" aria-label={`Select ${t.title || t.description}`} checked={picked.has(t.id)} onChange={() => toggle(t.id)} /></td>
                        <td className="nowrap desk">{day(t.date)}</td>
                        <td className="wide"><button className="linkish" onClick={() => setOpen(t)}>{t.title || t.description}</button><small className="phone">{day(t.date)} · {t.category || 'Uncategorised'}</small>{t.title && <small className="desk">{t.description}</small>}{t.note && <small className="note">{t.note}</small>}</td>
                        <td className="desk">{t.category || <span className="muted">Uncategorised</span>} {t.is_manual === 1 && <Hand size={13} aria-label="Set by hand" />} {t.is_paired === 1 && <ArrowLeftRight size={13} aria-label="Transfer between your accounts" />}</td>
                        <td className="num">{signed(t.amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {d.items.length < d.count && limit < 500 && <button className="center" onClick={() => setLimit(Math.min(limit + 200, 500))}>Show more</button>}
            {d.items.length < d.count && limit >= 500 && <p className="muted">Showing the first 500. Narrow the filters, or export, to see the rest.</p>}
          </>
        )}
      </Loaded>
      {open && <Detail tx={open} deleted={!!filters.deleted} onClose={() => setOpen(null)} />}
    </>
  )
}

function Amount({ value, onChange, label, ...rest }) {
  const [text, setText] = useState(fromCents(Number(value)))
  const [seen, setSeen] = useState(value)
  if (seen !== value) { setSeen(value); setText(fromCents(Number(value))) }
  const save = () => { const c = toCents(text); if (c !== null && c !== Number(value || 0)) onChange(c || '') }
  return <input className="amount" inputMode="decimal" aria-label={label} value={text} onChange={(e) => setText(e.target.value)} onBlur={save} onKeyDown={(e) => e.key === 'Enter' && save()} {...rest} />
}

function useRemove() {
  const [run, busy] = useAction()
  const toast = useToast()
  const remove = async (ids, done) => {
    const ok = await run(() => change('POST', '/transactions/delete', { ids }))
    if (!ok) return
    done()
    toast(`Deleted ${plural(ids.length, 'transaction')}.`, { undo: () => run(() => change('POST', '/transactions/restore', { ids }), 'Restored.') })
  }
  return [remove, busy]
}

function Bulk({ ids, deleted, done }) {
  const [run, busy] = useAction()
  const [remove] = useRemove()
  const act = async (path, extra, message) => { if (await run(() => change('POST', `/transactions/${path}`, { ids, ...extra }), message)) done() }
  return (
    <div className="bulk" role="region" aria-label="Selected transactions">
      <strong>{ids.length} selected</strong>
      {deleted ? <button disabled={busy} onClick={() => act('restore', {}, 'Restored.')}>Restore</button> : (
        <>
          <CategorySelect placeholder="Move to…" disabled={busy} value="" onChange={(c) => c && act('categorise', { category_id: Number(c) }, `Moved ${plural(ids.length, 'transaction')}.`)} />
          <button disabled={busy} onClick={() => act('reset', {}, 'Your rules decide these again.')}>Use rules again</button>
          <button className="danger" disabled={busy} onClick={() => remove(ids, done)}>Delete</button>
        </>
      )}
      <button className="quiet" onClick={done}>Cancel</button>
    </div>
  )
}

function Detail({ tx, deleted, onClose }) {
  const [category, setCategory] = useState(tx.category_id ?? '')
  const [title, setTitle] = useState(tx.title || '')
  const [note, setNote] = useState(tx.note)
  const [making, setMaking] = useState(false)
  const [run, busy] = useAction()
  const [remove] = useRemove()
  const save = async (e) => {
    e.preventDefault()
    const ok = await run(async () => {
      if (category && (Number(category) !== tx.category_id || title !== (tx.title || ''))) await change('POST', '/transactions/categorise', { ids: [tx.id], category_id: Number(category), title })
      if (note !== tx.note) await change('PUT', `/transactions/${tx.id}/note`, { note })
    }, 'Saved.')
    if (ok) onClose()
  }
  return (
    <Dialog title={signed(tx.amount)} onClose={onClose}>
      <p className="description">{tx.description}</p>
      <p className="muted">{day(tx.date)} · {tx.account}{tx.balance != null && ` · balance ${money(tx.balance)}`}{tx.is_paired === 1 && ' · matched transfer, not counted'}</p>
      {!tx.is_manual && tx.rule_pattern && <p className="muted">Sorted by your rule “{tx.rule_pattern}”</p>}
      {deleted ? <button onClick={async () => { if (await run(() => change('POST', '/transactions/restore', { ids: [tx.id] }), 'Restored.')) onClose() }}>Restore</button>
        : making ? <RuleForm initial={{ pattern: tx.description, title, category_id: category }} onDone={onClose} /> : (
          <form className="stack" onSubmit={save}>
            <Field label="Category"><CategorySelect value={category} onChange={setCategory} /></Field>
            <Field label="Name to show"><input value={title} onChange={(e) => setTitle(e.target.value)} placeholder={tx.description} /></Field>
            <Field label="Note"><textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
            <div className="row">
              <button className="primary" disabled={busy}>Save this one</button>
              <button type="button" onClick={() => setMaking(true)}>Make a rule for all like it</button>
              <button type="button" className="danger push" onClick={() => remove([tx.id], onClose)}>Delete</button>
            </div>
          </form>
        )}
    </Dialog>
  )
}
