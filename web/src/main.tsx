import '@fontsource-variable/hanken-grotesk/index.css'
import '@fontsource-variable/literata/index.css'
import '@fontsource-variable/literata/wght-italic.css'
import { Brain, Compass, House, Library, UserRound } from 'lucide-react'
import { Component, StrictMode, useEffect, useRef, useState, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { ApiError, api, forget, type Me } from './api'
import { Category, Explore } from './explore'
import { Home } from './home'
import { ImportPage } from './import'
import { ItemPage } from './item'
import { Auth, Onboarding, Profile } from './profile'
import { Cards, Explain, Quiz, Remember } from './remember'
import './styles.css'
import { A, Loading, Messages, Problem } from './ui'
import { Vault } from './vault'

const TABS = [['/', 'Home', House], ['/vault', 'Vault', Library], ['/explore', 'Explore', Compass],
  ['/remember', 'Remember', Brain], ['/profile', 'Profile', UserRound]] as const

/** Counts time only while a learning screen is visible and in use. */
function useLearningTime(on: boolean) {
  const last = useRef(Date.now())
  useEffect(() => {
    if (!on) return
    const touch = () => { last.current = Date.now() }
    const events = ['pointerdown', 'scroll', 'keydown'] as const
    events.forEach(e => window.addEventListener(e, touch, { passive: true, capture: true }))
    touch()
    const t = setInterval(() => {
      if (!document.hidden && Date.now() - last.current < 90_000) api('/ping', { seconds: 30 }).catch(() => {})
    }, 30_000)
    return () => { clearInterval(t); events.forEach(e => window.removeEventListener(e, touch, { capture: true })) }
  }, [on])
}

function App() {
  const [url, setUrl] = useState(location.pathname + location.search)
  const [me, setMe] = useState<Me | null | undefined>()
  const [error, setError] = useState('')
  useEffect(() => {
    const f = () => { setUrl(location.pathname + location.search); window.scrollTo(0, 0) }
    const out = () => { forget(); setMe(null) }
    window.addEventListener('popstate', f)
    window.addEventListener('mv:nav', f)
    window.addEventListener('mv:signed-out', out)
    return () => { window.removeEventListener('popstate', f); window.removeEventListener('mv:nav', f); window.removeEventListener('mv:signed-out', out) }
  }, [])
  const load = () => { setError(''); api<Me>('/me').then(setMe).catch(e => (e as ApiError).status === 401 ? setMe(null) : setError(e.message)) }
  useEffect(load, [])
  useEffect(() => {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone
    if (me && tz && me.settings.tz !== tz) api<Me>('/me', { settings: { tz } }, 'PATCH').then(setMe).catch(() => {})
  }, [me?.id])

  const u = new URL(url, location.origin)
  const [, a = '', b = ''] = u.pathname.split('/')
  const arg = (k: string) => u.searchParams.get(k) ?? ''
  useLearningTime(!!me && (a === 'item' || a === 'remember' || a === 'vault' || (a === 'explore' && !!b)))

  if (error) return <main className="page"><Problem text={error} retry={load} /></main>
  if (me === undefined) return <Loading />
  if (me === null) return <Auth onDone={m => { forget(); setMe(m) }} />
  if (!me.settings.onboarded) return <Onboarding me={me} onDone={setMe} />

  let view
  if (a === '') view = <Home me={me} />
  else if (a === 'vault') view = <Vault key={arg('q')} q={arg('q')} show={arg('show')} />
  else if (a === 'explore') view = b ? <Category key={b} name={decodeURIComponent(b)} topic={arg('topic')} /> : <Explore />
  else if (a === 'remember') view = b === 'cards' ? <Cards item={arg('item')} /> : b === 'quiz' ? <Quiz item={arg('item')} /> : b === 'explain' ? <Explain /> : <Remember />
  else if (a === 'profile') view = <Profile me={me} onChange={setMe} onOut={() => { forget(); setMe(null) }} />
  else if (a === 'import') view = <ImportPage me={me} shared={arg('url') || arg('text') || arg('title')} />
  else if (a === 'item') view = <ItemPage key={b} id={b} line={arg('line')} insight={arg('insight')} />
  else view = <main className="page"><h1>This page doesn't exist</h1><p><A to="/">Go to Home</A></p></main>

  const focus = a === 'import' || (a === 'remember' && b)
  return <>
    {view}
    {!focus && <nav className="tabs" aria-label="Main">
      {TABS.map(([to, name, Icon]) => {
        const on = to === '/' ? a === '' : to.slice(1) === a || (a === 'item' && to === '/vault')
        return <A key={to} to={to} className={on ? 'on' : ''}><Icon aria-hidden /><span>{name}</span></A>
      })}
    </nav>}
  </>
}

class Safety extends Component<{ children: ReactNode }, { broken: boolean }> {
  state = { broken: false }
  static getDerivedStateFromError() { return { broken: true } }
  render() {
    return this.state.broken ? <main className="page"><Problem text="This screen stopped working. Your vault is safe." retry={() => location.assign('/')} /></main> : this.props.children
  }
}

createRoot(document.getElementById('root')!).render(<StrictMode><Safety><Messages><App /></Messages></Safety></StrictMode>)
if ('serviceWorker' in navigator && import.meta.env.PROD) navigator.serviceWorker.register('/sw.js').catch(() => {})
