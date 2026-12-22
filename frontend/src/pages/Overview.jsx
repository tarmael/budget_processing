import { TriangleAlert } from 'lucide-react'
import { link, useData } from '../api'
import { Meter, MonthColumns } from '../charts'
import { day, dollars, money, monthDays, monthName, plural, shiftMonth } from '../format'
import { Empty, Loaded, MonthPicker } from '../ui'

function Tile({ name, value, previous, lowerIsBetter, month }) {
  const diff = previous === undefined ? null : value - previous
  const good = diff !== null && (lowerIsBetter ? diff <= 0 : diff >= 0)
  return (
    <div className="card tile">
      <span className="muted">{name}</span>
      <strong className="figure">{dollars(value)}</strong>
      {diff === 0 && <small className="muted">Same as {monthName(shiftMonth(month, -1)).split(' ')[0]}</small>}
      {!!diff && <small className={good ? 'good' : 'bad'}>{diff >= 0 ? '▲' : '▼'} {dollars(Math.abs(diff))} vs {monthName(shiftMonth(month, -1)).split(' ')[0]}</small>}
    </div>
  )
}

export default function Overview({ route }) {
  const from = useData('/overview' + (route.params.month ? `?month=${route.params.month}` : ''))
  return (
    <Loaded from={from}>
      {(o) => o.empty ? (
        <Empty title="Start with a bank statement">
          <p>Download a CSV of your transactions from your bank, then import it here.</p>
          <a className="button primary" href={link('import')}>Import a CSV</a>
        </Empty>
      ) : <Month o={o} go={route.go} />}
    </Loaded>
  )
}

function Month({ o, go }) {
  const range = monthDays(o.month)
  const { progress, categories } = o.budget
  const elapsed = progress.days_covered / progress.days
  const spending = categories.filter((c) => c.kind === 'expense')
  const budgeted = spending.filter((c) => c.budget)
  const plan = budgeted.reduce((s, c) => s + c.budget, 0)
  const used = budgeted.reduce((s, c) => s + c.actual, 0)
  const over = budgeted.filter((c) => c.actual > c.budget).sort((a, b) => b.actual - b.budget - (a.actual - a.budget))
  const listed = [...over, ...budgeted.filter((c) => c.actual <= c.budget).sort((a, b) => b.actual / b.budget - a.actual / a.budget)].slice(0, 8)
  // A part-month always looks cheap next to a full one, so only compare full months.
  const compare = progress.complete ? o.previous : null
  const movers = progress.complete
    ? spending.filter((c) => c.average && Math.abs(c.actual - c.average) >= 2000)
      .sort((a, b) => Math.abs(b.actual - b.average) - Math.abs(a.actual - a.average)).slice(0, 5)
    : []
  return (
    <>
      <header className="page">
        <h1>Overview</h1>
        <MonthPicker month={o.month} min={o.first_month} max={o.last_month} onChange={(month) => go('overview', { month })} />
      </header>
      {!progress.complete && <p className="notice">Your statements run to {day(o.last_date)}, so this month is not finished. <a href={link('import')}>Import newer transactions</a></p>}

      <section className="tiles">
        <Tile name="Spent" value={o.totals.expenses} previous={compare?.expenses} lowerIsBetter month={o.month} />
        <Tile name="Income" value={o.totals.income} previous={compare?.income} month={o.month} />
        <Tile name="Left over" value={o.totals.net} previous={compare?.net} month={o.month} />
        {o.totals.balance != null
          ? <Tile name="Closing balance" value={o.totals.balance} previous={compare?.balance ?? undefined} month={o.month} />
          : <div className="card tile"><span className="muted">Closing balance</span><a href={link('settings')}>Set a starting balance</a></div>}
      </section>

      {o.uncategorised.count > 0 && (
        <p className="notice row between">
          <span>{plural(o.uncategorised.count, 'transaction')} without a category, worth {dollars(o.uncategorised.total)}.</span>
          <a className="button" href={link('categories')}>Sort them</a>
        </p>
      )}

      <section className="card">
        <h2>Income and spending</h2>
        <MonthColumns
          label="Income and spending by month" months={o.trend.map((t) => t.month)} onSelect={(month) => go('overview', { month })}
          series={[{ name: 'Income', color: 'var(--series-1)', values: o.trend.map((t) => t.income) }, { name: 'Spending', color: 'var(--series-2)', values: o.trend.map((t) => t.expenses) }]}
        />
      </section>

      <div className="columns">
        <section className="card">
          <div className="row between"><h2>Budget</h2><a href={link('budget', { month: o.month })}>Adjust</a></div>
          {plan ? (
            <>
              <p className="muted">{money(used)} of {money(plan)} used{over.length > 0 && `, ${plural(over.length, 'category', 'categories')} over`}</p>
              <ul className="plain">
                {listed.map((c) => (
                  <li key={c.category_id}>
                    <a className="row between" href={link('transactions', { ...range, category: c.category_id })}>
                      <span>{c.category}</span>
                      <span className={c.actual > c.budget ? 'bad' : 'muted'}>
                        {c.actual > c.budget ? <><TriangleAlert size={13} aria-hidden /> {dollars(c.actual - c.budget)} over</> : `${dollars(c.budget - c.actual)} left`}
                      </span>
                    </a>
                    <Meter value={c.actual} budget={c.budget} expected={progress.complete ? 0 : elapsed} />
                  </li>
                ))}
              </ul>
            </>
          ) : <p className="muted">No budget for this month yet.</p>}
        </section>

        <section className="card">
          <h2>Where it went</h2>
          {o.merchants.length ? (
            <ul className="plain ranked">
              {o.merchants.map((m) => (
                <li key={m.merchant}>
                  <a className="row between" href={link('transactions', { ...range, q: m.merchant })}><span>{m.merchant}</span><span>{money(m.total)}</span></a>
                  <div className="share"><span style={{ width: `${(m.total / o.merchants[0].total) * 100}%` }} /></div>
                </li>
              ))}
            </ul>
          ) : <p className="muted">Nothing spent this month.</p>}
        </section>

        {movers.length > 0 && (
          <section className="card">
            <h2>What changed</h2>
            <p className="muted">Compared with the average of the months before</p>
            <ul className="plain">
              {movers.map((c) => (
                <li key={c.category_id ?? 'none'} className="row between">
                  <a href={link('transactions', { ...range, category: c.category_id ?? 'none' })}>{c.category}</a>
                  <span className={c.actual > c.average ? 'bad' : 'good'}>{c.actual > c.average ? '▲' : '▼'} {dollars(Math.abs(c.actual - c.average))}</span>
                </li>
              ))}
            </ul>
          </section>
        )}

        {o.unusual.length > 0 && (
          <section className="card">
            <h2>Larger than usual</h2>
            <ul className="plain">
              {o.unusual.map((u) => (
                <li key={u.id} className="row between">
                  <span><a href={link('transactions', { ...range, q: u.merchant })}>{u.merchant}</a> <span className="muted">{day(u.date)}</span></span>
                  <span>{money(u.amount)} <span className="muted">usually {dollars(u.usual)}</span></span>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </>
  )
}
