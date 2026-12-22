import { useCallback, useEffect, useState, useSyncExternalStore } from 'react'

let onSignedOut = () => {}
export const setSignedOutHandler = (fn) => { onSignedOut = fn }

export async function call(method, path, body) {
  const headers = { 'X-Budgie': '1' }
  const form = body instanceof FormData
  if (body && !form) headers['Content-Type'] = 'application/json'
  let res
  try {
    res = await fetch('/api' + path, { method, headers, body: form ? body : body && JSON.stringify(body) })
  } catch {
    throw new Error('Budgie could not be reached. Check that it is still running.')
  }
  const isJson = res.status !== 204 && res.headers.get('content-type')?.includes('json')
  const data = isJson ? await res.json() : null
  if (!res.ok) {
    if (res.status === 401 && path !== '/login') onSignedOut()
    const detail = data?.detail
    throw new Error(typeof detail === 'string' ? detail : Array.isArray(detail) ? detail[0].msg : 'Something went wrong.')
  }
  return data
}

// Pages show what they last loaded straight away and refresh behind it. Any change marks
// everything stale, since one edit can move totals on every page.
const cache = new Map()
let version = 0
const listeners = new Set()

function subscribe(fn) {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

export function changed() {
  version += 1
  listeners.forEach((fn) => fn())
}

export function clearCache() {
  cache.clear()
  changed()
}

export function useData(path) {
  const current = useSyncExternalStore(subscribe, () => version)
  const [state, setState] = useState({ path: null })
  useEffect(() => {
    if (!path || cache.get(path)?.version === current) return
    let live = true
    call('GET', path).then(
      (data) => {
        cache.set(path, { data, version: current })
        if (live) setState({ path, stamp: current })
      },
      (error) => live && setState({ path, error: error.message, stamp: current }),
    )
    return () => { live = false }
  }, [path, current])
  const error = state.path === path && state.stamp === current ? state.error : undefined
  return { data: path ? cache.get(path)?.data : undefined, error }
}

export async function change(method, path, body) {
  const result = await call(method, path, body)
  changed()
  return result
}

export function query(params) {
  const q = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '' && v !== false) q.set(k, v)
  })
  const s = q.toString()
  return s ? '?' + s : ''
}

const subscribeHash = (fn) => {
  window.addEventListener('hashchange', fn)
  return () => window.removeEventListener('hashchange', fn)
}

export const link = (page, params = {}) => `#/${page}${query(params)}`

export function useRoute() {
  const hash = useSyncExternalStore(subscribeHash, () => window.location.hash)
  const [page, search] = hash.replace(/^#\/?/, '').split('?')
  const params = Object.fromEntries(new URLSearchParams(search || ''))
  const go = useCallback((to, p, replace) => {
    const url = link(to, p)
    if (replace) {
      window.history.replaceState(null, '', url)
      window.dispatchEvent(new HashChangeEvent('hashchange'))
    } else window.location.hash = url
  }, [])
  return { page: page || 'overview', params, go }
}
