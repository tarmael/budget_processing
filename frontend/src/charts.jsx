import { useEffect, useRef, useState } from 'react'
import { dollars, monthName, monthShort, monthTiny } from './format'

function useWidth() {
  const ref = useRef()
  const [width, setWidth] = useState(0)
  useEffect(() => {
    const seen = new ResizeObserver(([e]) => setWidth(e.contentRect.width))
    seen.observe(ref.current)
    return () => seen.disconnect()
  }, [])
  return [ref, width]
}

function ticks(max) {
  if (max <= 0) return [0]
  const raw = max / 4
  const unit = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((n) => n * unit).find((n) => n >= raw)
  const out = []
  for (let v = 0; v < max + step; v += step) out.push(v)
  return out
}

const axisLabel = (cents, compact) =>
  compact && cents ? `$${+(cents / 100000).toFixed(1)}K` : dollars(cents)

// A column with a rounded top, square on the baseline.
function column(x, y, w, h) {
  const r = Math.min(4, w / 2, h)
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`
}

/** Monthly columns, one per series. `reference` draws a dashed line such as a budget. */
export function MonthColumns({ months, series, reference, onSelect, label, height = 220 }) {
  const [ref, width] = useWidth()
  const [hover, setHover] = useState(null)
  const max = Math.max(1, reference?.value || 0, ...series.flatMap((s) => s.values))
  const marks = ticks(max)
  const top = marks[marks.length - 1]
  const compact = top >= 1000000
  const left = 52
  const bottom = 24
  const inner = height - bottom - 8
  const band = Math.max(0, width - left) / months.length
  const y = (v) => 8 + inner * (1 - v / top)
  const bar = Math.max(2, Math.min(24, (band * 0.7 - 2 * (series.length - 1)) / series.length))
  const group = bar * series.length + 2 * (series.length - 1)
  const every = Math.ceil(44 / Math.max(band, 1))
  const spansYears = months.length > 12
  return (
    <figure className="chart" ref={ref}>
      {series.length > 1 && (
        <figcaption className="legend">
          {series.map((s) => <span key={s.name}><i style={{ background: s.color }} />{s.name}</span>)}
        </figcaption>
      )}
      {width > 0 && (
        <svg width={width} height={height} role="group" aria-label={label} onPointerLeave={() => setHover(null)}>
          {marks.map((v) => (
            <g key={v}>
              <line x1={left} x2={width} y1={y(v)} y2={y(v)} className="grid" />
              <text x={left - 8} y={y(v) + 4} textAnchor="end">{axisLabel(v, compact)}</text>
            </g>
          ))}
          {months.map((m, i) => {
            const x = left + band * i
            const text = `${monthName(m)}: ${series.map((s) => `${s.name} ${dollars(s.values[i])}`).join(', ')}`
            return (
              <g
                key={m} className={onSelect ? 'band clickable' : 'band'} tabIndex={0} role={onSelect ? 'button' : 'img'} aria-label={text}
                onPointerMove={() => setHover(i)} onFocus={() => setHover(i)} onBlur={() => setHover(null)}
                onClick={() => onSelect?.(m)} onKeyDown={(e) => e.key === 'Enter' && onSelect?.(m)}
              >
                <rect x={x} y={8} width={band} height={inner} className={hover === i ? 'hit on' : 'hit'} />
                {series.map((s, k) => s.values[i] > 0 && (
                  <path key={s.name} fill={s.color} d={column(x + (band - group) / 2 + k * (bar + 2), y(s.values[i]), bar, y(0) - y(s.values[i]))} />
                ))}
                {i % every === 0 && <text x={x + band / 2} y={height - 6} textAnchor="middle">{spansYears ? monthTiny(m) : monthShort(m)}</text>}
              </g>
            )
          })}
          {reference?.value > 0 && (
            <g pointerEvents="none">
              <line x1={left} x2={width} y1={y(reference.value)} y2={y(reference.value)} className="reference" />
              <text x={width} y={y(reference.value) - 6} textAnchor="end" className="halo">{reference.name} {dollars(reference.value)}</text>
            </g>
          )}
        </svg>
      )}
      {hover !== null && width > 0 && (
        <div className="tooltip" style={{ left: Math.min(Math.max(left + band * (hover + 0.5), 85), width - 85) }}>
          <div>{monthName(months[hover])}</div>
          {series.map((s) => <div key={s.name}><i style={{ background: s.color }} /><strong>{dollars(s.values[hover])}</strong> {s.name}</div>)}
          {reference?.value > 0 && <div><strong>{dollars(reference.value)}</strong> {reference.name}</div>}
        </div>
      )}
    </figure>
  )
}

/** Spending against a budget. The bar changes colour and wording together. */
export function Meter({ value, budget, expected }) {
  const share = budget ? value / budget : 0
  const state = share > 1 ? 'over' : share > 0.9 ? 'near' : 'ok'
  return (
    <div className={`meter ${state}`} role="meter" aria-valuemin={0} aria-valuemax={budget} aria-valuenow={Math.min(value, budget)} aria-valuetext={`${dollars(value)} of ${dollars(budget)}`}>
      <span style={{ width: `${Math.min(share, 1) * 100}%` }} />
      {expected > 0 && expected < 1 && <i style={{ left: `${expected * 100}%` }} title="Where even spending would be by now" />}
    </div>
  )
}
