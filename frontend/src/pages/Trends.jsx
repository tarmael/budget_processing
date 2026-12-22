import { link, query, useData } from '../api'
import { MonthColumns } from '../charts'
import { dollars, monthDays, monthTiny, shiftMonth } from '../format'
import { Loaded } from '../ui'

function presets(last, fyStart) {
  const [y, m] = last.split('-').map(Number)
  const pad = (n) => String(n).padStart(2, '0')
  const fyFirst = `${m >= fyStart ? y : y - 1}-${pad(fyStart)}`
  const fyName = (first) => { const s = Number(first.slice(0, 4)); return fyStart === 1 ? String(s) : `FY ${s}/${String(s + 1).slice(2)}` }
  const before = shiftMonth(fyFirst, -12)
  return {
    '12': ['Last 12 months', shiftMonth(last, -11), last],
    '6': ['Last 6 months', shiftMonth(last, -5), last],
    '3': ['Last 3 months', shiftMonth(last, -2), last],
    fy: [fyName(fyFirst), fyFirst, last],
    lastfy: [fyName(before), before, shiftMonth(before, 11)],
  }
}

export default function Trends({ route, user }) {
  const overview = useData('/overview')
  return (
    <Loaded from={overview}>
      {(o) => o.empty ? <p className="notice">Trends appear once you <a href={link('import')}>import a CSV</a>.</p>
        : <Report o={o} user={user} route={route} />}
    </Loaded>
  )
}

function Report({ o, user, route }) {
  const { params, go } = route
  const options = presets(o.last_month, user.fy_start_month)
  const chosen = options[params.range] ? params.range : '12'
  const [, first, last] = options[chosen]
  const kind = params.kind === 'income' ? 'income' : 'expense'
  const from = useData('/trends' + query({ first, last }))
  const length = (Number(last.slice(0, 4)) - Number(first.slice(0, 4))) * 12 + Number(last.slice(5)) - Number(first.slice(5)) + 1
  const priorLast = shiftMonth(first, -1)
  const priorFirst = shiftMonth(first, -length)
  // Comparing only makes sense when the earlier stretch is covered by statements.
  const comparable = priorFirst >= o.first_month
  const prior = useData(comparable ? '/trends' + query({ first: priorFirst, last: priorLast }) : null)
  const set = (patch) => go('trends', { ...params, ...patch }, true)
  return (
    <>
      <header className="page">
        <h1>Trends</h1>
        <div className="row">
          <select aria-label="Period" value={chosen} onChange={(e) => set({ range: e.target.value })}>{Object.entries(options).map(([k, [name]]) => <option key={k} value={k}>{name}</option>)}</select>
          <select aria-label="Show" value={kind} onChange={(e) => set({ kind: e.target.value, category: '' })}><option value="expense">Spending</option><option value="income">Income</option></select>
        </div>
      </header>
      <Loaded from={from}>
        {(t) => {
          const rows = t.categories.filter((c) => c.kind === kind)
          const picked = rows.find((c) => String(c.category_id) === params.category)
          const totals = t.totals.map((m) => (kind === 'income' ? m.income : m.expenses))
          const values = picked ? picked.values : totals
          // Averages leave out a last month that the statements only partly cover.
          const partial = o.budget.progress.complete ? null : o.last_month
          const inData = t.months.map((m) => m >= o.first_month && m <= o.last_month)
          const whole = inData.map((yes, i) => yes && t.months[i] !== partial)
          const covered = whole.some(Boolean) ? whole : inData
          const average = (list) => list.reduce((s, v, i) => s + (covered[i] ? v : 0), 0) / (covered.filter(Boolean).length || 1)
          const total = totals.reduce((a, b) => a + b, 0)
          const max = Math.max(1, ...rows.flatMap((c) => c.values))
          const earlier = (c) => prior.data?.categories.find((p) => p.kind === kind && p.category_id === c.category_id)?.total || 0
          const name = picked?.category || (kind === 'income' ? 'All income' : 'All spending')
          return (
            <>
              <section className="card">
                <div className="row between"><h2>{name} by month</h2>{picked && <button className="quiet" onClick={() => set({ category: '' })}>Show all</button>}</div>
                <MonthColumns label={`${name} by month`} months={t.months} series={[{ name, color: kind === 'income' ? 'var(--series-1)' : 'var(--series-2)', values }]}
                  reference={{ name: 'Average', value: Math.round(average(values)) }}
                  onSelect={(m) => go('transactions', { ...monthDays(m), kind, category: picked?.category_id ?? '' })} />
              </section>
              <section className="card">
                <h2>By category</h2>
                <p className="muted">Stronger colour means more. Choose a category to chart it, or an amount to see its transactions.</p>
                <div className="table-wrap flat">
                  <table className="matrix">
                    <thead><tr><th>Category</th>{t.months.map((m) => <th key={m} className="num">{monthTiny(m)}</th>)}<th className="num">Total</th><th className="num">A month</th>{comparable && <th className="num">On period before</th>}</tr></thead>
                    <tbody>
                      {rows.map((c) => {
                        const diff = c.total - earlier(c)
                        return (
                          <tr key={c.category_id ?? 'none'} className={picked === c ? 'picked' : undefined}>
                            <td>{c.category_id ? <button className="linkish" onClick={() => set({ category: c.category_id })}>{c.category}</button> : c.category}</td>
                            {c.values.map((v, i) => (
                              <td key={t.months[i]} className="num cell" style={{ '--heat': `${Math.round(Math.sqrt(v / max) * 45)}%` }}>
                                {v ? <a href={link('transactions', { ...monthDays(t.months[i]), kind, category: c.category_id ?? 'none' })}>{dollars(v)}</a> : ''}
                              </td>
                            ))}
                            <td className="num"><strong>{dollars(c.total)}</strong></td><td className="num">{dollars(average(c.values))}</td>
                            {comparable && <td className="num">{prior.data && <span className={(diff > 0) === (kind === 'income') ? 'good' : 'bad'}>{diff >= 0 ? '▲' : '▼'} {dollars(Math.abs(diff))}</span>}</td>}
                          </tr>
                        )
                      })}
                    </tbody>
                    <tfoot><tr><td>Total</td>{totals.map((v, i) => <td key={t.months[i]} className="num">{dollars(v)}</td>)}<td className="num">{dollars(total)}</td><td className="num">{dollars(average(totals))}</td>{comparable && <td />}</tr></tfoot>
                  </table>
                </div>
              </section>
            </>
          )
        }}
      </Loaded>
    </>
  )
}
