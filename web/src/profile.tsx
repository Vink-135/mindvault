import { Award } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api, useGet, type Level, type Me, type Streak } from './api'
import { Bar, Choice, Page, Problem, Strip, go, useSay } from './ui'

const LANG: [string, string][] = [['en', 'English'], ['hinglish', 'Hinglish'], ['hi', 'हिन्दी']]
const STYLE: [string, string][] = [['direct', 'Direct'], ['story', 'Stories'], ['analytical', 'Analytical'], ['coach', 'Coach']]
const LEVEL: [string, string][] = [['easy', 'Easy'], ['standard', 'Standard'], ['advanced', 'Advanced']]
const LENGTH: [string, string][] = [['short', 'Short'], ['medium', 'Medium'], ['long', 'Detailed']]
const MINUTES: [number, string][] = [[5, '5 min'], [10, '10 min'], [20, '20 min'], [30, '30 min']]
const useStart = () => useGet<{ code_needed: boolean; goals: Record<string, string> }>('/start').data

const SAMPLE: [number, number][] = [[.04, 0], [.09, 1], [.17, 0], [.21, 0], [.29, 1], [.36, 0], [.44, 0], [.47, 1], [.58, 0], [.66, 0], [.71, 1], [.78, 0], [.9, 1], [.95, 0]]

