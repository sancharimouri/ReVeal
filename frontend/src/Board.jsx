import { useEffect, useMemo, useRef, useState } from 'react'
import { Empty, Icon, RECORDINGS, SORTS, Source, STATUS, lots, sortOf, useApp } from './parts.jsx'

/** The night in order. What was recorded stands above the line, what people stated stands below it. */
function Night({ result }) {
  const { evidence, open } = useApp()
  const strip = useRef(null)
  // On a narrow screen, start where a struck-out time can be seen.
  useEffect(() => {
    const bad = strip.current?.querySelector('.false')
    if (bad) strip.current.scrollLeft = bad.offsetLeft + bad.offsetWidth - strip.current.clientWidth
  }, [result.made])
  const wrong = new Set(result.claims.filter((c) => c.status === 'contradicted').map((c) => c.segment_id))
  const times = [...new Set(result.timeline.passages.map((p) => p.time))]
  const cell = (time, recorded) => {
    const seen = new Set()
    return result.timeline.passages
      .filter((p) => p.time === time && RECORDINGS.includes(evidence[p.segment_id.split('.')[0]]?.kind) === recorded)
      .filter((p) => !seen.has(p.segment_id.split('.')[0]) && seen.add(p.segment_id.split('.')[0]))
      .map((p) => {
        const item = evidence[p.segment_id.split('.')[0]]
        const all = result.timeline.passages.filter((x) => x.time === time && x.segment_id.startsWith(`${item.id}.`))
        const struck = all.some((x) => wrong.has(x.segment_id))
        return (
          <button key={p.segment_id} className={struck ? 'struck' : ''}
            onClick={() => open(all.map((x) => ({ evidence_id: item.id, segment_id: x.segment_id, begin: 0, end: x.text.length })))}>
            {item.name}{struck && <span className="sr"> (contradicted)</span>}
          </button>
        )
      })
  }
  return (
    <section className="night" aria-label="The night in order">
      <div className="title"><h2>The night in order</h2></div>
      <div className="side"><span>Recorded</span><span /><span>Stated</span></div>
      <ol ref={strip}>
        {times.map((t) => {
          const stated = result.timeline.passages.filter((p) => p.time === t)
          const false_ = stated.length > 0 && stated.every((p) => wrong.has(p.segment_id))
          return (
            <li key={t} className={false_ ? 'false' : ''}>
              <div className="recorded">{cell(t, true)}</div>
              <time>{t}</time>
              <div className="stated">{cell(t, false)}</div>
            </li>
          )
        })}
      </ol>
      <p className="hint">In order, not to scale. A struck-out time is contradicted by at least two separate sources.</p>
    </section>
  )
}

const ORDER = Object.keys(STATUS)

function Claim({ c, chosen, pick }) {
  const { evidence, open } = useApp()
  const row = useRef(null)
  // On a small screen the original opens over the lower half, so the chosen claim moves to the top.
  useEffect(() => { if (chosen && matchMedia('(max-width: 1080px)').matches) row.current.scrollIntoView() }, [chosen])
  return (
    <li ref={row} className={chosen ? 'open' : ''}>
      <button className="claim" onClick={pick} aria-expanded={chosen}>
        <span>{c.text}</span><small><b className={c.status.replace(' ', '-')}><i className={c.status.replace(' ', '-')} />{STATUS[c.status]}</b> {evidence[c.evidence_id]?.name}</small>
      </button>
      {chosen && c.links.length > 0 && (
        <ul className="links">
          {c.links.map((k, n) => (
            <li key={n}>
              <button onClick={() => open([k])} className={k.relation === 'supports' ? '' : 'against'}>
                <b>{k.relation === 'supports' ? 'For' : 'Against'}</b><q>{k.quote}</q><span>{k.reason}</span>
                {k.assumes.length > 0 && <span className="assumes">Only if: {k.assumes.join('; ')}</span>}
              </button>
            </li>
          ))}
        </ul>
      )}
    </li>
  )
}

