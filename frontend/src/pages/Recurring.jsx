import { link, useData } from '../api'
import { day, dollars, money } from '../format'
import { Empty, Loaded } from '../ui'

export default function Recurring() {
  const from = useData('/recurring')
  return (
    <>
      <header className="page"><h1>Recurring</h1></header>
      <Loaded from={from}>
        {(all) => {
          if (!all.length) return <Empty title="Nothing regular found yet"><p>Subscriptions, bills and pay appear here after three regular payments.</p></Empty>
          const active = (kind) => all.filter((r) => r.kind === kind && r.active)
          const yearly = active('expense').reduce((s, r) => s + r.yearly, 0)
          return (
            <>
              <section className="tiles">
                <div className="card tile"><span className="muted">Regular payments</span><strong className="figure">{dollars(yearly / 12)}</strong><small className="muted">a month on average</small></div>
                <div className="card tile"><span className="muted">Over a year</span><strong className="figure">{dollars(yearly)}</strong></div>
              </section>
              <Table title="Bills and subscriptions" rows={active('expense')} />
              <Table title="Income" rows={active('income')} />
              <Table title="Seem to have stopped" rows={all.filter((r) => !r.active)} stopped />
            </>
          )
        }}
      </Loaded>
    </>
  )
}

function Table({ title, rows, stopped }) {
  if (!rows.length) return null
  return (
    <section className="card">
      <h2>{title}</h2>
      <div className="table-wrap flat">
        <table>
          <thead><tr><th>Name</th><th>Category</th><th>How often</th><th className="num">Usual amount</th><th className="num">A year</th><th>{stopped ? 'Last seen' : 'Next expected'}</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.merchant + r.kind}>
              <td><a href={link('transactions', { q: r.merchant, kind: r.kind })}>{r.merchant}</a></td>
              <td>{r.category || <span className="muted">Uncategorised</span>}</td>
              <td className="capital">{r.cadence}</td>
              <td className="num">{money(r.typical)}{r.change !== 0 && <small className={(r.change > 0) === (r.kind === 'income') ? 'good' : 'bad'}>{r.change > 0 ? 'up' : 'down'} {money(Math.abs(r.change))} last time</small>}</td>
              <td className="num">{dollars(r.yearly)}</td>
              <td className="nowrap">{day(stopped ? r.last_date : r.next_date)}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    </section>
  )
}