export function Auth({ onDone }: { onDone: (m: Me) => void }) {
  const [mode, setMode] = useState<'login' | 'signup'>('signup')
  const [f, setF] = useState({ name: '', email: '', password: '', code: '' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const start = useStart()
  const field = (k: keyof typeof f, label: string, p: object) => <><label htmlFor={k}>{label}</label><input id={k} value={f[k]} onChange={e => setF({ ...f, [k]: e.target.value })} {...p} /></>
  return <main className="page auth">
    <div className="auth-top">
      <p className="brand">MindVault</p>
      <Strip big marks={SAMPLE} />
      <h1>Four hours of podcast. The fifteen minutes that matter.</h1>
      <p>Paste a link or upload a file. Get every idea worth keeping, tied to the moment it was said, and remember it.</p>
    </div>
    <form className="stack" onSubmit={async e => {
      e.preventDefault(); setBusy(true); setError('')
      try { onDone(await api<Me>('/' + mode, f)) } catch (x) { setError((x as Error).message); setBusy(false) }
    }}>
      {mode === 'signup' && field('name', 'Name', { autoComplete: 'given-name' })}
      {field('email', 'Email', { type: 'email', required: true, autoComplete: 'email', autoCapitalize: 'off' })}
      {field('password', 'Password', { type: 'password', required: true, minLength: 8, autoComplete: mode === 'signup' ? 'new-password' : 'current-password' })}
      {mode === 'signup' && <p className="muted small">At least 8 characters.</p>}
      {mode === 'signup' && start?.code_needed && field('code', 'Invite code', { required: true })}
      {error && <p className="warn" role="alert">{error}</p>}
      <button className="btn primary wide" disabled={busy}>{mode === 'signup' ? 'Create account' : 'Sign in'}</button>
      <button type="button" className="btn wide plain-btn" onClick={() => { setMode(mode === 'signup' ? 'login' : 'signup'); setError('') }}>{mode === 'signup' ? 'I already have an account' : 'Create a new account'}</button>
    </form>
  </main>
}

function Goals({ value, set }: { value: string[]; set: (g: string[]) => void }) {
  const start = useStart()
  return <div className="chips goals" role="group" aria-label="Goals">{Object.entries(start?.goals ?? {}).map(([k, t]) =>
    <button key={k} type="button" aria-pressed={value.includes(k)} onClick={() => set(value.includes(k) ? value.filter(x => x !== k) : [...value, k])}>{t}</button>)}</div>
}

export function Onboarding({ me, onDone }: { me: Me; onDone: (m: Me) => void }) {
  const [step, setStep] = useState(0)
  const [s, setS] = useState({ goals: [] as string[], minutes: 10, language: 'en', style: 'direct', difficulty: 'standard', length: 'medium' })
  const [busy, setBusy] = useState(false)
  const say = useSay()
  useEffect(() => { window.scrollTo(0, 0) }, [step])
  const save = async () => {
    setBusy(true)
    try { onDone(await api<Me>('/me', { settings: { ...s, onboarded: true } }, 'PATCH')); go('/', true) } catch (e) { say((e as Error).message); setBusy(false) }
  }
  return <main className="page onboarding">
    {step === 0 ? <>
      <h1>{me.name ? `${me.name.split(' ')[0]}, what` : 'What'} do you want to get better at?</h1>
      <p className="muted">Pick any number. Insights that serve these goals come first; strong ideas outside them still show up.</p>
      <Goals value={s.goals} set={goals => setS({ ...s, goals })} />
      <button className="btn primary wide" disabled={!s.goals.length} onClick={() => setStep(1)}>Continue</button>
    </> : <>
      <h1>How should it be written?</h1>
      <p className="muted">You can change all of this later in Profile.</p>
      <div className="stack prefs">
        <h2>Language</h2><Choice label="Language" options={LANG} value={s.language} onChange={language => setS({ ...s, language })} />
        <h2>Explanations</h2><Choice label="Explanations" options={STYLE} value={s.style} onChange={style => setS({ ...s, style })} />
        <h2>Reading level</h2><Choice label="Reading level" options={LEVEL} value={s.difficulty} onChange={difficulty => setS({ ...s, difficulty })} />
        <h2>Daily learning time</h2><Choice label="Daily learning time" options={MINUTES} value={s.minutes} onChange={minutes => setS({ ...s, minutes })} />
      </div>
      <button className="btn primary wide" disabled={busy} onClick={save}>Open my vault</button>
      <button className="btn wide plain-btn" onClick={() => setStep(0)}>Back</button>
    </>}
  </main>
}

interface Progress {
  streak: Streak; level: Level; knowledge: { score: number; parts: Record<string, number> }
  badges: { name: string; how: string; have: number; need: number; earned: boolean }[]
}

export function Profile({ me, onChange, onOut }: { me: Me; onChange: (m: Me) => void; onOut: () => void }) {
  const { data: d, error, reload } = useGet<Progress>('/progress')
  const [name, setName] = useState(me.name)
  const [leaving, setLeaving] = useState(false)
  const [pw, setPw] = useState('')
  const say = useSay()
  const s = me.settings
  const set = async (p: object, m = 'Saved') => { try { onChange(await api<Me>('/me', p, 'PATCH')); say(m) } catch (e) { say((e as Error).message) } }
  const pref = (p: object) => set({ settings: p }, 'Saved. Applies to new content.')
  return <Page title={me.name || 'Profile'}>
    {error && !d && <Problem text={error} retry={reload} />}
    {d && <>
      <section className="level">
        <div className="row between"><b>{d.level.name}</b><span className="muted">{d.level.xp.toLocaleString()} XP</span></div>
        <Bar value={d.level.progress} label="Level progress" />
        {d.level.next && <p className="muted">{d.level.to_next.toLocaleString()} XP to {d.level.next}. You earn XP by reading, recalling and applying, never by importing.</p>}
      </section>
      <section>
        <h2>{d.streak.days ? `${d.streak.days}-day streak` : 'No streak yet'} <span className="muted">{d.streak.best > d.streak.days && `best ${d.streak.best}`}</span></h2>
        <ol className="week">{d.streak.week.map(w => <li key={w.day} className={w.on ? 'on' : ''}><i /><span>{new Date(w.day + 'T12:00').toLocaleDateString(undefined, { weekday: 'narrow' })}</span><span className="sr">{w.on ? 'learned' : 'no activity'}</span></li>)}</ol>
      </section>
      <section>
        <h2>Knowledge score <span className="muted">{d.knowledge.score} of 100</span></h2>
        {([['acquired', 'Learned'], ['retained', 'Remembered'], ['applied', 'Applied'], ['consistency', 'Consistent']] as const).map(([k, t]) =>
          <div key={k} className="part"><span>{t}</span><Bar value={d.knowledge.parts[k] / 100} label={t} /><b>{d.knowledge.parts[k]}</b></div>)}
      </section>
      <section>
        <h2>Achievements <span className="muted">{d.badges.filter(b => b.earned).length} of {d.badges.length}</span></h2>
        <ul className="badges">{d.badges.map(b => <li key={b.name} className={b.earned ? 'on' : ''}><Award aria-hidden /><div><b>{b.name}</b><p className="muted">{b.how}</p></div><span className="muted">{b.earned ? 'Earned' : `${b.have} of ${b.need}`}</span></li>)}</ul>
      </section>
    </>}
    <section className="prefs">
      <h2>Goals</h2><Goals value={s.goals ?? []} set={goals => pref({ goals })} />
      <h2>Language</h2><Choice label="Language" options={LANG} value={s.language ?? 'en'} onChange={language => pref({ language })} />
      <h2>Explanations</h2><Choice label="Explanations" options={STYLE} value={s.style ?? 'direct'} onChange={style => pref({ style })} />
      <h2>Reading level</h2><Choice label="Reading level" options={LEVEL} value={s.difficulty ?? 'standard'} onChange={difficulty => pref({ difficulty })} />
      <h2>Insight length</h2><Choice label="Insight length" options={LENGTH} value={s.length ?? 'medium'} onChange={length => pref({ length })} />
      <h2>Daily learning time</h2><Choice label="Daily learning time" options={MINUTES} value={s.minutes ?? 10} onChange={minutes => set({ settings: { minutes } })} />
    </section>
    <section>
      <h2>Account</h2>
      <form className="stack" onSubmit={e => { e.preventDefault(); void set({ name }) }}>
        <label htmlFor="pn">Name</label><div className="field-row"><input id="pn" value={name} onChange={e => setName(e.target.value)} /><button className="btn">Save</button></div>
        <p className="muted">Signed in as {me.email}</p>
      </form>
      <div className="stack">
        <button className="btn wide" onClick={async () => { await api('/logout', {}).catch(() => {}); go('/', true); onOut() }}>Sign out</button>
        {!leaving ? <button className="btn wide danger" onClick={() => setLeaving(true)}>Delete account</button>
          : <form className="problem" onSubmit={async e => { e.preventDefault(); try { await api('/me', { email: me.email, password: pw }, 'DELETE'); go('/', true); onOut() } catch (x) { say((x as Error).message) } }}>
            <p>This deletes your account and everything in your vault. It can't be undone.</p>
            <label htmlFor="dp">Enter your password to confirm</label><input id="dp" type="password" minLength={8} required value={pw} onChange={e => setPw(e.target.value)} autoComplete="current-password" />
            <div className="row"><button className="btn danger">Delete everything</button><button type="button" className="btn" onClick={() => setLeaving(false)}>Keep my account</button></div></form>}
      </div>
    </section>
  </Page>
}