export default function Board() {
  return useApp().data.result ? <Bench /> : <Empty>The case board is formed from the evidence you submit.</Empty>
}

function Bench() {
  const { data, open, source } = useApp()
  const [chosen, setChosen] = useState(null)
  const [type, setType] = useState(null)
  const [said, setSaid] = useState(null)
  const [file, setFile] = useState(null)
  const result = data.result
  const claims = result.claims
  const status = said
  const of = useMemo(() => Object.fromEntries(data.evidence.map((e) => [e.id, ORDER.map((s) => [s, claims.filter((c) => c.evidence_id === e.id && c.status === s).length])])), [data])
  const fits = (e, t, s) => (!t || sortOf(e.kind) === t) && (!s || of[e.id].some(([k, n]) => k === s && n))
  const files = data.evidence.filter((e) => fits(e, type, status))
  const only = source && files.some((e) => e.id === file) ? file : null // one file was chosen: show what it says, until it is closed
  // For one file: what it says, and the claims elsewhere that it was used to check.
  const near = claims.filter((c) => (only ? c.evidence_id === only || c.links.some((k) => k.evidence_id === only) : files.some((e) => e.id === c.evidence_id)))
  const list = near.filter((c) => !status || c.status === status)
  return (
    <>
      <section className="bench" aria-label="Evidence and claims">
        <div className="evidence">
          <div className="title"><h2>Evidence</h2>
            <label><span className="sr">Show evidence of the type</span><select value={type ?? ''} onChange={(e) => setType(e.target.value || null)}><option value="">All types</option>{Object.entries(SORTS).map(([k, [name]]) => [k, name, data.evidence.filter((e) => sortOf(e.kind) === k).length]).map(([k, name, n]) => <option key={k} value={k} disabled={!n}>{name} ({n})</option>)}</select></label>
          </div>
          <div className="scroll">
          <ul>
            {files.map((e) => (
              <li key={e.id}>
                <button className={source?.id === e.id ? 'on' : ''} onClick={() => { open([], e.id); setFile(e.id) }}>
                  <Icon of={sortOf(e.kind)} />
                  <b>{e.name}</b>
                  <span>{data.kinds[e.kind] === e.name ? '' : `${data.kinds[e.kind]}, `}{lots(e.segments.length, 'passage')}</span>
                  <span className="tally" title={of[e.id].filter(([, n]) => n).map(([k, n]) => `${STATUS[k]}: ${n}`).join(', ')}>{of[e.id].flatMap(([k, n]) => Array.from({ length: n }, (_, i) => <i key={k + i} className={k.replace(' ', '-')} />))}</span>
                  {e.segments.some((s) => s.held) && <em className="flag">Text held back</em>}
                  {!e.clock_checked && <em className="flag">Clock not checked</em>}
                </button>
              </li>
            ))}
          </ul>
          {!files.length && <p className="blank">No file fits these choices.</p>}
          </div>
        </div>
        <div className="claims">
          <div className="title"><h2>Claims</h2><label><span className="sr">Show claims that are</span><select value={status ?? ''} onChange={(e) => setSaid(e.target.value || null)}><option value="">All claims</option>{ORDER.filter((s) => claims.some((c) => c.status === s)).map((s) => <option key={s} value={s}>{STATUS[s]} ({claims.filter((c) => c.status === s).length})</option>)}</select></label></div>
          {only && <p className="only"><span>Only about: {data.evidence.find((e) => e.id === only).name}</span><button className="plain" onClick={() => setFile(null)}>Show all files</button></p>}
          <div className="scroll">
          <ul>{list.map((c) => <Claim key={c.id} c={c} chosen={chosen === c.id} pick={() => { setChosen(chosen === c.id ? null : c.id); if (chosen !== c.id) open(only && c.evidence_id !== only ? c.links.filter((k) => k.evidence_id === only) : [c]) }} />)}</ul>
          {!list.length && <p className="blank">No claim fits these choices.</p>}
          </div>
        </div>
        <Source />
      </section>
      <Night result={result} />
    </>
  )
}
