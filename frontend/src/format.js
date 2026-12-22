const whole = new Intl.NumberFormat('en-AU', { maximumFractionDigits: 0 })
const exact = new Intl.NumberFormat('en-AU', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const sign = (n) => (n < 0 ? '−' : '')

export const money = (cents) => `${sign(cents)}$${exact.format(Math.abs(cents) / 100)}`
export const dollars = (cents) => {
  const n = Math.round(Math.abs(cents) / 100)
  return `${n ? sign(cents) : ''}$${whole.format(n)}`
}
export const signed = (cents) => (cents > 0 ? '+' : '') + money(cents)

// "1,234.5" -> 123450. Null when it is not an amount.
export function toCents(text) {
  const s = String(text).replace(/[$,\s]/g, '')
  if (!s) return 0
  return /^-?\d*\.?\d*$/.test(s) && /\d/.test(s) ? Math.round(parseFloat(s) * 100) : null
}
export const fromCents = (c) => (c ? String(c / 100) : '')

const parse = (d) => new Date(d.length === 7 ? d + '-01T00:00' : d.slice(0, 10) + 'T00:00')
const show = (options) => {
  const f = new Intl.DateTimeFormat('en-AU', options)
  return (d) => (d ? f.format(parse(d)) : '')
}
export const day = show({ day: 'numeric', month: 'short', year: 'numeric' })
export const monthName = show({ month: 'long', year: 'numeric' })
export const monthShort = show({ month: 'short' })
export const monthTiny = show({ month: 'short', year: '2-digit' })

export function shiftMonth(month, by) {
  const n = Number(month.slice(0, 4)) * 12 + Number(month.slice(5, 7)) - 1 + by
  return `${Math.floor(n / 12)}-${String((n % 12) + 1).padStart(2, '0')}`
}
export const monthDays = (month) => ({ date_from: `${month}-01`, date_to: `${month}-${new Date(month.slice(0, 4), month.slice(5, 7), 0).getDate()}` })
export const plural = (n, one, many = one + 's') => `${whole.format(n)} ${n === 1 ? one : many}`
