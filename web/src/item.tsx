import { Download, ExternalLink, MoreHorizontal } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { active, api, clock, plural, span, useGet, type Insight, type Item } from './api'
import { ActionRow } from './home'
import { FilePicker } from './import'
import { Bar, Choice, InsightRow, Loading, Markdown, Page, Problem, Sheet, Strip, copyText, facts, go, useSay } from './ui'

type Tab = 'brief' | 'insights' | 'apply' | 'notes' | 'source'
const CORE = (i: Insight) => i.tier === 'critical' || i.tier === 'high'

export function ItemPage({ id, line, insight }: { id: string; line: string; insight: string }) {
  const { data: d, error, reload, mutate } = useGet<Item>(`/items/${id}`)
  if (!d) return error ? <Page title="Not available" up="/vault"><Problem text={error} retry={reload} /></Page> : <Loading />
  return d.status === 'ready' ? <Ready d={d} line={line} insight={insight} mutate={mutate} reload={reload} /> : <Working d={d} reload={reload} />
}

// ---------- while it is being processed ----------
const STAGES: [string, string[]][] = [
  ['Get the content', ['fetching', 'reading', 'preparing']], ['Transcribe all of it', ['transcribing']],
  ['Find the insights', ['understanding']], ['Rank them and remove repeats', ['ranking']],
  ['Write your brief and plan', ['connecting']], ['Make flashcards and quiz', ['studying', 'saving']]]

