import { useCallback, useEffect, useState } from 'react'
import { api, clock, plural, useGet, type Insight } from './api'
import { ImportBar } from './home'
import { A, Bar, Loading, Page, Problem, go, useSay } from './ui'

interface Stats { due: number; cards: number; started: number; strong: number; ahead: number[]; retention: { rate: number | null; reviews: number }; questions: number; read: number; can_explain: boolean }

export function Remember() {
  const { data: d, error, reload } = useGet<Stats>('/remember')
  if (!d) return error ? <Page title="Remember"><Problem text={error} retry={reload} /></Page> : <Loading />
  if (!d.cards) return <Page title="Remember"><div className="empty"><p>Flashcards and quizzes are made from the key insights of everything you add.</p><ImportBar /></div></Page>
  const max = Math.max(1, ...d.ahead)
  const day = (n: number) => new Date(Date.now() + n * 864e5).toLocaleDateString(undefined, { weekday: 'short' })
  return <Page title="Remember">
    <section className="due">
      {d.due ? <><p className="due-line"><b>{d.due}</b> {d.due === 1 ? 'card is' : 'cards are'} ready to review</p><button className="btn primary wide" onClick={() => go('/remember/cards')}>Review now</button></>
        : <p className="due-line">You're done for today. Cards come back just before you'd forget them.</p>}
    </section>
    <section className="ways">
      {d.questions > 0 && <A to="/remember/quiz"><h2>Quiz</h2><p className="muted">8 questions, including real situations</p></A>}
      {d.can_explain && <A to="/remember/explain"><h2>Explain it in your own words</h2><p className="muted">{d.read ? 'Write what you remember and get feedback against the source' : 'Read a key insight first, then explain it here'}</p></A>}
    </section>
    <section>
      <h2>Next 7 days</h2>
      {!d.ahead.some(Boolean) ? <p className="muted">Nothing scheduled yet. Each card you review gets its next date here.</p> : <ol className="ahead">{d.ahead.map((n, i) => <li key={i} aria-label={`${day(i + 1)}: ${n} reviews`}><b>{n || ''}</b><i style={{ height: `${n ? 8 + 44 * n / max : 2}px` }} /><span>{day(i + 1)}</span></li>)}</ol>}
    </section>
    <section><h2>Memory</h2>
      <dl className="lines">
        <div><dt>Remembered at review</dt><dd>{d.retention.rate === null ? 'Shown after your first repeat reviews' : `${d.retention.rate}% of ${plural(d.retention.reviews, 'review')}`}</dd></div>
        <div><dt>Cards started</dt><dd>{d.started} of {d.cards}</dd></div>
        <div><dt>Held for 3 weeks or more</dt><dd>{d.strong}</dd></div>
      </dl></section>
  </Page>
}

interface CardT { id: string; front: string; back: string; insight: string; insight_id: string; item_id: string; source: string; start: number | null; next: string[] }
export function Cards({ item }: { item: string }) {
  const [list, setList] = useState<CardT[] | null>(null)
  const [error, setError] = useState('')
  const [n, setN] = useState(0)
  const [shown, setShown] = useState(false)
  const [score, setScore] = useState([0, 0])
  const [busy, setBusy] = useState(false)
  const say = useSay()
  const load = useCallback(() => { setError(''); setList(null); setN(0); setShown(false); setScore([0, 0]); api<CardT[]>(`/cards?item=${item}`).then(setList).catch(e => setError(e.message)) }, [item])
  useEffect(load, [load])
  const c = list?.[n]
  const rate = useCallback(async (r: number) => {
    if (!c || busy) return
    setBusy(true)
    try { await api(`/cards/${c.id}`, { rating: r }); setScore(([a, b]) => r > 1 ? [a + 1, b] : [a, b + 1]); setShown(false); setN(x => x + 1) }
    catch (e) { say((e as Error).message) } finally { setBusy(false) }
  }, [c, busy])
  useEffect(() => {
    const f = (e: KeyboardEvent) => {
      if (!shown && (e.key === ' ' || e.key === 'Enter') && !(e.target instanceof HTMLButtonElement)) { e.preventDefault(); setShown(true) }
      else if (shown && '1234'.includes(e.key)) void rate(+e.key)
    }
    window.addEventListener('keydown', f)
    return () => window.removeEventListener('keydown', f)
  }, [shown, rate])
  const up = item ? `/item/${item}` : '/remember'
  if (error) return <Page title="Review" up={up}><Problem text={error} retry={load} /></Page>
  if (!list) return <Loading />
  if (!c) return <Page title="Review" up={up}><div className="finish">
    {list.length ? <><h2>{plural(list.length, 'card')} reviewed</h2><p>You remembered {score[0]}{score[1] ? ` and ${score[1]} will come back in 10 minutes` : '. Nothing needs repeating today'}.</p></> : <><h2>Nothing is due</h2><p>Come back tomorrow, or take a quiz.</p></>}
    <button className="btn primary wide" onClick={() => go(up, true)}>Done</button></div></Page>
  return <Page title={`${n + 1} of ${list.length}`} up={up}>
    <Bar value={n / list.length} label="Session progress" />
    <div className="card" key={c.id}>
      <p className="front">{c.front}</p>
      {shown && <div className="back"><p>{c.back}</p>
        <p className="muted small">From “{c.insight}” in <A to={`/item/${c.item_id}?insight=${c.insight_id}`} className="quiet">{c.source}{c.start !== null && ` at ${clock(c.start)}`}</A></p></div>}
    </div>
    <div className="card-foot">{shown ? <div className="ratings">{['Again', 'Hard', 'Good', 'Easy'].map((t, i) => <button key={t} disabled={busy} className={i === 2 ? 'main' : ''} onClick={() => rate(i + 1)}><b>{t}</b><span>{c.next[i]}</span></button>)}</div>
      : <button className="btn primary wide" onClick={() => setShown(true)}>Show answer</button>}</div>
  </Page>
}

