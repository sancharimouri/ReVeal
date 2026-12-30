import { createContext, useContext, useEffect, useRef } from 'react'

export const Player = ({ video, ...rest }) => (video ? <video controls playsInline preload="metadata" {...rest} /> : <audio controls preload="metadata" {...rest} />)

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
  const { source, evidence, close, release, busy } = useApp()
  const first = useRef(null)
  const player = useRef(null)
  const item = source && evidence[source.id]
  const at = item?.segments.find((s) => source.hits.some((h) => h.segment_id === s.id))
  useEffect(() => {
    first.current?.scrollIntoView({ block: 'nearest' })
    if (at && player.current) player.current.currentTime = at.start
  }, [source])
  const play = (second) => {
    player.current.currentTime = second
    player.current.play().catch(() => {}) // a browser may refuse to start sound by itself; the player still stands at the right second
  }
  if (!item) {
    return (
      <aside className="source empty">
        <p>Choose a document, a claim or a quote. The original opens here, with the exact words marked.</p>
      </aside>
    )
  }
  return (
    <aside className="source" aria-label="Source document">
      <header>
        <h2>{item.name}</h2>
        <button className="plain" onClick={close}>Close</button>
      </header>
      {item.note && <p className={item.clock_checked ? 'note' : 'note warn'}>{item.note}</p>}
      {item.media && <Player key={item.id} ref={player} video={item.kind === 'video'} src={`/api/evidence/${item.id}/media`} aria-label={item.name} />}
      {item.read_by && <p className="note">{item.read_by}</p>}
      <div className="paper">
        {item.segments.map((s) => {
          const hits = source.hits.filter((h) => h.segment_id === s.id)
          return (
            <div key={s.id} className={`segment ${s.held ? 'held' : ''} ${hits.length ? 'hit' : ''}`} ref={s === at ? first : null}>
              {item.media
                ? <button type="button" className="where jump" onClick={() => play(s.start)} aria-label={`Play from ${s.where}`}>{s.where}</button>
                : <span className="where">{RECORDINGS.includes(item.kind) ? s.where : s.id}</span>}
              {s.held ? (
                <div>
                  <p>{s.text}</p>
                  <form onSubmit={(e) => { e.preventDefault(); release(s.id, new FormData(e.target).get('person')) }}>
                    <p>Held back. This passage gives orders to the AI, so the AI has not read it.</p>
                    <label>Your name <input name="person" maxLength="80" required /></label>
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
    </aside>
  )
}