function Working({ d, reload }: { d: Item; reload: () => void }) {
  const [s, setS] = useState({ status: d.status, stage: d.stage, progress: d.progress, message: d.message, run_at: d.run_at, title: d.title, duration: d.duration })
  const [menu, setMenu] = useState(false)
  const [text, setText] = useState('')
  const say = useSay()
  useEffect(() => setS(d), [d])
  useEffect(() => {
    if (!active(s.status)) return
    const t = setInterval(async () => {
      if (document.hidden) return
      try { const n = await api(`/items/${d.id}/status`); setS(n); if (n.status === 'ready') void reload() } catch { /* next tick tries again */ }
    }, 1500)
    return () => clearInterval(t)
  }, [s.status, d.id])
  const at = STAGES.findIndex(([, k]) => k.includes(s.stage))
  const spoken = !['document', 'image', 'article', 'text'].includes(d.kind)
  const stages = STAGES.map((x, i) => [...x, i] as const).filter(([, k]) => spoken || !k.includes('transcribing'))
  const act = async (path: string, body: object) => { try { await api(`/items/${d.id}/${path}`, body); setS({ ...s, status: 'queued', message: '' }); void reload() } catch (e) { say((e as Error).message) } }
  return <Page up="/vault" action={<button className="icon-btn" aria-label="More" onClick={() => setMenu(true)}><MoreHorizontal /></button>}>
    <h1 className="item-title">{s.title}</h1>
    <p className="muted">{facts({ ...d, duration: s.duration })}</p>
    {active(s.status) ? <section className="working">
      <Bar value={s.progress} label="Processing" />
      <p role="status">{s.status === 'waiting' ? s.message : s.message || 'Waiting to start'}</p>
      {s.status === 'waiting' && s.run_at > Date.now() / 1000 && <p className="muted">Continues at about {new Date(s.run_at * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}.</p>}
      <ol className="stages">{stages.map(([name, , i]) => <li key={name} className={i < at ? 'done' : i === at ? 'now' : ''}>{name}</li>)}</ol>
      <p className="muted">You can leave this screen. Processing continues on the server.</p>
    </section> : <section className="stack">
      <div className="problem" role="alert"><p>{s.message}</p></div>
      <h2>Continue with a file</h2>
      <FilePicker path={`/items/${d.id}/file`} label="Upload the audio, video or transcript" onDone={() => { setS({ ...s, status: 'queued', message: '', progress: 0, stage: '' }); void reload() }} />
      <h2>Or paste the transcript</h2>
      <textarea rows={6} value={text} onChange={e => setText(e.target.value)} aria-label="Transcript" placeholder="On YouTube, open the description, choose Show transcript, then copy everything. The times are kept." />
      <button className="btn wide" disabled={!text.trim()} onClick={() => act('text', { text })}>Use this transcript</button>
      <button className="btn wide" onClick={() => act('retry', {})}>Try the original again</button>
    </section>}
    {menu && <Menu d={d} onClose={() => setMenu(false)} />}
  </Page>
}

// ---------- the finished item ----------
function Ready({ d, line, insight, mutate, reload }: { d: Item; line: string; insight: string; mutate: (f: (d: Item) => Item) => void; reload: () => void }) {
  const [tab, setTab] = useState<Tab>(line ? 'source' : insight || d.read ? 'insights' : 'brief')
  const [focus, setFocus] = useState(insight)
  const [seek, setSeek] = useState<{ line: number; at: number | null; n: number } | null>(line ? { line: +line, at: null, n: 0 } : null)
  const [all, setAll] = useState(() => !!insight && !d.insight_list.some(i => i.id === insight && CORE(i)))
  const [menu, setMenu] = useState(false)
  const core = useMemo(() => d.insight_list.filter(CORE), [d.insight_list])
  const read = core.filter(i => i.read_at).length
  const open = (id: string | null) => {
    if (!id) return
    const i = d.insight_list.find(x => x.id === id)
    if (i && !CORE(i)) setAll(true)
    setFocus(''); setTab('insights')
    setTimeout(() => setFocus(id))
  }
  useEffect(() => {
    if (tab === 'insights' && focus) requestAnimationFrame(() => document.getElementById('i-' + focus)?.scrollIntoView({ block: 'start' }))
  }, [focus, tab])
  const onSeek = (i: Insight, at: number) => {
    if (d.kind === 'youtube' && i.start !== null && !d.playable) { window.open(`${d.url}&t=${Math.floor(at)}s`, '_blank', 'noopener'); return }
    setSeek({ line: i.line, at, n: Date.now() }); setTab('source')
  }
  const change = (n: Insight) => mutate(x => ({ ...x, insight_list: x.insight_list.map(i => i.id === n.id ? n : i) }))
  return <Page up="/vault" action={<button className="icon-btn" aria-label="More" onClick={() => setMenu(true)}><MoreHorizontal /></button>}>
    <h1 className="item-title">{d.title}</h1>
    <p className="muted">{facts(d)}</p>
    {core.length > 0 && <figure className="timeline">
      <Strip big marks={d.marks} onPick={n => open(core[n]?.id)} labels={core.map(i => `${i.start !== null ? clock(i.start) + ': ' : ''}${i.title}`)} />
      <figcaption><span>{d.duration ? '0:00' : 'Start'}</span>
        <b>{d.duration ? `${span(d.duration)} is now ${span(d.read_seconds)} of reading` : `${plural(core.length, 'key insight')}, ${span(d.read_seconds)} of reading`}</b>
        <span>{d.duration ? clock(d.duration) : 'End'}</span></figcaption>
    </figure>}
    <div className="item-tabs"><Choice label="View" value={tab} onChange={t => { setTab(t); setFocus('') }} options={[['brief', 'Brief'], ['insights', 'Insights'], ['apply', 'Apply'], ['notes', 'Notes'], ['source', 'Source']]} /></div>
    {tab === 'brief' && <Brief d={d} open={open} start={() => open((core.find(i => !i.read_at) ?? core[0])?.id ?? null)} read={read} core={core.length} />}
    {tab === 'insights' && <Insights d={d} all={all} setAll={setAll} focus={focus} onSeek={onSeek} change={change} core={core} read={read} />}
    {tab === 'apply' && <Apply d={d} />}
    {tab === 'notes' && <Notes d={d} mutate={mutate} />}
    {tab === 'source' && <Source d={d} seek={seek} />}
    {menu && <Menu d={d} onClose={() => { setMenu(false); void reload() }} />}
  </Page>
}

function Brief({ d, open, start, read, core }: { d: Item; open: (id: string | null) => void; start: () => void; read: number; core: number }) {
  const b = d.brief
  return <div className="brief">
    <p className="lead">{b.about}</p>
    <p>{b.why}</p>
    <h2>{b.takeaways.length === 5 ? 'The 5 things to take away' : 'What to take away'}</h2>
    <ul className="takeaways">{b.takeaways.map((t, i) => <li key={i}>{t.insight ? <button onClick={() => open(t.insight)}>{t.text}</button> : t.text}</li>)}</ul>
    <h2>What you gain</h2><p>{b.gain}</p>
    <h2>Worth your time?</h2>
    <p><b className="value">{b.value_score}</b> of 100. {b.value_reason}</p>
    {core > 0 && <button className="btn primary wide" onClick={start}>{read === 0 ? `Read the ${plural(core, 'key insight')}` : read < core ? `Continue reading, ${core - read} left` : 'Read again'}</button>}
    {(d.cards > 0 || d.questions > 0) && <div className="row fill">
      {d.cards > 0 && <button className="btn" onClick={() => go(`/remember/cards?item=${d.id}`)}>Flashcards</button>}
      {d.questions > 0 && <button className="btn" onClick={() => go(`/remember/quiz?item=${d.id}`)}>Quiz</button>}</div>}
  </div>
}

function Insights({ d, all, setAll, focus, onSeek, change, core, read }: {
  d: Item; all: boolean; setAll: (b: boolean) => void; focus: string; core: Insight[]; read: number
  onSeek: (i: Insight, at: number) => void; change: (i: Insight) => void
}) {
  const list = all || !core.length ? d.insight_list : core
  const groups = useMemo(() => {
    const m = new Map<string, Insight[]>()
    for (const i of list) m.set(i.category, [...(m.get(i.category) ?? []), i])
    return [...m].sort((a, b) => b[1].reduce((s, i) => s + i.score, 0) - a[1].reduce((s, i) => s + i.score, 0))
  }, [list.map(i => i.id).join()])
  const now = new Map(d.insight_list.map(i => [i.id, i]))
  const extra = d.insight_list.length - core.length
  return <div>
    <div className="row between insight-bar">
      <span className="muted">{read} of {core.length} read</span>
      {extra > 0 && core.length > 0 && <button role="switch" aria-checked={all} className="switch" onClick={() => setAll(!all)}>Show everything <i /></button>}
    </div>
    {groups.map(([cat, ins]) => <details key={cat} open className="group">
      <summary><h2>{cat}</h2><span className="muted">{ins.length}</span></summary>
      {ins.map(i => <InsightRow key={i.id} id={'i-' + i.id} i={now.get(i.id) ?? i} open={focus === i.id} onSeek={onSeek} onChange={change} />)}
    </details>)}
  </div>
}

function Apply({ d }: { d: Item }) {
  const of = (k: string) => d.actions.filter(a => a.kind === k)
  const part = (k: string, title: string) => of(k).length > 0 && <section key={k}><h2>{title}</h2>{of(k).map(a => <ActionRow key={a.id} a={a} />)}</section>
  return <div>
    <p className="lead">Make this useful in your life</p>
    <p className="muted">Suggested by AI from this source and your goals. Tick what you do.</p>
    {part('action', '3 actions to take')}
    {part('start', 'Start')}
    {part('stop', 'Stop')}
    {part('experiment', 'Run an experiment')}
    {d.brief.reflections.length > 0 && <section><h2>Questions to sit with</h2><ul className="plain">{d.brief.reflections.map(q => <li key={q}>{q}</li>)}</ul></section>}
  </div>
}

function Notes({ d, mutate }: { d: Item; mutate: (f: (d: Item) => Item) => void }) {
  const [edit, setEdit] = useState(false)
  const [notes, setNotes] = useState(d.notes)
  const [mine, setMine] = useState(d.thoughts)
  const [state, setState] = useState('')
  const say = useSay()
  const pending = useRef<Record<string, string>>({})
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined)
  const flush = async () => {
    clearTimeout(timer.current)
    const p = pending.current
    if (!Object.keys(p).length) return
    pending.current = {}
    setState('Saving')
    try { await api(`/items/${d.id}`, p, 'PATCH'); mutate(x => ({ ...x, ...p })); setState('Saved') }
    catch (e) { pending.current = { ...p, ...pending.current }; setState('Not saved'); say((e as Error).message) }
  }
  const later = (k: string, v: string) => { pending.current[k] = v; setState('Editing'); clearTimeout(timer.current); timer.current = setTimeout(flush, 1200) }
  useEffect(() => {
    const f = () => { if (document.hidden) void flush() }
    document.addEventListener('visibilitychange', f)
    return () => { document.removeEventListener('visibilitychange', f); void flush() }
  }, [])
  return <div>
    <h2>My thoughts</h2>
    <textarea rows={3} value={mine} aria-label="My thoughts" placeholder="What stood out? What do you disagree with?" onChange={e => { setMine(e.target.value); later('thoughts', e.target.value) }} />
    <div className="row between notes-bar"><h2>Smart notes</h2><span className="muted small" role="status">{state}</span>
      <button className="btn small" onClick={() => { setEdit(!edit); void flush() }}>{edit ? 'Done' : 'Edit'}</button></div>
    {edit ? <textarea className="editor" rows={24} value={notes} aria-label="Notes" onChange={e => { setNotes(e.target.value); later('notes', e.target.value) }} /> : <Markdown text={notes} />}
    <div className="row fill">
      <a className="btn" href={`/api/items/${d.id}/export.pdf`} download><Download />PDF</a>
      <a className="btn" href={`/api/items/${d.id}/export.md`} download><Download />Markdown</a>
      <button className="btn" onClick={() => copyText(notes, say)}>Copy</button>
    </div>
  </div>
}

