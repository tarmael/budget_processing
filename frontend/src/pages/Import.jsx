import { useRef, useState } from 'react'
import { CircleCheck, FileUp } from 'lucide-react'
import { call, change, link, useData } from '../api'
import { day, plural, signed } from '../format'
import { Field, Loaded, useAction } from '../ui'

const ROLES = [['date', 'Date'], ['description', 'Description'], ['amount', 'Amount (one column)'], ['debit', 'Money out'], ['credit', 'Money in'], ['balance', 'Balance']]

const send = (method, files, options, dryRun) => {
  const form = new FormData()
  files.forEach((f) => form.append('files', f))
  form.append('options', JSON.stringify(options))
  form.append('dry_run', String(dryRun))
  return (dryRun ? call : change)(method, '/imports', form)
}

export default function Import() {
  const [files, setFiles] = useState([])
  const [options, setOptions] = useState([])
  const [plan, setPlan] = useState(null)
  const [done, setDone] = useState(null)
  const [over, setOver] = useState(false)
  const [run, busy] = useAction()
  const request = useRef(0)
  const state = useData('/imports')

  const review = (nextFiles, nextOptions) => run(async () => {
    const mine = ++request.current
    const result = await send('POST', nextFiles, nextOptions, true)
    // A slower, older preview must not replace a newer one.
    if (mine !== request.current) return
    setPlan(result.files)
    setFiles(nextFiles)
    setOptions(nextOptions)
  })
  const choose = (list) => {
    const chosen = [...list]
    if (!chosen.length) return
    setDone(null)
    review(chosen, chosen.map(() => ({})))
  }
  const update = (i, patch) => review(files, options.map((o, k) => (k === i ? { ...o, ...patch } : o)))
  const include = (i, line, on) => setOptions(options.map((o, k) => (k === i ? { ...o, include: on ? [...(o.include || []), line] : (o.include || []).filter((l) => l !== line) } : o)))
  const reset = () => { setPlan(null); setFiles([]); setOptions([]) }
  const commit = () => run(async () => {
    setDone(await send('POST', files, options, false))
    reset()
  })
  const remove = (i) => {
    const rest = files.filter((_, k) => k !== i)
    if (rest.length) review(rest, options.filter((_, k) => k !== i))
    else reset()
  }

  const adding = plan?.reduce((s, f, i) => s + f.new + (options[i].include?.length || 0), 0)
  const unsorted = done?.files.reduce((s, f) => s + f.unmatched, 0)
  const blocked = plan?.some((f) => f.missing.length)
  return (
    <>
      <header className="page"><h1>Import</h1></header>
      {done && (
        <div className="notice success row between">
          <span><CircleCheck size={18} aria-hidden /> Added {plural(done.added, 'transaction')}.{unsorted > 0 && ` ${unsorted} without a category.`}</span>
          <span className="row">{unsorted > 0 && <a className="button" href={link('categories')}>Sort them</a>}<a className="button" href={link('overview')}>See overview</a></span>
        </div>
      )}
      {!plan ? (
        <label className={over ? 'drop over' : 'drop'} onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)} onDrop={(e) => { e.preventDefault(); setOver(false); choose(e.dataTransfer.files) }}>
          <FileUp size={32} aria-hidden />
          <strong>{busy ? 'Reading…' : 'Choose CSV files, or drop them here'}</strong>
          <span className="muted">From any bank, several at once. Transactions you already have are skipped.</span>
          <input type="file" accept=".csv,text/csv,.txt,.tsv" multiple disabled={busy} onChange={(e) => { choose(e.target.files); e.target.value = '' }} />
        </label>
      ) : (
        <>
          {plan.map((f, i) => <File key={files[i].name + i} f={f} options={options[i]} accounts={state.data?.accounts || []} update={(p) => update(i, p)} include={(l, on) => include(i, l, on)} remove={() => remove(i)} />)}
          <div className="savebar">
            <button className="primary" disabled={busy || blocked || !adding} onClick={commit}>{adding ? `Import ${plural(adding, 'transaction')}` : 'Nothing new to import'}</button>
            <button className="quiet" onClick={reset}>Cancel</button>
          </div>
        </>
      )}
      <Loaded from={state}>{(s) => <History state={s} />}</Loaded>
    </>
  )
}

