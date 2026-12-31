import { createContext, useContext, useEffect, useRef } from 'react'

export const Player = ({ video, photo, ...rest }) => (photo ? <a href={rest.src} target="_blank" rel="noreferrer"><img src={rest.src} alt={rest['aria-label']} /></a> : video ? <video controls playsInline preload="metadata" {...rest} /> : <audio controls preload="metadata" {...rest} />)

export const App = createContext(null)
export const useApp = () => useContext(App)

export const LABELS = {
  Confirmed: 'At least two separate sources show it, and the Skeptic could not break it.',
  Inferred: 'Probably true, but shown by one source only, or not shown directly.',
  Refuted: 'The Skeptic found evidence against it.',
  Unknown: 'The evidence does not settle it.',
}
export const STATUS = {
  contradicted: 'Contradicted',
  disputed: 'Disputed',
  supported: 'Supported',
  'no evidence': 'Nothing else mentions it',
  'not checked': 'Not checked',
}
export const RECORDINGS = ['video', 'audio']

export const lots = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`

/** What a tab shows before the evidence has been submitted. */
export const Empty = ({ children }) => (
  <div className="blank"><p>{children}</p><a className="go" href="#collect">Go to Evidence</a></div>
)

/** What the officer sorts by, and which kinds of evidence belong to it. */
export const SORTS = { video: ['Video', ['video']], audio: ['Audio', ['audio']], text: ['Text', ['statement', 'anonymous']], documents: ['Documents', ['fir', 'document']], pictures: ['Pictures', ['photo']] }
export const sortOf = (kind) => Object.keys(SORTS).find((k) => SORTS[k][1].includes(kind))
const DRAWN = {
  video: 'M3 5h12v14H3zM15 10l6-4v12l-6-4', audio: 'M3 10v4M7.5 6v12M12 3v18M16.5 7v10M21 10v4', text: 'M3 4h18v13H11l-5 4v-4H3zM7 8.5h10M7 12.5h7',
  documents: 'M5 3h9l5 5v13H5zM14 3v5h5M8.5 12.5h7M8.5 16.5h7', pictures: 'M3 4h18v16H3zM3 16l5-5 5 5 3-3 5 5M15.5 8.5h.01',
}
export const Icon = ({ of }) => <svg className="icon" viewBox="0 0 24 24" aria-hidden="true"><path d={DRAWN[of]} /></svg>

const NAMES = { 'glm-5.2': 'GLM-5.2', 'deepseek-v4.1-flash': 'DeepSeek V4.1 Flash', 'gpt-oss-120b': 'gpt-oss-120b' }
export const model = (m) => NAMES[m.split('/').pop().replace('-maas', '')] ?? m.split('/').pop()

export const Label = ({ is }) => <span className={`label ${is.toLowerCase()}`} title={LABELS[is]}>{is}</span>

/** The exact words of a document. Always in the serif face, and always a way back to the source. */
export function Quote({ q, children }) {
  const { open, evidence } = useApp()
  const item = evidence[q.evidence_id]
  return (
    <button className="quote" onClick={() => open([q])}>
      <q>{q.quote}</q>
      <span className="from">{item?.name}, {q.where}</span>
      {children}
    </button>
  )
}

function Marked({ text, hits }) {
  const out = []
  let at = 0
  for (const h of [...hits].sort((a, b) => a.begin - b.begin)) {
    if (h.begin < at) continue
    out.push(text.slice(at, h.begin), <mark key={h.begin}>{text.slice(h.begin, h.end)}</mark>)
    at = h.end
  }
  return [...out, text.slice(at)]
}

/** One document, with the quoted words marked in place. */
export function Source() {
  const { data, source, evidence, close, release, busy } = useApp()
  const first = useRef(null)
  const player = useRef(null)
  const item = source && evidence[source.id]
  const at = item?.segments.find((s) => source.hits.some((h) => h.segment_id === s.id))
  useEffect(() => {
    first.current?.scrollIntoView({ block: 'nearest' })
    if (at && player.current?.play) player.current.currentTime = at.start
  }, [source])
  const play = (second) => {
    player.current.currentTime = second
    player.current.play().catch(() => {}) // a browser may refuse to start sound by itself; the player still stands at the right second
  }
  if (!item) {
    return (
      <aside className="source empty">
        <header><h2>The original</h2></header>
        <p className="scroll">Choose a document, a claim or a quote. The original opens here, with the exact words marked.</p>
      </aside>
    )
  }
  return (
    <aside className="source" aria-label="Source document">
      <header>
        <h2 title={item.name}>{item.name}</h2>
        <button className="plain" onClick={close}>Close</button>
      </header>
      <div className="scroll" key={item.id}>
      {item.note && <p className={item.clock_checked ? 'note' : 'note warn'}>{item.note}</p>}
      {item.media && <Player key={item.id} ref={player} video={item.kind === 'video'} photo={item.kind === 'photo'} src={`/api/evidence/${item.id}/media`} aria-label={item.name} />}
      {item.read_by && <p className="note">{item.read_by}</p>}
      <div className="paper">
        {item.segments.map((s) => {
          const hits = source.hits.filter((h) => h.segment_id === s.id)
          return (
            <div key={s.id} className={`segment ${s.held ? 'held' : ''} ${hits.length ? 'hit' : ''}`} ref={s === at ? first : null}>
              {item.media && RECORDINGS.includes(item.kind)
                ? <button type="button" className="where jump" onClick={() => play(s.start)} aria-label={`Play from ${s.where}`}>{s.where}</button>
                : <span className="where">{RECORDINGS.includes(item.kind) ? s.where : s.id}</span>}
              {s.held ? (
                <div>
                  <p>{s.text}</p>
                  <form onSubmit={(e) => { e.preventDefault(); release(s.id, new FormData(e.target).get('person')) }}>
                    <p>Held back. This passage gives orders to the AI, so the AI has not read it.</p>
                    <label>Your name <input name="person" maxLength="80" defaultValue={data.officer} required /></label>
                    <button disabled={busy}>Release to the AI</button>
                  </form>
                </div>
              ) : (
                <p><Marked text={s.text} hits={hits} /></p>
              )}
            </div>
          )
        })}
      </div>
      <p className="print-of" title={item.sha256}>Fingerprint {item.sha256.slice(0, 16)}</p>
      </div>
    </aside>
  )
}