interface Line { n: number; start: number | null; page: number | null; text: string }
function Source({ d, seek }: { d: Item; seek: { line: number; at: number | null; n: number } | null }) {
  const [lines, setLines] = useState<Line[]>([])
  const [total, setTotal] = useState<number | null>(null)
  const [error, setError] = useState('')
  const media = useRef<HTMLVideoElement>(null)
  const SIZE = 150
  const load = async (offset: number, limit = SIZE) => {
    setError('')
    try {
      const r = await api<{ total: number; lines: Line[] }>(`/items/${d.id}/transcript?offset=${offset}&limit=${limit}`)
      setTotal(r.total)
      setLines(l => { const m = new Map([...l, ...r.lines].map(x => [x.n, x])); return [...m.values()].sort((a, b) => a.n - b.n) })
    } catch (e) { setError((e as Error).message) }
  }
  useEffect(() => { const s = Math.max(0, (seek?.line ?? 0) - 20); setLines([]); void load(s) }, [d.id, seek?.n])
  const ready = seek && lines.some(l => l.n === seek.line)
  useEffect(() => {
    if (!ready || !seek) return
    document.getElementById(`l-${seek.line}`)?.scrollIntoView({ block: 'center' })
    if (seek.at !== null) play(seek.at)
  }, [ready, seek?.n])
  const play = (at: number) => {
    const m = media.current
    if (!m) return
    const f = () => { m.currentTime = at; void m.play().catch(() => {}) }
    m.readyState ? f() : m.addEventListener('loadedmetadata', f, { once: true })
    if (!m.readyState) m.load()
  }
  const first = lines[0]?.n ?? 0, last = lines.at(-1)?.n ?? -1
  const video = d.playable && /\.(mp4|mov|m4v|webm|mkv)$/i.test(d.meta.file ?? '')
  return <div>
    {d.playable && <video ref={media} className={'player' + (video ? '' : ' audio')} controls playsInline preload="metadata" src={`/api/items/${d.id}/media`} />}
    <dl className="lines">
      {d.meta.method && <div><dt>How it was read</dt><dd>{d.meta.method}</dd></div>}
      <div><dt>Coverage</dt><dd>All {d.words.toLocaleString()} words, in {plural(d.meta.windows ?? 1, 'part')}</dd></div>
      <div><dt>Insights</dt><dd>{d.meta.found} found, {d.meta.kept} kept after merging repeats</dd></div>
      <div><dt>AI model</dt><dd>{d.meta.model}</dd></div>
    </dl>
    {d.url && <a className="btn wide" href={d.url} target="_blank" rel="noreferrer"><ExternalLink />Open the original</a>}
    <h2>{d.duration ? 'Full transcript' : 'Full text'}</h2>
    {error && <Problem text={error} retry={() => load(last + 1)} />}
    {!lines.length && !error && <Loading />}
    {first > 0 && lines.length > 0 && <button className="btn wide" onClick={() => load(Math.max(0, first - SIZE), Math.min(SIZE, first))}>Show earlier</button>}
    <div className="transcript">{lines.map(l => <p key={l.n} id={`l-${l.n}`} className={seek?.line === l.n ? 'here' : ''}>
      {l.start !== null ? d.kind === 'youtube' && !d.playable ? <a className="when" href={`${d.url}&t=${Math.floor(l.start)}s`} target="_blank" rel="noreferrer">{clock(l.start)}</a>
        : d.playable ? <button className="when" onClick={() => play(l.start!)}>{clock(l.start)}</button> : <span className="when still">{clock(l.start)}</span>
        : l.page && l.page !== lines[l.n - first - 1]?.page ? <span className="when still">p. {l.page}</span> : null}
      <span>{l.text}</span></p>)}</div>
    {total !== null && last + 1 < total && lines.length > 0 && <button className="btn wide" onClick={() => load(last + 1)}>Show more</button>}
  </div>
}