function File({ f, options, accounts, update, include, remove }) {
  const [naming, setNaming] = useState(!accounts.length)
  const [name, setName] = useState(f.account_name)
  const layout = (patch) => update({ include: [], layout: { ...f.layout, ...patch } })
  return (
    <section className="card stack">
      <div className="row between"><h2>{f.filename}</h2><button className="quiet" onClick={remove}>Leave out</button></div>
      {f.imported_before && <p className="notice">You imported this exact file on {day(f.imported_before)}.</p>}
      <div className="row wrap">
        {naming ? (
          <Field label="Account name"><input value={name} onChange={(e) => setName(e.target.value)} onBlur={() => name.trim() && name !== f.account_name && update({ account_id: null, account_name: name.trim(), include: [] })} /></Field>
        ) : (
          <Field label="Account">
            <select value={f.account_id ?? ''} onChange={(e) => (e.target.value === 'new' ? (setNaming(true), setName('')) : update({ account_id: Number(e.target.value), account_name: null, include: [] }))}>
              {!f.account_id && <option value="">{f.account_name} (new)</option>}
              {accounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
              <option value="new">New account…</option>
            </select>
          </Field>
        )}
        {f.missing.length === 0 && (
          <dl className="counts">
            <div><dt>New</dt><dd>{f.new}</dd></div><div><dt>Already here</dt><dd>{f.duplicates}</dd></div>
            {f.possible_duplicates > 0 && <div><dt>To check</dt><dd>{f.possible_duplicates}</dd></div>}
            {f.from && <div><dt>Dates</dt><dd>{day(f.from)} – {day(f.to)}</dd></div>}
          </dl>
        )}
      </div>
      {f.missing.length > 0 && <p className="notice error">Choose which column holds the {f.missing.join(', ')}. Budgie will remember it for this bank.</p>}
      <details open={f.missing.length > 0 || undefined}>
        <summary>Columns</summary>
        <div className="row wrap">
          {ROLES.map(([role, label]) => (
            <Field key={role} label={label}>
              <select value={f.layout[role] ?? ''} onChange={(e) => layout({ [role]: e.target.value === '' ? null : Number(e.target.value) })}><option value="">Not in this file</option>{f.columns.map((c, k) => <option key={k} value={k}>{c || `Column ${k + 1}`}</option>)}</select>
            </Field>
          ))}
          <Field label="Dates are"><select value={f.layout.date_order} onChange={(e) => layout({ date_order: e.target.value })}><option value="dmy">Day first</option><option value="mdy">Month first</option></select></Field>
        </div>
        <label className="tick"><input type="checkbox" checked={f.layout.flip_sign} onChange={(e) => layout({ flip_sign: e.target.checked })} />Purchases are positive numbers in this file</label>
        <div className="scroll"><table><thead><tr>{f.columns.map((c, k) => <th key={k}>{c}</th>)}</tr></thead><tbody>{f.sample.map((r, k) => <tr key={k}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>)}</tbody></table></div>
      </details>
      {f.possible_rows.length > 0 && (
        <details open>
          <summary>{plural(f.possible_rows.length, 'transaction')} to check</summary>
          <p className="muted">You already have one with the same date, description and amount, but a different balance or account. Tick any that are separate transactions.</p>
          <Rows rows={f.possible_rows} picked={options.include || []} onPick={include} />
        </details>
      )}
      {f.new_rows.length > 0 && <details><summary>New transactions{f.new > f.new_rows.length && ` (first ${f.new_rows.length})`}</summary><Rows rows={f.new_rows} /></details>}
      {f.error_count > 0 && (
        <details><summary>{plural(f.error_count, 'line')} left out</summary><ul>{f.errors.map((e) => <li key={e.line}>Line {e.line}: {e.reason}</li>)}</ul></details>
      )}
    </section>
  )
}

function Rows({ rows, picked, onPick }) {
  return (
    <div className="scroll"><table><tbody>{rows.map((r) => (
      <tr key={r.line}>
        {onPick && <td className="check"><input type="checkbox" aria-label={`Import ${r.description}`} checked={picked.includes(r.line)} onChange={(e) => onPick(r.line, e.target.checked)} /></td>}
        <td className="nowrap">{day(r.date)}</td><td className="wide">{r.description}</td><td>{r.category || <span className="muted">No category</span>}</td><td className="num">{signed(r.amount)}</td>
      </tr>
    ))}</tbody></table></div>
  )
}

function History({ state }) {
  const [run, busy] = useAction()
  if (!state.accounts.length) return null
  const undo = (i) => window.confirm(`Remove the ${plural(i.added, 'transaction')} added by ${i.filename}? Categories and notes you set on them go too. You can import the file again.`) && run(() => change('DELETE', `/imports/${i.id}`), (r) => `Removed ${plural(r.removed, 'transaction')}.`)
  return (
    <>
      <section className="card">
        <h2>What you have</h2>
        <div className="table-wrap flat"><table>
          <thead><tr><th>Account</th><th className="num">Transactions</th><th>From</th><th>To</th><th>Next export from</th></tr></thead>
          <tbody>{state.accounts.map((a) => <tr key={a.id}><td><a href={link('transactions', { account_id: a.id })}>{a.name}</a></td><td className="num">{a.count}</td><td>{day(a.first_date)}</td><td>{day(a.last_date)}</td><td>{day(a.export_from)}</td></tr>)}</tbody>
        </table></div>
      </section>
      {state.imports.length > 0 && (
        <section className="card">
          <h2>Past imports</h2>
          <div className="table-wrap flat"><table>
            <thead><tr><th>File</th><th>Account</th><th>Imported</th><th className="num">Added</th><th className="num">Skipped</th><th /></tr></thead>
            <tbody>{state.imports.map((i) => <tr key={i.id}><td className="wide"><a href={link('transactions', { import_id: i.id })}>{i.filename}</a></td><td>{i.account_name}</td><td>{day(i.created_at)}</td><td className="num">{i.added}</td><td className="num">{i.skipped}</td><td className="num"><button disabled={busy} onClick={() => undo(i)}>Undo</button></td></tr>)}</tbody>
          </table></div>
        </section>
      )}
    </>
  )
}
