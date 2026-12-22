import { useCallback, useContext, createContext, useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, X } from 'lucide-react'
import { monthName, shiftMonth } from './format'
import { useData } from './api'

const ToastContext = createContext(() => {})
export const useToast = () => useContext(ToastContext)

export function ToastProvider({ children }) {
  const [toast, setToast] = useState(null)
  const timer = useRef()
  const show = useCallback((text, { error = false, undo } = {}) => {
    clearTimeout(timer.current)
    setToast({ text, error, undo })
    timer.current = setTimeout(() => setToast(null), undo || error ? 8000 : 3500)
  }, [])
  return (
    <ToastContext.Provider value={show}>
      {children}
      <div className="toast-area" role="status" aria-live="polite">
        {toast && (
          <div className={toast.error ? 'toast error' : 'toast'}>
            <span>{toast.text}</span>
            {toast.undo && <button onClick={() => { setToast(null); toast.undo() }}>Undo</button>}
            <button className="icon" aria-label="Dismiss" onClick={() => setToast(null)}><X size={16} /></button>
          </div>
        )}
      </div>
    </ToastContext.Provider>
  )
}

// Runs an action, reports failure, and tells the caller whether it worked.
export function useAction() {
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const run = useCallback(async (fn, done, options) => {
    setBusy(true)
    try {
      const result = await fn()
      const message = typeof done === 'function' ? done(result) : done
      if (message) toast(message, options)
      return true
    } catch (e) {
      toast(e.message, { error: true })
      return false
    } finally {
      setBusy(false)
    }
  }, [toast])
  return [run, busy]
}

export function Loaded({ from, children }) {
  if (from.data !== undefined) return children(from.data)
  if (from.error) return <p className="notice error">{from.error}</p>
  return <p className="muted loading">Loading…</p>
}

export function Dialog({ title, onClose, children }) {
  const ref = useRef()
  useEffect(() => { ref.current.showModal() }, [])
  return (
    <dialog ref={ref} onClose={onClose} onClick={(e) => e.target === ref.current && ref.current.close()}>
      <div className="dialog-body">
        <div className="row between">
          <h2>{title}</h2>
          <button className="icon" aria-label="Close" onClick={() => ref.current.close()}><X size={18} /></button>
        </div>
        {children}
      </div>
    </dialog>
  )
}

export function MonthPicker({ month, onChange, min, max }) {
  return (
    <div className="month-picker">
      <button className="icon" aria-label="Previous month" disabled={min && month <= min} onClick={() => onChange(shiftMonth(month, -1))}><ChevronLeft size={18} /></button>
      <strong>{monthName(month)}</strong>
      <button className="icon" aria-label="Next month" disabled={max && month >= max} onClick={() => onChange(shiftMonth(month, 1))}><ChevronRight size={18} /></button>
    </div>
  )
}

export function CategorySelect({ value, onChange, placeholder = 'Choose a category', none, label = 'Category', ...rest }) {
  const { data = [] } = useData('/categories')
  return (
    <select aria-label={label} value={value ?? ''} onChange={(e) => onChange(e.target.value)} {...rest}>
      <option value="">{placeholder}</option>
      {none && <option value="none">Uncategorised</option>}
      {data.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
    </select>
  )
}

export function Field({ label, hint, children }) {
  return <label className="field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>
}

export function Empty({ title, children }) {
  return <div className="empty"><h2>{title}</h2>{children}</div>
}
