import { useState } from 'react'
import { change, link, useData } from '../api'
import { Meter } from '../charts'
import { dollars, fromCents, money, monthDays, monthName, toCents } from '../format'
import { Loaded, MonthPicker, useAction } from '../ui'

export default function Budget({ route }) {
  const overview = useData('/overview')
  if (overview.data?.empty) return <><header className="page"><h1>Budget</h1></header><p className="notice">Budgets build on your spending. <a href={link('import')}>Import a CSV</a> first.</p></>
  return (
    <Loaded from={overview}>
      {(o) => {
        const month = route.params.month || o.last_month
        return <Month key={month} month={month} setMonth={(m) => route.go('budget', { month: m })} />
      }}
    </Loaded>
  )
}

const id = (c) => `${c.kind}|${c.category_id}`

function Month({ month, setMonth }) {
  const from = useData(`/budgets/${month}`)
  const { data: categories = [] } = useData('/categories')
  const [draft, setDraft] = useState({})
  const [once, setOnce] = useState(false)
  const [run, busy] = useAction()
  const move = (m) => { if (!Object.keys(draft).length || window.confirm('Leave without saving your budget changes?')) setMonth(m) }

  return (
    <>
      <header className="page"><h1>Budget</h1><MonthPicker month={month} onChange={move} /></header>
      <Loaded from={from}>
        {(b) => {
          const active = b.categories.filter((c) => c.category_id)
          const known = new Set(active.map(id))
          // Every category can be budgeted, even one with no recent spending.
          const idle = categories.filter((c) => !c.excluded && !c.is_transfer && !known.has(`expense|${c.id}`) && !known.has(`income|${c.id}`))
            .map((c) => ({ category_id: c.id, category: c.name, kind: 'expense', actual: 0, previous: 0, average: 0, budget: null }))
          const all = [...active, ...idle]
          const amount = (c) => (id(c) in draft ? toCents(draft[id(c)]) : c.budget || 0)
          const changes = all.filter((c) => amount(c) !== null && amount(c) !== (c.budget || 0)).map((c) => ({ category_id: c.category_id, kind: c.kind, amount: amount(c) }))
          const invalid = all.some((c) => amount(c) === null || amount(c) < 0)
          const sum = (kind, pick) => all.filter((c) => c.kind === kind).reduce((s, c) => s + (pick(c) || 0), 0)
          const spending = b.categories.filter((c) => c.kind === 'expense')
          const spent = spending.reduce((s, c) => s + c.actual, 0)
          const unsorted = spending.find((c) => !c.category_id)?.actual || 0
          const planned = { income: sum('income', amount), expense: sum('expense', amount) }
          const save = async () => { if (await run(() => change('PATCH', `/budgets/${month}`, { changes, only_this_month: once }), 'Budget saved.')) setDraft({}) }
          const fill = () => setDraft({ ...draft, ...Object.fromEntries(all.filter((c) => c.kind === 'expense' && !amount(c) && c.average >= 100).map((c) => [id(c), String(Math.ceil(c.average / 500) * 5)])) })
          const props = { month, amount, draft, setDraft, progress: b.progress }
          return (
            <>
              <section className="tiles">
                <div className="card tile"><span className="muted">Planned spending</span><strong className="figure">{dollars(planned.expense)}</strong></div>
                <div className="card tile"><span className="muted">Planned income</span><strong className="figure">{dollars(planned.income)}</strong></div>
                <div className="card tile"><span className="muted">Left to allocate</span><strong className="figure">{planned.income ? dollars(planned.income - planned.expense) : '–'}</strong>{!planned.income && <small className="muted">Set your expected income below</small>}</div>
                <div className="card tile"><span className="muted">Spent so far</span><strong className="figure">{dollars(spent)}</strong><small className="muted">{unsorted > 0 && `${dollars(unsorted)} uncategorised · `}{b.progress.days_covered} of {b.progress.days} days imported</small></div>
              </section>
              <Table title="Spending" rows={all.filter((c) => c.kind === 'expense')} {...props} action={<button onClick={fill}>Fill blanks from averages</button>} />
              <Table title="Income" rows={all.filter((c) => c.kind === 'income')} income {...props} />
              {b.effective_from && changes.length === 0 && (
                <p className="muted">
                  This plan started in {monthName(b.effective_from)}{b.next_version ? ` and changes in ${monthName(b.next_version)}` : ''}.{' '}
                  <button className="linkish" onClick={() => window.confirm(`Remove the plan that starts in ${monthName(b.effective_from)}? The one before it will apply instead.`) && run(() => change('DELETE', `/budgets/${b.effective_from}`), 'Plan removed.')}>Remove this plan</button>
                </p>
              )}
              {changes.length > 0 && (
                <div className="savebar" role="region" aria-label="Unsaved budget">
                  <select aria-label="Applies to" value={once ? 'once' : 'on'} onChange={(e) => setOnce(e.target.value === 'once')}>
                    <option value="on">From {monthName(month)}{b.next_version ? ` until ${monthName(b.next_version)}` : ' onwards'}</option>
                    <option value="once">Only {monthName(month)}</option>
                  </select>
                  <button className="primary" disabled={busy || invalid} onClick={save}>Save {changes.length === 1 ? 'change' : `${changes.length} changes`}</button>
                  <button className="quiet" onClick={() => setDraft({})}>Discard</button>
                </div>
              )}
            </>
          )
        }}
      </Loaded>
    </>
  )
}

function Table({ title, rows, income, month, amount, draft, setDraft, progress, action }) {
  if (!rows.length) return null
  const elapsed = progress.complete ? 0 : progress.days_covered / progress.days
  return (
    <section className="card">
      <div className="row between"><h2>{title}</h2>{action}</div>
      <div className="table-wrap flat">
        <table>
          <thead><tr><th>Category</th><th className="num">Budget</th><th className="num">{income ? 'Received' : 'Spent'}</th><th className="progress">Progress</th><th className="num">Last month</th><th className="num">3-month average</th></tr></thead>
          <tbody>
            {rows.map((c) => {
              const plan = amount(c)
              const left = (plan || 0) - c.actual
              return (
                <tr key={id(c)}>
                  <td><a href={link('transactions', { ...monthDays(month), category: c.category_id })}>{c.category}</a></td>
                  <td className="num"><input className={plan === null || plan < 0 ? 'amount invalid' : 'amount'} inputMode="decimal" aria-label={`Budget for ${c.category}`} placeholder="None" value={draft[id(c)] ?? fromCents(c.budget)} onChange={(e) => setDraft({ ...draft, [id(c)]: e.target.value })} /></td>
                  <td className="num">{money(c.actual)}</td>
                  <td className="progress">{plan > 0 && (income ? <small className="muted">{left > 0 ? `${dollars(left)} to come` : 'All received'}</small> : <><Meter value={c.actual} budget={plan} expected={elapsed} /><small className={left < 0 ? 'bad' : 'muted'}>{left < 0 ? `${dollars(-left)} over` : `${dollars(left)} left`}</small></>)}</td>
                  <td className="num muted">{dollars(c.previous)}</td>
                  <td className="num muted">{dollars(c.average)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
  )
}
