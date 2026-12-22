import { useDeferredValue, useState } from 'react'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { change, link, useData } from '../api'
import { day, plural, signed } from '../format'
import { CategorySelect, Dialog, Empty, Field, Loaded, useAction } from '../ui'

export function RuleForm({ initial, onDone }) {
  const [pattern, setPattern] = useState(initial.pattern)
  const [title, setTitle] = useState(initial.title || '')
  const [category, setCategory] = useState(initial.category_id ?? '')
  const [run, busy] = useAction()
  const query = useDeferredValue(pattern.trim())
  const { data: hits } = useData(query.length >= 3 ? `/rules/preview?pattern=${encodeURIComponent(query)}` : null)
  const save = async (e) => {
    e.preventDefault()
    const body = { pattern, title, category_id: Number(category) }
    const ok = await run(() => change(initial.id ? 'PUT' : 'POST', initial.id ? `/rules/${initial.id}` : '/rules', body), (r) => `Rule saved. ${plural(r.updated, 'transaction')} updated.`)
    if (ok) onDone()
  }
  return (
    <form className="stack" onSubmit={save}>
      <Field label="When the bank’s description contains" hint="Use the distinctive part of the name. Close spellings match too.">
        <input required minLength={3} value={pattern} onChange={(e) => setPattern(e.target.value)} />
      </Field>
      <Field label="Show it as"><input value={title} onChange={(e) => setTitle(e.target.value)} placeholder={pattern} /></Field>
      <Field label="Category"><CategorySelect required value={category} onChange={setCategory} /></Field>
      {hits && (
        <div className="hits">
          <strong>Matches {plural(hits.matches, 'transaction')}{hits.would_change < hits.matches && `, ${hits.would_change} not already covered by a closer rule or set by hand`}</strong>
          {hits.sample.map((t) => <div key={t.id} className="row between"><span>{day(t.date)} {t.description}</span><span>{signed(t.amount)}</span></div>)}
        </div>
      )}
      <button className="primary" disabled={busy}>Save rule</button>
    </form>
  )
}

export default function Categories() {
  const categories = useData('/categories')
  const rules = useData('/rules')
  const todo = useData('/uncategorised')
  const [search, setSearch] = useState('')
  const [rule, setRule] = useState(null)
  const [editing, setEditing] = useState(null)
  const [name, setName] = useState('')
  const [run, busy] = useAction()

  const add = async (e) => {
    e.preventDefault()
    if (await run(() => change('POST', '/categories', { name }), `Added ${name}.`)) setName('')
  }
  const needle = search.trim().toLowerCase()
  return (
    <>
      <header className="page">
        <h1>Categories</h1>
        <form className="row" onSubmit={add}><input required aria-label="New category" placeholder="New category" value={name} onChange={(e) => setName(e.target.value)} /><button disabled={busy}><Plus size={16} aria-hidden />Add</button></form>
      </header>
      {todo.data?.length > 0 && (
        <section className="card">
          <h2>Not sorted yet</h2>
          <p className="muted">One rule sorts every transaction from the same place, now and in later imports.</p>
          <div className="scroll">
            <table>
              <thead><tr><th>Description</th><th className="num">Times</th><th className="num">Total</th><th /></tr></thead>
              <tbody>{todo.data.map((g) => (
                <tr key={g.name}><td className="wide">{g.name}<small>Last on {day(g.last_date)}</small></td><td className="num">{g.count}</td><td className="num">{signed(g.total)}</td>
                  <td className="num"><button onClick={() => setRule({ pattern: g.name })}>Sort</button></td></tr>
              ))}</tbody>
            </table>
          </div>
        </section>
      )}
      <Loaded from={categories}>{(list) => list.length === 0 ? <Empty title="No categories" /> : (
        <section className="card">
          <div className="row between"><h2>Your categories and rules</h2><input type="search" aria-label="Find a rule" placeholder="Find a rule" value={search} onChange={(e) => setSearch(e.target.value)} /></div>
          {list.map((c) => {
            const own = (rules.data || []).filter((r) => r.category_id === c.id && (!needle || `${r.pattern} ${r.title} ${c.name}`.toLowerCase().includes(needle)))
            if (needle && !own.length) return null
            return (
              <details key={c.id} open={!!needle || undefined}>
                <summary><strong>{c.name}</strong><span className="muted">{plural(own.length, 'rule')} · {plural(c.count, 'transaction')}{c.excluded === 1 && ' · left out of totals'}</span></summary>
                <div className="row">
                  <a className="button" href={link('transactions', { category: c.id })}>See transactions</a>
                  <button onClick={() => setRule({ pattern: '', category_id: c.id })}><Plus size={16} aria-hidden />Add rule</button>
                  <button onClick={() => setEditing(c)}><Pencil size={15} aria-hidden />Edit category</button>
                </div>
                {c.is_transfer === 1 && <p className="muted">Money moved between your own accounts. When both sides are found, neither counts as income or spending.</p>}
                <ul className="rules">{own.map((r) => (
                  <li key={r.id}><button className="linkish" onClick={() => setRule(r)}>{r.title}</button><span className="muted">“{r.pattern}” · {plural(r.count, 'match', 'matches')}</span>
                    <button className="icon" aria-label={`Delete rule ${r.title}`} onClick={() => run(() => change('DELETE', `/rules/${r.id}`), 'Rule deleted.', { undo: () => run(() => change('POST', '/rules', { pattern: r.pattern, title: r.title, category_id: r.category_id }), 'Rule restored.') })}><Trash2 size={15} /></button></li>
                ))}</ul>
              </details>
            )
          })}
        </section>
      )}</Loaded>
      {rule && <Dialog title={rule.id ? 'Edit rule' : 'New rule'} onClose={() => setRule(null)}><RuleForm initial={rule} onDone={() => setRule(null)} /></Dialog>}
      {editing && <EditCategory category={editing} onClose={() => setEditing(null)} />}
    </>
  )
}

function EditCategory({ category, onClose }) {
  const [name, setName] = useState(category.name)
  const [excluded, setExcluded] = useState(category.excluded === 1)
  const [sure, setSure] = useState(false)
  const [run, busy] = useAction()
  const save = async (e) => {
    e.preventDefault()
    if (await run(() => change('PATCH', `/categories/${category.id}`, { name, excluded }), 'Saved.')) onClose()
  }
  const remove = async () => { if (await run(() => change('DELETE', `/categories/${category.id}`), `Deleted ${category.name}.`)) onClose() }
  return (
    <Dialog title="Edit category" onClose={onClose}>
      <form className="stack" onSubmit={save}>
        <Field label="Name"><input required value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <label className="tick"><input type="checkbox" checked={excluded} onChange={(e) => setExcluded(e.target.checked)} />Leave out of income, spending and trends</label>
        {sure && <p className="notice error">This also deletes the category’s rules and budgets. Its {plural(category.count, 'transaction')} will be kept and sorted again by your other rules.</p>}
        <div className="row">
          <button className="primary" disabled={busy}>Save</button>
          {category.is_transfer !== 1 && <button type="button" className="danger push" disabled={busy} onClick={() => (sure ? remove() : setSure(true))}>{sure ? 'Delete it and its rules' : 'Delete'}</button>}
        </div>
      </form>
    </Dialog>
  )
}
