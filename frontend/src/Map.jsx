import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { get } from './api.js'
import { Empty, Label, STATUS, useApp } from './parts.jsx'

const LINKED = new Set(['contradicted', 'disputed', 'supported'])

/** Every thread of the case: from a document to a claim, from a claim or document to a finding, from missing evidence to what it could settle. */
function threads(result, missing, all) {
  const out = [], claimOf = {}
  const claims = result.claims.filter((c) => LINKED.has(c.status))
  for (const c of claims) {
    claimOf[c.segment_id] = [...(claimOf[c.segment_id] ?? []), c.id]
    out.push({ from: c.evidence_id, to: c.id, kind: 'says' })
    for (const e of new Set(c.links.map((k) => k.evidence_id))) {
      out.push({ from: e, to: c.id, kind: c.links.some((k) => k.evidence_id === e && k.relation === 'contradicts') ? 'against' : 'for' })
    }
  }
  for (const f of result.findings) {
    const seen = new Set()
    for (const q of [...f.questioned, ...f.supports]) {
      for (const from of claimOf[q.segment_id] ?? [q.evidence_id]) if (!seen.has(from) && seen.add(from)) out.push({ from, to: f.id, kind: from === q.evidence_id ? 'rests direct' : 'rests' })
    }
  }
  for (const m of missing) for (const f of m.settles) out.push({ from: f, to: m.id, kind: 'missing' })
  if (all) return { claims, out, hidden: 0 }
  const used = new Set(out.map((t) => t.from))
  const kept = claims.filter((c) => used.has(c.id)), left = new Set(claims.filter((c) => !used.has(c.id)).map((c) => c.id))
  return { claims: kept, out: out.filter((t) => !left.has(t.to)), hidden: left.size }
}

/** Everything a point rests on, and everything that rests on it. */
function chain(id, out) {
  const near = new Set([id])
  for (const [a, b] of [['from', 'to'], ['to', 'from']]) {
    const reach = [id]
    while (reach.length) {
      const at = reach.pop()
      for (const t of out) if (t[a] === at && !near.has(t[b])) { near.add(t[b]); reach.push(t[b]) }
    }
  }
  return near
}

function Built({ story, evidence, at, setAt }) {
  return (
    <section className="built" aria-label="How the case built up">
      <div className="title"><h2>How the case built up</h2></div>
      <p className="lead">Choose a document to see what could be settled when it came in, and nothing after it.</p>
      <ol>
        {story.map((s, n) => (
          <li key={s.after}>
            <button aria-pressed={n === at} onClick={() => setAt(n)}>
              <span className="knots" aria-hidden="true">{Object.entries(s.labels).map(([f, l]) => <i key={f} className={l.toLowerCase()} />)}</span>
              <b>{evidence[s.after].name}</b>
              <small>{s.settled} settled</small>
            </button>
          </li>
        ))}
      </ol>
    </section>
  )
}