function Menu({ d, onClose }: { d: Item; onClose: () => void }) {
  const [title, setTitle] = useState(d.title)
  const [creator, setCreator] = useState(d.creator)
  const [folder, setFolder] = useState(d.folder)
  const [sure, setSure] = useState(false)
  const v = useGet<{ folders: string[] }>('/filters')
  const say = useSay()
  const save = async (p: object, m: string) => { try { await api(`/items/${d.id}`, p, 'PATCH'); say(m); onClose() } catch (e) { say((e as Error).message) } }
  return <Sheet title="Details" onClose={onClose}>
    <form className="stack" onSubmit={e => { e.preventDefault(); void save({ title: title.trim() || d.title, creator, folder }, 'Details saved') }}>
      <label htmlFor="mt">Title</label><input id="mt" value={title} onChange={e => setTitle(e.target.value)} />
      <label htmlFor="mc">Creator or speaker</label><input id="mc" value={creator} onChange={e => setCreator(e.target.value)} />
      <label htmlFor="mf">Folder</label><input id="mf" list="folders" value={folder} onChange={e => setFolder(e.target.value)} placeholder="None" />
      <datalist id="folders">{v.data?.folders.map(f => <option key={f} value={f} />)}</datalist>
      <button className="btn primary wide">Save details</button>
    </form>
    <div className="stack">
      <button className="btn wide" onClick={() => save({ saved: !d.saved }, d.saved ? 'Bookmark removed' : 'Bookmarked')}>{d.saved ? 'Remove bookmark' : 'Bookmark this'}</button>
      {!sure ? <button className="btn wide danger" onClick={() => setSure(true)}>Delete</button>
        : <div className="problem"><p>This deletes the item with its insights, notes and flashcards. It can't be undone.</p>
          <div className="row"><button className="btn danger" onClick={async () => { try { await api(`/items/${d.id}`, undefined, 'DELETE'); say('Deleted'); go('/vault', true) } catch (e) { say((e as Error).message) } }}>Delete for good</button><button className="btn" onClick={() => setSure(false)}>Keep it</button></div></div>}
    </div>
  </Sheet>
}
