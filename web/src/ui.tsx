import { ArrowLeft, Bookmark, Check, ChevronDown, Copy, Highlighter, X } from 'lucide-react'
import { createContext, useContext, useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { KIND, active, api, clock, plural, span, type Insight, type Row } from './api'

// ---------- navigation ----------
export const go = (to: string, replace = false) => {
  history[replace ? 'replaceState' : 'pushState']({ inApp: true }, '', to)
  window.dispatchEvent(new Event('mv:nav'))
}
export const back = (fallback = '/') => (history.state?.inApp ? history.back() : go(fallback, true))
export function A({ to, children, className, label }: { to: string; children: ReactNode; className?: string; label?: string }) {
  return <a href={to} className={className} aria-label={label} onClick={e => {
    if (e.metaKey || e.ctrlKey || e.shiftKey) return
    e.preventDefault(); go(to)
  }}>{children}</a>
}

// ---------- messages ----------
const Say = createContext<(m: string) => void>(() => {})
export const useSay = () => useContext(Say)
export function Messages({ children }: { children: ReactNode }) {
  const [msg, setMsg] = useState<{ text: string; n: number } | null>(null)
  const [xp, setXp] = useState<{ sum: number; n: number } | null>(null)
  useEffect(() => { if (!msg) return; const t = setTimeout(() => setMsg(null), 4000); return () => clearTimeout(t) }, [msg])
  useEffect(() => { if (!xp) return; const t = setTimeout(() => setXp(null), 1800); return () => clearTimeout(t) }, [xp])
  useEffect(() => {
    const f = (e: Event) => setXp(x => ({ sum: (x?.sum ?? 0) + (e as CustomEvent).detail, n: (x?.n ?? 0) + 1 }))
    window.addEventListener('mv:xp', f)
    return () => window.removeEventListener('mv:xp', f)
  }, [])
  return <Say.Provider value={text => setMsg(m => ({ text, n: (m?.n ?? 0) + 1 }))}>
    {children}
    <div className="messages" aria-live="polite">
      {xp && <span key={xp.n} className="xp-pop">+{xp.sum} XP</span>}
      {msg && <div key={'m' + msg.n} className="toast">{msg.text}</div>}
    </div>
  </Say.Provider>
}

// ---------- pieces ----------
export function Page({ title, children, action, up }: { title?: ReactNode; children: ReactNode; action?: ReactNode; up?: string }) {
  return <main className="page">
    {(title || up || action) && <header className={'page-head' + (up ? ' has-back' : '')}>
      {up && <button className="icon-btn" aria-label="Back" onClick={() => back(up)}><ArrowLeft /></button>}
      {title && <h1>{title}</h1>}
      {action}
    </header>}
    {children}
  </main>
}

export function Sheet({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => { ref.current?.showModal() }, [])
  return <dialog ref={ref} className="sheet" onClose={onClose} onClick={e => e.target === ref.current && ref.current?.close()} aria-label={title}>
    <div className="sheet-in">
      <header><h2>{title}</h2><button className="icon-btn" aria-label="Close" onClick={() => ref.current?.close()}><X /></button></header>
      {children}
    </div>
  </dialog>
}

export const Bar = ({ value, label }: { value: number; label: string }) =>
  <div className="bar" role="progressbar" aria-label={label} aria-valuenow={Math.round(value * 100)} aria-valuemin={0} aria-valuemax={100}>
    <i style={{ width: `${Math.min(100, value * 100)}%` }} /></div>

export const Loading = () => <div className="loading" role="status"><i /><i /><i /><span className="sr">Loading</span></div>
export const Problem = ({ text, retry }: { text: string; retry?: () => void }) =>
  <div className="problem" role="alert"><p>{text}</p>{retry && <button className="btn" onClick={retry}>Try again</button>}</div>

export function Choice<T extends string | number>({ options, value, onChange, label }: { options: [T, string][]; value: T; onChange: (v: T) => void; label: string }) {
  return <div className="choice" role="radiogroup" aria-label={label}>
    {options.map(([v, t]) => <button key={v} role="radio" aria-checked={v === value} onClick={() => onChange(v)}>{t}</button>)}
  </div>
}

/** The whole source as one line; each mark is a key insight at the moment it happens. */
export function Strip({ marks, big, onPick, labels }: { marks: [number, number][]; big?: boolean; onPick?: (i: number) => void; labels?: string[] }) {
  return <div className={'strip' + (big ? ' big' : '')} aria-hidden={!onPick}>
    {marks.map(([at, top], i) => {
      const style: CSSProperties = { left: `${at * 100}%` }
      return onPick
        ? <button key={i} className={top ? 'top' : ''} style={style} onClick={() => onPick(i)} aria-label={labels?.[i]} />
        : <i key={i} className={top ? 'top' : ''} style={style} />
    })}
  </div>
}

export function facts(r: Row): string {
  const size = r.duration ? span(r.duration) : r.words ? `${r.words.toLocaleString()} words` : ''
  return [r.creator, KIND[r.kind] ?? r.kind, size].filter(Boolean).join(', ')
}

export function ItemRow({ r }: { r: Row }) {
  return <A to={`/item/${r.id}`} className="item-row">
    <h3>{r.title}</h3>
    <p className="muted">{facts(r)}</p>
    {r.status === 'ready' ? <>
      <Strip marks={r.marks} />
      <p className="item-sum">
        <span>{r.core ? `${plural(r.core, 'key insight')} in ${span(r.read_seconds)}` : plural(r.insights, 'insight')}</span>
        <span className="muted">{r.read >= r.core && r.core ? 'All read' : r.read ? `${r.read} read` : 'New'}</span>
      </p>
    </> : active(r.status) ? <>
      <Bar value={r.progress} label="Processing" />
      <p className="muted">{r.status === 'waiting' ? 'Paused, will resume by itself' : r.message || 'Waiting to start'}</p>
    </> : <p className="warn">{r.status === 'needs_file' ? 'Needs a file or transcript from you' : 'Processing failed. Open to see why.'}</p>}
  </A>
}

export function When({ i, onSeek }: { i: Insight; onSeek?: (i: Insight, at: number) => void }) {
  const at = i.start
  const yt = i.source?.kind === 'youtube' ? i.source.url : ''
  if (at === null) return i.page ? <button className="when" onClick={() => onSeek ? onSeek(i, 0) : go(`/item/${i.item_id}?line=${i.line}`)}>Page {i.page}</button> : null
  if (yt && !onSeek) return <a className="when" href={`${yt}&t=${Math.floor(at)}s`} target="_blank" rel="noreferrer">{clock(at)}</a>
  return <button className="when" onClick={() => onSeek ? onSeek(i, at) : go(`/item/${i.item_id}?line=${i.line}`)}>{clock(at)}</button>
}

export async function copyText(t: string, say: (m: string) => void) {
  try { await navigator.clipboard.writeText(t); say('Copied') } catch { say("Copying isn't allowed here. Select the text instead.") }
}

export function InsightRow({ i, onChange, onSeek, open: startOpen, showSource, id }: {
  i: Insight; onChange?: (i: Insight) => void; onSeek?: (i: Insight, at: number) => void; open?: boolean; showSource?: boolean; id?: string
}) {
  const [open, setOpen] = useState(!!startOpen)
  const [x, setX] = useState(i)
  const [noting, setNoting] = useState(false)
  const [note, setNote] = useState(i.note)
  const say = useSay()
  useEffect(() => setX(i), [i])
  useEffect(() => { if (startOpen) setOpen(true) }, [startOpen])
  useEffect(() => { // open for a few seconds counts as read; a glance doesn't
    if (!open) return
    const t = setTimeout(() => {
      api(`/insights/${i.id}/read`, {}).then(() => {
        if (!i.read_at) { const n = { ...x, read_at: Date.now() / 1000 }; setX(n); onChange?.(n) }
      }).catch(() => {})
    }, 3000)
    return () => clearTimeout(t)
  }, [open, i.id])
  const patch = async (p: Record<string, unknown>, done?: string) => {
    try {
      const { insight } = await api(`/insights/${i.id}`, p, 'PATCH')
      const n = { ...insight, source: x.source }
      setX(n); onChange?.(n); if (done) say(done)
    } catch (e) { say((e as Error).message) }
  }
  return <article id={id} className={`insight ${x.tier}${open ? ' open' : ''}${x.highlighted ? ' lit' : ''}${x.read_at ? ' read' : ''}`}>
    <button className="insight-head" aria-expanded={open} onClick={() => setOpen(!open)}>
      <span className="insight-title">{x.title}</span>
      <ChevronDown aria-hidden />
    </button>
    <p className="insight-sub">
      <When i={x} onSeek={onSeek} />
      {showSource && x.source ? <A to={`/item/${x.item_id}`} className="quiet">{x.source.title}</A> : <span>{x.subcategory || x.category}</span>}
      {!x.read_at && !open && <span className="new">New</span>}
      {x.applied_at && <span className="good">Applied</span>}
    </p>
    {open && <div className="insight-body">
      <p className="idea">{x.idea}</p>
      {x.quote && <blockquote>“{x.quote}”</blockquote>}
      {x.simple && <section><h4>In simple words</h4><p>{x.simple}</p></section>}
      {x.why && <section><h4>Why it matters</h4><p>{x.why}</p></section>}
      {x.example && <section><h4>Example from the source</h4><p>{x.example}</p></section>}
      {x.apply && <section className="apply"><h4>How I can apply this</h4><p>{x.apply}</p><small>Suggested by AI</small></section>}
      <p className="score">Usefulness {x.usefulness} of 100. {x.also_at.length > 0 && `Also said at ${x.also_at.map(clock).join(', ')}.`}</p>
      {x.note && !noting && <button className="my-note" onClick={() => setNoting(true)}><b>My note</b>{x.note}</button>}
      {noting && <form className="note-form" onSubmit={e => { e.preventDefault(); void patch({ note }, 'Note saved'); setNoting(false) }}>
        <textarea autoFocus value={note} onChange={e => setNote(e.target.value)} aria-label="My note" placeholder="What does this mean for you?" rows={3} />
        <div className="row"><button className="btn primary">Save note</button><button type="button" className="btn" onClick={() => { setNoting(false); setNote(x.note) }}>Cancel</button></div>
      </form>}
      <div className="tools">
        <button className={'btn small' + (x.applied_at ? ' on' : '')} aria-pressed={!!x.applied_at} onClick={() => patch({ applied: !x.applied_at })}><Check />{x.applied_at ? 'Applied' : 'I applied this'}</button>
        <span />
        {!x.note && !noting && <button className="btn small" onClick={() => setNoting(true)}>Add note</button>}
        <button className="icon-btn" aria-pressed={x.saved} aria-label="Bookmark" onClick={() => patch({ saved: !x.saved }, x.saved ? 'Bookmark removed' : 'Bookmarked')}><Bookmark /></button>
        <button className="icon-btn" aria-pressed={x.highlighted} aria-label="Highlight" onClick={() => patch({ highlighted: !x.highlighted })}><Highlighter /></button>
        <button className="icon-btn" aria-label="Copy" onClick={() => copyText(`${x.title}\n\n${x.idea}${x.example ? `\n\nExample: ${x.example}` : ''}${x.source ? `\n\nFrom: ${x.source.title}` : ''}${x.start !== null ? ` (${clock(x.start)})` : ''}`, say)}><Copy /></button>
      </div>
    </div>}
  </article>
}

// ---------- a small, safe Markdown view ----------
const inline = (t: string): ReactNode[] => t.split(/(\*\*[^*]+\*\*)/).map((p, i) => p.startsWith('**') && p.endsWith('**') && p.length > 4 ? <b key={i}>{p.slice(2, -2)}</b> : p)
export function Markdown({ text }: { text: string }) {
  const out: ReactNode[] = []
  let list: { ordered: boolean; items: ReactNode[] } | null = null
  const flush = () => { if (list) { out.push(list.ordered ? <ol key={out.length}>{list.items}</ol> : <ul key={out.length}>{list.items}</ul>); list = null } }
  for (const block of text.split('\n')) {
    const l = block.trim()
    const h = /^(#{1,4})\s+(.*)/.exec(l)
    const li = /^(?:[-*]|(\d+)\.)\s+(?:\[([ xX])\]\s+)?(.*)/.exec(l)
    if (li) {
      const ordered = !!li[1]
      if (!list || list.ordered !== ordered) { flush(); list = { ordered, items: [] } }
      list.items.push(<li key={list.items.length} className={li[2] !== undefined ? 'task' + (li[2] !== ' ' ? ' done' : '') : ''}>{inline(li[3])}</li>)
      continue
    }
    flush()
    const k = out.length
    if (h) out.push(h[1].length < 3 ? <h2 key={k}>{inline(h[2])}</h2> : <h3 key={k}>{inline(h[2])}</h3>)
    else if (l.startsWith('> ')) out.push(<blockquote key={k}>{inline(l.slice(2))}</blockquote>)
    else if (l) out.push(<p key={k}>{inline(l)}</p>)
  }
  flush()
  return <div className="markdown">{out}</div>
}