interface Q { id: string; kind: string; question: string; options: string[]; insight_id: string; item_id: string; source: string }
interface R { correct: boolean; answer: number; explanation: string }
export function Quiz({ item }: { item: string }) {
  const [list, setList] = useState<Q[] | null>(null)
  const [error, setError] = useState('')
  const [n, setN] = useState(0)
  const [pick, setPick] = useState<number | null>(null)
  const [res, setRes] = useState<R | null>(null)
  const [right, setRight] = useState(0)
  const say = useSay()
  const load = useCallback(() => { setError(''); setList(null); setN(0); setPick(null); setRes(null); setRight(0); api<Q[]>(`/quiz?item=${item}`).then(setList).catch(e => setError(e.message)) }, [item])
  useEffect(load, [load])
  const up = item ? `/item/${item}` : '/remember'
  if (error) return <Page title="Quiz" up={up}><Problem text={error} retry={load} /></Page>
  if (!list) return <Loading />
  const q = list[n]
  if (!q) return <Page title="Quiz" up={up}><div className="finish"><h2>{list.length ? `${right} of ${list.length} right` : 'No questions here yet'}</h2>
    {list.length > 0 && <p>{right === list.length ? 'You have this.' : 'Questions you missed come up first next time.'}</p>}
    {list.length > 0 && <button className="btn wide" onClick={load}>Another round</button>}<button className="btn primary wide" onClick={() => go(up, true)}>Done</button></div></Page>
  const choose = async (i: number) => {
    if (pick !== null) return
    setPick(i)
    try { const r = await api<R>(`/quiz/${q.id}`, { choice: i }); setRes(r); if (r.correct) setRight(right + 1) } catch (e) { setPick(null); say((e as Error).message) }
  }
  return <Page title={`${n + 1} of ${list.length}`} up={up}>
    <Bar value={n / list.length} label="Quiz progress" />
    <h2 className="question">{q.question}</h2>
    <div className="options">{q.options.map((o, i) => <button key={i} disabled={pick !== null} className={res ? i === res.answer ? 'right' : i === pick ? 'wrong' : '' : ''} onClick={() => choose(i)}>{o}{res && i === res.answer && <span className="sr"> (correct)</span>}</button>)}</div>
    {res && <div className="verdict" role="status"><p><b>{res.correct ? 'Right.' : 'Not quite.'}</b> {res.explanation}</p>
      <p className="muted small">From <A to={`/item/${q.item_id}?insight=${q.insight_id}`} className="quiet">{q.source}</A></p>
      <button className="btn primary wide" onClick={() => { setN(n + 1); setPick(null); setRes(null) }}>{n + 1 < list.length ? 'Next question' : 'See result'}</button></div>}
  </Page>
}

export function Explain() {
  const [i, setI] = useState<Insight | null | undefined>()
  const [text, setText] = useState('')
  const [fb, setFb] = useState<{ score: number; got_right: string; missing: string; better: string; insight: Insight } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const load = () => { setFb(null); setText(''); setError(''); setI(undefined); api<Insight | null>('/explain').then(setI).catch(e => { setError(e.message); setI(null) }) }
  useEffect(load, [])
  if (i === undefined) return <Loading />
  if (!i) return <Page title="Explain" up="/remember">{error ? <Problem text={error} retry={load} /> : <div className="empty"><p>Read at least one key insight first. Then you can explain it back here.</p><button className="btn" onClick={() => go('/vault?show=insights')}>Read insights</button></div>}</Page>
  return <Page title="Explain" up="/remember">
    <h2 className="question">{i.title}</h2>
    <p className="muted">Explain this as if to a friend: what it means and why it's true.</p>
    {!fb ? <form className="stack" onSubmit={async e => {
      e.preventDefault(); setBusy(true); setError('')
      try { setFb(await api(`/explain/${i.id}`, { answer: text })) } catch (x) { setError((x as Error).message) } finally { setBusy(false) }
    }}>
      <textarea rows={7} value={text} onChange={e => setText(e.target.value)} aria-label="Your explanation" placeholder="In my own words" />
      {error && <p className="warn" role="alert">{error}</p>}
      <button className="btn primary wide" disabled={busy || text.trim().length < 15}>{busy ? 'Reading your answer' : 'Check my understanding'}</button>
      <button type="button" className="btn wide" onClick={load}>Give me a different one</button>
    </form> : <div className="stack feedback" role="status">
      <p className="due-line"><b>{fb.score}</b> of 100 for understanding</p>
      <div><h3>What you got</h3><p>{fb.got_right}</p></div>
      {fb.missing && <div><h3>What's missing</h3><p>{fb.missing}</p></div>}
      <div><h3>From the source</h3><p>{fb.insight.idea}</p></div>
      <div><h3>One good way to say it</h3><p>{fb.better}</p></div>
      <p className="muted small">Feedback is written by AI.</p>
      <button className="btn primary wide" onClick={load}>Explain another</button></div>}
  </Page>
}
