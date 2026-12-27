import { useCallback, useEffect, useRef, useState } from 'react'

export type Tier = 'critical' | 'high' | 'interesting' | 'supporting' | 'low'
export interface Insight {
  id: string; item_id: string; line: number; start: number | null; page: number | null; also_at: number[]
  title: string; idea: string; simple: string; why: string; example: string; apply: string; quote: string
  category: string; subcategory: string; tags: string[]; tier: Tier
  importance: number; usefulness: number; novelty: number; score: number; read_seconds: number
  saved: boolean; highlighted: boolean; note: string; read_at: number | null; applied_at: number | null
  source?: { title: string; creator: string; kind: string; url: string }
}
export interface Row {
  id: string; kind: string; title: string; creator: string; url: string; duration: number | null; words: number
  folder: string; saved: boolean; status: 'queued' | 'processing' | 'waiting' | 'needs_file' | 'failed' | 'ready'
  stage: string; progress: number; message: string; created_at: number; run_at: number
  insights: number; core: number; read: number; read_seconds: number; value: number | null; marks: [number, number][]
}
export interface Action {
  id: string; item_id: string; insight_id: string | null; kind: 'action' | 'start' | 'stop' | 'experiment'
  text: string; detail: string; area: string; done_at: number | null; source?: string
}
export interface Item extends Row {
  brief: {
    about: string; why: string; gain: string; summary: string; value_score: number; value_reason: string
    takeaways: { text: string; insight: string | null }[]; reflections: string[]
    frameworks: { name: string; steps: string[]; insight: string | null }[]
  }
  notes: string; thoughts: string; meta: Record<string, any>; playable: boolean
  insight_list: Insight[]; actions: Action[]; cards: number; questions: number
}
export interface Me {
  id: string; email: string; name: string
  settings: { goals?: string[]; style?: string; difficulty?: string; length?: string; language?: string; minutes?: number; tz?: string; onboarded?: boolean }
  ready: { transcription: boolean; ai: boolean; meaning_search: boolean }
}
export interface Streak { days: number; best: number; today: boolean; week: { day: string; on: boolean }[] }
export interface Level { xp: number; level: number; name: string; next: string | null; to_next: number; progress: number }

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message) }
}

async function read(r: Response) {
  const d = await r.json().catch(() => null)
  if (r.ok) return d
  if (r.status === 401 && !r.url.endsWith('/login')) window.dispatchEvent(new Event('mv:signed-out'))
  const m = typeof d?.detail === 'string' ? d.detail : r.status === 422 ? 'Check what you entered and try again.' : `The server had a problem (${r.status}). Try again.`
  throw new ApiError(m, r.status)
}

export async function api<T = any>(path: string, body?: unknown, method?: string): Promise<T> {
  let r: Response
  try {
    r = await fetch('/api' + path, {
      method: method ?? (body === undefined ? 'GET' : 'POST'),
      headers: body === undefined ? {} : { 'content-type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch { throw new ApiError("Can't reach MindVault. Check your connection.", 0) }
  const d = await read(r)
  if (d?.xp) window.dispatchEvent(new CustomEvent('mv:xp', { detail: d.xp }))
  return d
}

/** Sends the file itself as the request body, with real upload progress. */
export function upload(path: string, file: File, onProgress: (p: number) => void): { done: Promise<any>; cancel: () => void } {
  const x = new XMLHttpRequest()
  const done = new Promise((ok, no) => {
    x.open('POST', `/api${path}?name=${encodeURIComponent(file.name)}`)
    x.setRequestHeader('content-type', 'application/octet-stream')
    x.upload.onprogress = e => e.lengthComputable && onProgress(e.loaded / e.total)
    x.onload = () => {
      let d: any = null
      try { d = JSON.parse(x.responseText) } catch { /* not JSON */ }
      x.status < 300 ? ok(d) : no(new ApiError(d?.detail ?? `The upload failed (${x.status}).`, x.status))
    }
    x.onerror = () => no(new ApiError('The upload was interrupted. Check your connection and try again.', 0))
    x.onabort = () => no(new ApiError('', -1))
    x.send(file)
  })
  return { done, cancel: () => x.abort() }
}

const cache = new Map<string, unknown>()
export const forget = () => cache.clear()

/** GET with the last answer shown instantly while a fresh one loads. */
export function useGet<T>(path: string | null, every = 0) {
  const [state, set] = useState<{ path: string | null; data?: T; error?: string }>({ path, data: path ? cache.get(path) as T : undefined })
  const live = useRef(path)
  live.current = path
  const load = useCallback(async () => {
    if (!path) return
    try {
      const data = await api<T>(path)
      cache.set(path, data)
      if (live.current === path) set({ path, data })
    } catch (e) {
      if (live.current === path) set(s => ({ path, data: s.path === path ? s.data : undefined, error: (e as Error).message }))
    }
  }, [path])
  useEffect(() => { void load() }, [load])
  useEffect(() => {
    if (!every) return
    const t = setInterval(() => { if (!document.hidden) void load() }, every)
    return () => clearInterval(t)
  }, [every, load])
  const mine = state.path === path
  return {
    data: mine ? state.data : path ? cache.get(path) as T | undefined : undefined,
    error: mine ? state.error : undefined, reload: load,
    mutate: (f: (d: T) => T) => set(s => { if (!s.data) return s; const data = f(s.data); if (path) cache.set(path, data); return { ...s, data } }),
  }
}

export const clock = (s: number) => {
  s = Math.floor(s)
  const p = (n: number) => String(n).padStart(2, '0')
  return s >= 3600 ? `${Math.floor(s / 3600)}:${p(Math.floor(s / 60) % 60)}:${p(s % 60)}` : `${Math.floor(s / 60)}:${p(s % 60)}`
}
export const span = (s: number) => {
  const m = Math.max(1, Math.round(s / 60))
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ''}`
}
export const plural = (n: number, w: string) => `${n.toLocaleString()} ${w}${n === 1 ? '' : 's'}`
export const active = (s: string) => s === 'queued' || s === 'processing' || s === 'waiting'
export const KIND: Record<string, string> = {
  youtube: 'YouTube', instagram: 'Instagram', podcast: 'Podcast', video: 'Video', audio: 'Audio',
  document: 'Document', image: 'Image', article: 'Article', text: 'Text', link: 'Link',
}
