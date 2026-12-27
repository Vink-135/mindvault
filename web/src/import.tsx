import { ClipboardPaste, FileUp } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { KIND, api, clock, span, upload, type Me } from './api'
import { Bar, Choice, Page, go, useSay } from './ui'

export const ACCEPT = '.mp4,.mov,.m4v,.webm,.mkv,.mp3,.m4a,.wav,.aac,.ogg,.opus,.flac,.pdf,.docx,.txt,.md,.srt,.vtt,.png,.jpg,.jpeg,.webp'
interface Preview {
  kind: string; url: string; title: string; creator: string; duration: number | null; captions: boolean | null
  episodes: { title: string; url: string; date: string; duration: number | null }[] | null
  existing?: string; words?: number; estimate_minutes?: number
}

export function FilePicker({ path, onDone, label = 'Choose a file' }: { path: string; onDone: (r: any) => void; label?: string }) {
  const input = useRef<HTMLInputElement>(null)
  const [p, setP] = useState<number | null>(null)
  const [error, setError] = useState('')
  const cancel = useRef(() => {})
  const send = async (f: File) => {
    setError(''); setP(0)
    const u = upload(path, f, setP)
    cancel.current = u.cancel
    try { onDone(await u.done) } catch (e) { setError((e as Error).message); setP(null) }
  }
  useEffect(() => () => cancel.current(), [])
  return <div className="picker" onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); const f = e.dataTransfer.files[0]; if (f) void send(f) }}>
    <input ref={input} type="file" accept={ACCEPT} hidden onChange={e => { const f = e.target.files?.[0]; if (f) void send(f); e.target.value = '' }} />
    {p === null ? <button className="btn wide" onClick={() => input.current?.click()}><FileUp />{label}</button>
      : <div><p>{p < 1 ? `Uploading, ${Math.round(p * 100)}%` : 'Saving the file'}</p><Bar value={p} label="Upload" /><button className="btn small" onClick={() => cancel.current()}>Cancel upload</button></div>}
    {p !== null && p < 1 && <p className="muted small">Keep this screen open until the upload finishes. After that you can leave.</p>}
    {error && <p className="warn" role="alert">{error}</p>}
  </div>
}

export function ImportPage({ me, shared }: { me: Me; shared: string }) {
  const link = /https?:\/\/\S+/.exec(shared)?.[0] ?? ''
  const [mode, setMode] = useState<'link' | 'file' | 'text'>(new URLSearchParams(location.search).get('mode') === 'file' ? 'file' : shared && !link ? 'text' : 'link')
  const [url, setUrl] = useState(link)
  const [text, setText] = useState(shared && !link ? shared : '')
  const [title, setTitle] = useState('')
  const [look, setLook] = useState<Preview | null>(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const say = useSay()

  const check = async (u = url) => {
    if (!u.trim()) return setError('Paste a link first.')
    setBusy('check'); setError(''); setLook(null)
    try { setLook(await api<Preview>('/preview', { url: u })) } catch (e) { setError((e as Error).message) } finally { setBusy('') }
  }
  useEffect(() => { if (link) void check(link) }, [])
  const add = async (body: object, tag: string) => {
    setBusy(tag); setError('')
    try { opened(await api('/items', body)) } catch (e) { setError((e as Error).message); setBusy('') }
  }
  const opened = (r: { id: string; duplicate: boolean }) => {
    if (r.duplicate) say('This was already in your vault')
    go(`/item/${r.id}`, true)
  }
  const paste = async () => {
    try { const t = (await navigator.clipboard.readText()).trim(); if (t) { setUrl(t); void check(t) } } catch { say('Press and hold in the field to paste') }
  }

  return <Page title="Add to your vault" up="/">
    <Choice label="What to add" value={mode} onChange={m => { setMode(m); setError('') }} options={[['link', 'Link'], ['file', 'File'], ['text', 'Text']]} />
    {mode === 'link' && <form className="stack" onSubmit={e => { e.preventDefault(); void check() }}>
      <label htmlFor="url">Link to a video, podcast episode or article</label>
      <div className="field-row">
        <input id="url" type="text" inputMode="url" autoCapitalize="off" autoCorrect="off" value={url} placeholder="youtube.com/watch?v=" onChange={e => { setUrl(e.target.value); setLook(null) }} />
        <button type="button" className="icon-btn" aria-label="Paste from clipboard" onClick={paste}><ClipboardPaste /></button>
      </div>
      {!look && <button className="btn primary wide" disabled={busy === 'check'}>{busy === 'check' ? 'Checking the link' : 'Check link'}</button>}
      {look && (look.existing ? <div className="look"><p>This is already in your vault.</p><button type="button" className="btn primary wide" onClick={() => go(`/item/${look.existing}`, true)}>Open it</button></div>
        : look.episodes ? <div className="look"><h2>{look.title}</h2><p className="muted">Choose an episode</p>
          <ul className="episodes">{look.episodes.map(e => <li key={e.url}><button type="button" disabled={!!busy} onClick={() => add({ url: e.url, title: e.title, creator: look.title, kind: 'podcast' }, e.url)}>
            <span>{e.title}</span><span className="muted small">{busy === e.url ? 'Adding' : e.duration ? span(e.duration) : e.date}</span></button></li>)}</ul></div>
          : <div className="look">
            <h2>{look.title}</h2>
            <p className="muted">{[look.creator, KIND[look.kind] ?? (look.kind === 'media' ? 'Audio file' : look.kind === 'pdf' ? 'Document' : '')].filter(Boolean).join(', ')}</p>
            <dl className="lines">
              {look.duration && <div><dt>Length</dt><dd>{clock(look.duration)}</dd></div>}
              {look.words && <div><dt>Length</dt><dd>{look.words.toLocaleString()} words</dd></div>}
              {look.captions !== null && <div><dt>Transcript</dt><dd>{look.captions ? 'Has captions' : 'Will be transcribed from audio'}</dd></div>}
              {look.estimate_minutes && <div><dt>Processing time</dt><dd>About {look.estimate_minutes} min (estimate)</dd></div>}
            </dl>
            <button type="button" className="btn primary wide" disabled={!!busy || !me.ready.ai} onClick={() => add({ url: look.url, title: look.title, creator: look.creator }, 'add')}>{busy === 'add' ? 'Adding' : 'Process this'}</button>
            {!me.ready.ai && <p className="warn">Add LLM_API_KEY on the server to turn processing on.</p>}
          </div>)}
    </form>}
    {mode === 'file' && <div className="stack">
      <p>Audio, video, PDFs, Word files, subtitles, text and screenshots.</p>
      <FilePicker path="/uploads" onDone={opened} />
    </div>}
    {mode === 'text' && <form className="stack" onSubmit={e => { e.preventDefault(); void add({ text, title }, 'text') }}>
      <label htmlFor="t">Title <span className="muted">(optional)</span></label>
      <input id="t" value={title} onChange={e => setTitle(e.target.value)} />
      <label htmlFor="b">Text, post or transcript</label>
      <textarea id="b" rows={10} value={text} onChange={e => setText(e.target.value)} placeholder="Paste here. If a transcript has times like 12:40, they are kept." />
      <button className="btn primary wide" disabled={busy === 'text' || !text.trim()}>{busy === 'text' ? 'Adding' : 'Process this'}</button>
    </form>}
    {error && <div className="problem" role="alert"><p>{error}</p>
      {mode === 'link' && <div className="row"><button className="btn" onClick={() => setMode('file')}>Upload a file</button><button className="btn" onClick={() => setMode('text')}>Paste transcript</button></div>}</div>}
  </Page>
}
