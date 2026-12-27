import { Search, SlidersHorizontal, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { KIND, active, clock, useGet, type Insight, type Row } from './api'
import { ImportBar } from './home'
import { A, Choice, InsightRow, ItemRow, Loading, Page, Problem, Sheet, go } from './ui'

const EMPTY = { category: '', subcategory: '', kind: '', tier: '', days: '', applied: '', saved: '', folder: '' }
type F = typeof EMPTY
interface Values { categories: Record<string, string[]>; kinds: string[]; folders: string[] }
interface Found { mode: string; insights: Insight[]; lines: { item_id: string; title: string; n: number; start: number | null; page: number | null; text: string }[] }

export function Vault({ q, show }: { q: string; show: string }) {
  const [text, setText] = useState(q)
  const [f, setF] = useState<F>(EMPTY)
  const [tab, setTab] = useState<'items' | 'insights'>(show === 'insights' ? 'insights' : 'items')
  const [sheet, setSheet] = useState(false)
  const on = Object.values(f).filter(Boolean).length
  const qs = new URLSearchParams(Object.entries(f).filter(([, v]) => v)).toString()
  const values = useGet<Values>('/filters')
  return <Page title="Vault">
    <form className="search" role="search" onSubmit={e => { e.preventDefault(); if (text.trim().length > 1) go(`/vault?q=${encodeURIComponent(text.trim())}`, !!q) }}>
      <Search aria-hidden />
      <input type="search" enterKeyHint="search" value={text} onChange={e => setText(e.target.value)} aria-label="Search everything you've saved" placeholder="What have I learned about pricing?" />
      {q && <button type="button" className="icon-btn" aria-label="Clear search" onClick={() => go('/vault', true)}><X /></button>}
    </form>
    {q ? <Results q={q} /> : <>
      <div className="row between vault-bar">
        <Choice label="Show" value={tab} onChange={setTab} options={[['items', 'Content'], ['insights', 'Insights']]} />
        <button className={'btn small' + (on ? ' on' : '')} onClick={() => setSheet(true)}><SlidersHorizontal />{on ? `${on} filter${on > 1 ? 's' : ''}` : 'Filter'}</button>
      </div>
      {tab === 'items' ? <Items qs={qs} filtered={on > 0} clear={() => setF(EMPTY)} /> : <Insights qs={qs} filtered={on > 0} clear={() => setF(EMPTY)} />}
    </>}
    {sheet && <Sheet title="Filter" onClose={() => setSheet(false)}><Filters f={f} set={setF} v={values.data} /></Sheet>}
  </Page>
}

function Filters({ f, set, v }: { f: F; set: (f: F) => void; v?: Values }) {
  const pick = (k: keyof F, label: string, options: [string, string][]) => <label className="select" key={k}>{label}
    <select value={f[k]} onChange={e => set({ ...f, [k]: e.target.value, ...(k === 'category' ? { subcategory: '' } : {}) })}>
      <option value="">Any</option>{options.map(([a, b]) => <option key={a} value={a}>{b}</option>)}
    </select></label>
  const same = (l: string[] = []) => l.filter(Boolean).map(x => [x, x] as [string, string])
  return <div className="stack">
    {pick('category', 'Category', same(Object.keys(v?.categories ?? {})))}
    {f.category && pick('subcategory', 'Topic', same(v?.categories[f.category]))}
    {pick('kind', 'Type', (v?.kinds ?? []).map(k => [k, KIND[k] ?? k]))}
    {pick('tier', 'Importance', [['critical', 'Critical'], ['high', 'High value'], ['interesting', 'Interesting'], ['supporting', 'Supporting'], ['low', 'Low value']])}
    {pick('days', 'Added', [['1', 'Last 24 hours'], ['7', 'Last 7 days'], ['30', 'Last 30 days'], ['365', 'Last year']])}
    {pick('applied', 'Applied', [['yes', 'Applied'], ['no', 'Not applied']])}
    {pick('saved', 'Bookmarked', [['yes', 'Bookmarked'], ['no', 'Not bookmarked']])}
    {!!v?.folders.length && pick('folder', 'Folder', same(v.folders))}
    <button className="btn wide" onClick={() => set(EMPTY)}>Clear filters</button>
  </div>
}

const Nothing = ({ filtered, clear }: { filtered: boolean; clear: () => void }) => filtered
  ? <div className="empty"><p>Nothing matches these filters.</p><button className="btn" onClick={clear}>Clear filters</button></div>
  : <div className="empty"><p>Nothing here yet. Add your first video, podcast or document.</p><ImportBar /></div>

function Items({ qs, filtered, clear }: { qs: string; filtered: boolean; clear: () => void }) {
  const [n, setN] = useState(50)
  const [every, setEvery] = useState(0)
  const { data, error, reload } = useGet<Row[]>(`/items?limit=${n}&${qs}`, every)
  const busy = data?.some(r => active(r.status)) ? 4000 : 0
  useEffect(() => setEvery(busy), [busy])
  if (!data) return error ? <Problem text={error} retry={reload} /> : <Loading />
  if (!data.length) return <Nothing filtered={filtered} clear={clear} />
  return <>{data.map(r => <ItemRow key={r.id} r={r} />)}{data.length === n && n < 200 && <button className="btn wide" onClick={() => setN(n + 50)}>Show more</button>}</>
}

function Insights({ qs, filtered, clear }: { qs: string; filtered: boolean; clear: () => void }) {
  const [n, setN] = useState(40)
  const { data, error, reload } = useGet<Insight[]>(`/insights?limit=${n}&${qs}`)
  if (!data) return error ? <Problem text={error} retry={reload} /> : <Loading />
  if (!data.length) return <Nothing filtered={filtered} clear={clear} />
  return <>{data.map(i => <InsightRow key={i.id} i={i} showSource />)}{data.length === n && n < 200 && <button className="btn wide" onClick={() => setN(n + 40)}>Show more</button>}</>
}

function Results({ q }: { q: string }) {
  const { data, error, reload } = useGet<Found>(`/search?q=${encodeURIComponent(q)}`)
  if (!data) return error ? <Problem text={error} retry={reload} /> : <Loading />
  if (!data.insights.length && !data.lines.length) return <div className="empty"><p>Nothing in your vault matches “{q}”. Try fewer or different words.</p></div>
  return <>
    {data.insights.length > 0 && <section><h2>Insights <span className="muted">best match first</span></h2>{data.insights.map(i => <InsightRow key={i.id} i={i} showSource />)}</section>}
    {data.lines.length > 0 && <section><h2>In the original words</h2>
      {data.lines.map(l => <A key={l.item_id + l.n} to={`/item/${l.item_id}?line=${l.n}`} className="line-hit"><p>{l.text}</p><p className="muted small">{l.title}{l.start !== null ? ` at ${clock(l.start)}` : l.page ? `, page ${l.page}` : ''}</p></A>)}</section>}
  </>
}
