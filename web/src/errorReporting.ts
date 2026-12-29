import type { App } from 'vue'

type Source = 'window' | 'unhandledrejection' | 'vue'
const knownErrors = new Set(['TypeError', 'RangeError', 'ReferenceError', 'SyntaxError', 'URIError', 'AggregateError'])

function scriptContext(win: Window, filename: string) {
  // Return fixed labels, never a host, document path, extension ID or message.
  try {
    const url = new URL(filename)
    if (['chrome-extension:', 'moz-extension:', 'safari-web-extension:'].includes(url.protocol)) return 'extension'
    if (url.protocol === 'http:' || url.protocol === 'https:') {
      return url.origin === win.location.origin ? 'same_origin' : 'external'
    }
  } catch { /* Missing or non-URL script location. */ }
  return 'unknown'
}

function locationOf(win: Window, error: unknown, event?: ErrorEvent) {
  // Prefer a matching full position. Some browsers supply a line with a zero or missing column.
  const stack = (error as Error | null)?.stack
  const lines = typeof stack === 'string' ? stack.slice(0, 8192).split('\n') : []
  if (event?.filename) lines.unshift(`${event.filename}:${event.lineno}:${event.colno}`)
  let partial: { asset: string; line: number } | undefined
  for (const line of lines) {
    const match = line.match(/^(?:\s*at\s+(?:[^()\n]*\()?|[^@\n]*@)?(https?:\/\/[^/\s]+)\/app\/assets\/([a-zA-Z0-9_-]{1,96}\.js):(\d{1,6})(?::(\d{1,7}))?\)?$/)
    if (!match || match[1] !== win.location.origin || !Number(match[3])) continue
    const frame = { asset: match[2], line: Number(match[3]) }
    if (Number(match[4])) return { ...frame, column: Number(match[4]) }
    partial ??= frame
  }
  if (partial) return partial
  return event ? { script_context: scriptContext(win, event.filename) } : {}
}

export function installErrorReporting(app: App, win: Window = window) {
  const previous = app.config.errorHandler
  const recent = new Map<string, number>()
  function report(source: Source, error: unknown, event?: ErrorEvent) {
    try {
      if (!win.navigator.onLine) return
      const { name, status } = (error ?? {}) as { name?: string; status?: number }
      // API failures are already handled server-side. Canceled requests are normal navigation.
      if (name === 'AbortError' || (typeof status === 'number' && status >= 400)) return
      const csrf = win.document.cookie.split('; ').find(item => item.startsWith('kc_csrf='))?.split('=')[1]
      if (!csrf) return
      const kind = name && knownErrors.has(name) ? name : 'Error'
      const body = JSON.stringify({ source, kind, ...locationOf(win, error, event) })
      const now = Date.now()
      for (const [key, when] of recent) if (now - when >= 60_000) recent.delete(key)
      if (recent.has(body) || recent.size >= 10) return
      recent.set(body, now)
      void win.fetch('/api/v1/diagnostics/web-error', {
        method: 'POST', credentials: 'same-origin', cache: 'no-store', referrerPolicy: 'origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf, 'Idempotency-Key': win.crypto.randomUUID() },
        body, keepalive: true,
      }).catch(() => {})
    } catch { /* Error handling must not cause another unhandled error. */ }
  }
  function onError(event: ErrorEvent) {
    if (event.error || event.filename) report('window', event.error, event)
  }
  function onRejection(event: PromiseRejectionEvent) {
    report('unhandledrejection', event.reason)
  }
  const onVueError: NonNullable<App['config']['errorHandler']> = (error, instance, info) => {
    report('vue', error)
    if (previous) previous(error, instance, info)
    else console.error('TroveDeck: Vue component error')
  }
  app.config.errorHandler = onVueError
  win.addEventListener('error', onError)
  win.addEventListener('unhandledrejection', onRejection)
  return () => {
    win.removeEventListener('error', onError)
    win.removeEventListener('unhandledrejection', onRejection)
    if (app.config.errorHandler === onVueError) app.config.errorHandler = previous
  }
}
