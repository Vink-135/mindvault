import { Banknote, Brain, Briefcase, ChevronRight, Cpu, FlaskConical, Globe, Handshake, Hammer, Landmark, Lightbulb, LifeBuoy, Megaphone, Newspaper, Sprout, Timer, type LucideIcon } from 'lucide-react'
import { useState } from 'react'
import { plural, useGet, type Insight } from './api'
import { ImportBar } from './home'
import { A, Bar, InsightRow, Loading, Page, Problem } from './ui'

const ICONS: Record<string, LucideIcon> = {
  'Artificial Intelligence & Technology': Cpu, 'Business & Entrepreneurship': Sprout, 'Finance & Wealth': Banknote,
  'Marketing & Growth': Megaphone, 'Sales & Negotiation': Handshake, 'Psychology & Human Behavior': Brain,
  'Productivity & Performance': Timer, 'Science, Brain & Health': FlaskConical, 'Law, Society & Politics': Landmark,
  'News & World Intelligence': Newspaper, 'Creativity, Ideas & Innovation': Lightbulb, 'Indian Jugaad & Practical Wisdom': Hammer,
  'Career & Professional Growth': Briefcase, 'Life Skills & Real-World Intelligence': LifeBuoy,
}
interface Cat { name: string; insights: number; read: number; next: string | null; goal: boolean; topics: { name: string; key: string; insights: number; read: number; fresh: number }[] }

export function Explore() {
  const { data, error, reload } = useGet<{ categories: Cat[]; untouched: string[] }>('/explore')
  if (!data) return error ? <Page title="Explore"><Problem text={error} retry={reload} /></Page> : <Loading />
  return <Page title="Explore">
    {!data.categories.length && <div className="empty"><p>Fields of knowledge appear here as you add content.</p><ImportBar /></div>}
    {data.categories.map(c => {
      const Icon = ICONS[c.name] ?? Globe
      return <A key={c.name} to={`/explore/${encodeURIComponent(c.name)}`} className="cat">
        <Icon aria-hidden /><div>
          <h2>{c.name}</h2>
          <p className="muted">{plural(c.insights, 'insight')}, {c.read} read{c.goal && ', one of your goals'}</p>
          <Bar value={c.read / c.insights} label={`${c.name} read`} />
          {c.next && <p>Next: {c.next}</p>}
        </div><ChevronRight aria-hidden /></A>
    })}
    {data.untouched.length > 0 && data.categories.length > 0 && <section><h2>Goals with nothing saved yet</h2><ul className="plain">{data.untouched.map(u => <li key={u}>{u}</li>)}</ul></section>}
  </Page>
}

export function Category({ name, topic }: { name: string; topic: string }) {
  const [t, setT] = useState<string | null>(topic || null)
  const ex = useGet<{ categories: Cat[] }>('/explore')
  const { data, error, reload } = useGet<Insight[]>(`/insights?limit=100&category=${encodeURIComponent(name)}${t ? `&subcategory=${encodeURIComponent(t)}` : ''}`)
  const c = ex.data?.categories.find(x => x.name === name)
  return <Page title={name} up="/explore">
    {c && c.topics.length > 1 && <div className="chips" role="group" aria-label="Topics">
      <button aria-pressed={t === null} onClick={() => setT(null)}>All</button>
      {c.topics.filter(x => x.key).map(x => <button key={x.key} aria-pressed={t === x.key} onClick={() => setT(x.key)}>{x.name} <span>{x.insights}</span></button>)}</div>}
    {!data ? error ? <Problem text={error} retry={reload} /> : <Loading />
      : data.length ? data.map(i => <InsightRow key={i.id} i={i} showSource />)
        : <div className="empty"><p>No critical or high-value insights here. Open the full source to see everything.</p></div>}
  </Page>
}