export default function CaseMap() {
  const { data, evidence, open, fail } = useApp()
  const result = data.result
  const [story, setStory] = useState([])
  const [at, setAt] = useState(null)
  const [doubted, setDoubted] = useState(new Set())
  const [now, setNow] = useState(null)
  const [chosen, setChosen] = useState(null)
  const [all, setAll] = useState(false)
  const [lines, setLines] = useState([])
  const board = useRef(null)
  const usable = result && !data.stale
  const ids = data.evidence.map((e) => e.id)
  const last = at ?? ids.length - 1
  const absent = new Set([...doubted, ...ids.slice(last + 1)])

  useEffect(() => { setAt(null); setDoubted(new Set()); setChosen(null); if (usable) get('history').then((r) => setStory(r.story), fail) }, [result?.made, usable])
  useEffect(() => {
    if (!usable) return
    let current = true
    get(`without?doubted=${[...absent].join(',')}`).then((r) => current && setNow(r), fail)
    return () => { current = false }
  }, [result?.made, usable, [...absent].join()])

  const missing = result?.ahead?.missing?.items ?? []
  const { claims, out, hidden } = usable ? threads(result, missing, all) : { claims: [], out: [], hidden: 0 }
  useLayoutEffect(() => {
    const draw = () => {
      const box = board.current?.getBoundingClientRect()
      if (!box) return
      const spot = (id) => board.current.querySelector(`[data-id="${id}"]`)?.getBoundingClientRect()
      setLines(out.flatMap((t) => {
        const a = spot(t.from), b = spot(t.to)
        if (!a || !b) return []
        const x1 = a.right - box.left, y1 = a.top + a.height / 2 - box.top, x2 = b.left - box.left, y2 = b.top + b.height / 2 - box.top, bend = Math.max(24, (x2 - x1) / 2)
        return [{ ...t, d: `M${x1} ${y1}C${x1 + bend} ${y1} ${x2 - bend} ${y2} ${x2} ${y2}` }]
      }))
    }
    draw()
    const watch = new ResizeObserver(draw)
    if (board.current) watch.observe(board.current)
    return () => watch.disconnect()
  }, [result?.made, usable, now, all])

  if (!result) return <Empty>There is no map yet. Submit all evidence first.</Empty>
  if (data.stale) return <Empty>Evidence was added after this analysis. Submit all evidence again to draw the map.</Empty>

  const near = chosen && chain(chosen, out)
  const look = (id) => `node ${near && !near.has(id) ? 'far' : ''} ${chosen === id ? 'on' : ''}`
  const pick = (id) => setChosen(chosen === id ? null : id)
  const passages = result.timeline.passages
  const first = (c) => passages.findIndex((p) => p.segment_id === c.segment_id)
  const place = (c) => (first(c) < 0 ? passages.length : first(c)) // the timeline is already in order, across midnight too
  const inOrder = [...claims].sort((a, b) => place(a) - place(b))
  const labels = now?.findings ?? {}
  const fallen = result.findings.filter((f) => labels[f.id]?.changed)
  const gone = (t) => absent.has(t.from) || absent.has(claims.find((c) => c.id === t.from)?.evidence_id)
  return (
    <div className="map">
      <Built story={story} evidence={evidence} at={last} setAt={(n) => setAt(n === ids.length - 1 ? null : n)} />
      <section>
        <div className="title"><h2>What rests on what</h2></div>
        <p className="lead">Choose any point to follow its threads. Doubt a document to see what falls without it. Code does this with the same rules as the analysis, without AI.</p>
        <p className="fallen" aria-live="polite">
          {absent.size === 0 ? 'Nothing is doubted.' : fallen.length === 0 ? 'Everything still stands.'
            : `${fallen.length} of ${result.findings.length} findings weaken: ${fallen.map((f) => f.id).join(', ')}.`}
          {absent.size > 0 && <button className="plain" onClick={() => { setDoubted(new Set()); setAt(null) }}>Put everything back</button>}
        </p>
        <div className="scroll">
          <div className="threads" ref={board}>
            <svg aria-hidden="true">
              {lines.map((t, n) => <path key={n} d={t.d} className={`${t.kind} ${!near ? '' : near.has(t.from) && near.has(t.to) ? 'shown' : 'far'} ${gone(t) ? 'cut' : ''}`} />)}
            </svg>
            <div>
              <div className="title"><h3>Documents</h3></div>
              {data.evidence.map((e) => (
                <div key={e.id} data-id={e.id} className={`${look(e.id)} ${absent.has(e.id) ? 'absent' : ''}`}>
                  <button onClick={() => { pick(e.id); open([], e.id) }}>{e.name}</button>
                  <label className="tick"><input type="checkbox" checked={absent.has(e.id)} disabled={ids.indexOf(e.id) > last}
                    onChange={() => setDoubted((d) => { const x = new Set(d); x.has(e.id) ? x.delete(e.id) : x.add(e.id); return x })} /> Doubt it</label>
                </div>
              ))}
            </div>
            <div>
              <div className="title"><h3>Claims by time</h3></div>
              {inOrder.map((c) => {
                const status = now?.claims[c.id] ?? c.status
                return (
                  <div key={c.id} data-id={c.id} className={`${look(c.id)} ${status === 'set aside' ? 'absent' : ''}`}>
                    <button onClick={() => { pick(c.id); open([c]) }}>
                      <span className={`status ${status.replace(' ', '-')}`}>{first(c) >= 0 && `${passages[first(c)].time} `}{STATUS[status] ?? 'Set aside'}</span>
                      <span className="two">{c.text}</span>
                    </button>
                  </div>
                )
              })}
            </div>
            <div>
              <div className="title"><h3>Findings</h3></div>
              {result.findings.map((f) => (
                <div key={f.id} data-id={f.id} className={look(f.id)}>
                  <button onClick={() => { pick(f.id); if (f.supports.length) open(f.supports) }}>
                    <span>{f.id} <Label is={labels[f.id]?.label ?? f.label} />{labels[f.id]?.changed && <small> was {f.label}</small>}</span>
                    <span className="two">{f.text}</span>
                    {labels[f.id]?.changed && <small>{labels[f.id].why}</small>}
                  </button>
                </div>
              ))}
            </div>
            {missing.length > 0 && (
              <div>
                <div className="title"><h3>Not in the file yet</h3></div>
                {missing.map((m) => (
                  <div key={m.id} data-id={m.id} className={`${look(m.id)} lacking ${data.decisions[m.id]?.state === 'found' ? 'found' : ''}`}>
                    <button onClick={() => { pick(m.id); open([m.seen_in]) }}><span>{m.id}{data.decisions[m.id] && ` ${data.decisions[m.id].state}`}</span><span className="two">{m.what}</span></button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
        <p className="hint key"><span><i className="for" />speaks for it</span><span><i className="against" />speaks against it</span><span><i className="rests" />rests on it</span><span><i className="missing" />could settle it</span></p>
        {(hidden > 0 || all) && <p className="hint">{all ? 'Every claim that other evidence speaks to is shown. ' : `${hidden} more claims have no finding resting on them. `}<button className="plain" onClick={() => setAll(!all)}>{all ? 'Show only what findings rest on' : 'Show them too'}</button></p>}
      </section>
    </div>
  )
}
