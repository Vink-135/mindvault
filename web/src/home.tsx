import { Check, Flame, Link2, Upload } from 'lucide-react'
import { useState } from 'react'
import { active, api, plural, span, useGet, type Action, type Insight, type Level, type Me, type Row, type Streak } from './api'
import { A, Bar, InsightRow, ItemRow, Loading, Page, Problem, Strip, go, useSay } from './ui'

interface HomeData {
  streak: Streak; level: Level; minutes: number; minutes_goal: number; due: number
  totals: { items: number; insights: number; categories: number; applied: number }
  quests: { name: string; have: number; need: number; to: string }[]
  feed: { top: Insight[]; forgotten: Insight | null; action: Action | null }
  continue: Row | null; recent: Row[]
}

export function ImportBar() {
  return <div className="import-bar">
    <button className="import-link" onClick={() => go('/import')}><Link2 aria-hidden /><span>Paste a video or podcast link</span></button>
    <button className="import-file" onClick={() => go('/import?mode=file')} aria-label="Upload a file"><Upload /></button>
  </div>
}

export function ActionRow({ a, source, onChange }: { a: Action; source?: boolean; onChange?: () => void }) {
  const [done, setDone] = useState(!!a.done_at)
  const say = useSay()
  const toggle = async () => {
    setDone(!done)
    try { await api(`/actions/${a.id}`, { done: !done }, 'PATCH'); onChange?.() } catch (e) { setDone(done); say((e as Error).message) }
  }
  return <div className={'action' + (done ? ' done' : '')}>
    <button role="checkbox" aria-checked={done} aria-label={`Done: ${a.text}`} onClick={toggle}><Check /></button>
    <div><p>{a.text}</p>{a.detail && <p className="muted">{a.detail}</p>}
      <p className="muted small">{a.area}{source && a.source && <>, from <A to={`/item/${a.item_id}`} className="quiet">{a.source}</A></>}</p></div>
  </div>
}

export function Home({ me }: { me: Me }) {
  const [every, setEvery] = useState(0)
  const { data: d, error, reload } = useGet<HomeData>('/home', every)
  if (!d) return error ? <Page title="Home"><Problem text={error} retry={reload} /></Page> : <Loading />
  const busy = d.recent.some(r => active(r.status))
  if (every !== (busy ? 4000 : 0)) setEvery(busy ? 4000 : 0)
  const h = new Date().getHours()
  const hello = h < 5 ? 'Good evening' : h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'
  const first = me.name.split(' ')[0]
  const doneQuests = d.quests.filter(q => q.have >= q.need).length
  return <Page>
    <header className="home-head">
      <h1>{hello}{first && `, ${first}`}</h1>
      <A to="/profile" className={'streak' + (d.streak.today ? ' lit' : '')} label={`${d.streak.days} day streak`}><Flame aria-hidden />{d.streak.days}</A>
    </header>
    {(!me.ready.ai || !me.ready.transcription) && <p className="notice">
      {!me.ready.ai ? 'Processing is off until an AI key is added on the server (LLM_API_KEY).' : 'Audio and video files need a transcription key on the server (STT_API_KEY). Captioned YouTube links, documents and text work now.'}</p>}
    <ImportBar />

    {!d.recent.length ? <section className="first">
      <h2>Your vault is empty</h2>
      <p>Start with one podcast or video you've been meaning to finish. MindVault reads all of it, then gives you the ideas worth keeping, linked to the moment they were said.</p>
      <p className="muted">Links from YouTube, Instagram and Apple Podcasts, audio and video files, PDFs, screenshots and pasted text all work.</p>
    </section> : <>
      <A to="/profile" className="level" label={`Level ${d.level.level}, ${d.level.name}`}>
        <div className="row between"><b>{d.level.name}</b><span className="muted">{d.level.next ? `${d.level.to_next.toLocaleString()} XP to ${d.level.next}` : `${d.level.xp.toLocaleString()} XP`}</span></div>
        <Bar value={d.level.progress} label="Level progress" />
      </A>

      {d.continue && <section>
        <h2>Continue learning</h2>
        <A to={`/item/${d.continue.id}`} className="continue">
          <h3>{d.continue.title}</h3>
          <Strip marks={d.continue.marks} />
          <p className="muted">{d.continue.read ? `${d.continue.core - d.continue.read} key insights left` : `${plural(d.continue.core, 'key insight')}, ${span(d.continue.read_seconds)} of reading`}</p>
        </A>
      </section>}

      {(d.feed.top.length > 0 || d.feed.action) && <section>
        <h2>Today's brain feed</h2>
        {d.feed.top.map(i => <InsightRow key={i.id} i={i} showSource onChange={() => void reload()} />)}
        {d.feed.forgotten && <><h3 className="sub">Worth another look</h3><InsightRow i={d.feed.forgotten} showSource /></>}
        {d.feed.action && <><h3 className="sub">One thing to do today</h3><ActionRow key={d.feed.action.id} a={d.feed.action} source onChange={reload} /></>}
      </section>}

      {d.quests.length > 0 && <section>
        <h2>Daily quest <span className="muted">{doneQuests} of {d.quests.length} done</span></h2>
        <ul className="quests">{d.quests.map(q => <li key={q.name} className={q.have >= q.need ? 'done' : ''}>
          <A to={q.to}><span>{q.name}</span><span className="muted">{q.have >= q.need ? <Check aria-label="Done" /> : `${q.have} of ${q.need}`}</span><Bar value={q.have / q.need} label={q.name} /></A></li>)}</ul>
      </section>}

      <section>
        <h2>Recently added</h2>
        {d.recent.map(r => <ItemRow key={r.id} r={r} />)}
      </section>

      <section>
        <h2>Your vault so far</h2>
        <dl className="figures">
          <div><dt>Learning today</dt><dd>{d.minutes} <small>of {d.minutes_goal} min</small></dd></div>
          <div><dt>Reviews due</dt><dd>{d.due}</dd></div>
          <div><dt>Items processed</dt><dd>{d.totals.items}</dd></div>
          <div><dt>Insights saved</dt><dd>{d.totals.insights.toLocaleString()}</dd></div>
          <div><dt>Fields explored</dt><dd>{d.totals.categories}</dd></div>
          <div><dt>Ideas applied</dt><dd>{d.totals.applied}</dd></div>
        </dl>
      </section>
    </>}
  </Page>
}
