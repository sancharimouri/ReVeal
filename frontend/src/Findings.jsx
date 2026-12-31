import { useEffect, useRef, useState } from 'react'
import { Empty, LABELS, Label, Quote, Source, useApp } from './parts.jsx'

const CHECKS = {
  same_thing: 'Is it about the same person, place or object?',
  corrected_later: 'Was a statement corrected later?',
  different_occasions: 'Could these be different occasions?',
  fact_or_hearsay: 'Was it seen, or only heard from someone?',
  clock_or_record: 'Could a clock or record be wrong?',
}
const VERDICTS = { 'finding is right': 'Could not break it', 'finding is not shown directly': 'Not shown directly', 'finding is wrong': 'Says it is wrong' }

const MADE = { undecided: 'Not decided yet', accepted: 'Accepted', rejected: 'Rejected' }

/** Always in view under the reasoning: a person decides, not the AI. */
function Decide({ f }) {
  const { data, decide, busy } = useApp()
  const [note, setNote] = useState('')
  const [changing, setChanging] = useState(false)
  const [rejecting, setRejecting] = useState(false)
  const made = data.decisions[f.id]
  if (made && !changing) {
    return (
      <div className="verdict">
        <span className={`stamp ${made.decision}`}>{MADE[made.decision]}</span>
        <span>{made.officer}{made.note && `: ${made.note}`}</span>
        <button className="plain" onClick={() => { setChanging(true); setRejecting(false) }}>Change</button>
      </div>
    )
  }
  const say = async (decision) => (await decide(f.id, decision, note)) && setChanging(false)
  return (
    <form className="verdict decide" onSubmit={(e) => { e.preventDefault(); if (rejecting) say('rejected') }}>
      {rejecting ? (
        <>
          <label key="why">Why? <input value={note} onChange={(e) => setNote(e.target.value)} maxLength="500" autoFocus /></label>
          <button disabled={busy}>Reject finding</button>
          <button type="button" className="plain" onClick={() => setRejecting(false)}>Cancel</button>
        </>
      ) : (
        <>
          <button type="button" disabled={busy} onClick={() => say('accepted')}>Accept</button>
          <button type="button" disabled={busy} className="second" onClick={() => setRejecting(true)}>Reject</button>
        </>
      )}
    </form>
  )
}

function Reasoning({ f }) {
  const r = f.review
  return (
    <div className="scroll" key={f.id}>
      <p className="text">{f.text}</p>
      <p><Label is={f.label} /> {f.why}</p>
      {f.supports.length > 0 && (
        <div>
          <h3>{f.kind === 'dispute' || f.kind === 'open question' ? 'What the documents say' : 'Why we think so'}</h3>
          {f.supports.map((q, n) => (
            <Quote key={n} q={q}>{r?.unrelated_quotes.includes(q.segment_id) && <em>The Skeptic says this one does not count.</em>}</Quote>
          ))}
        </div>
      )}
      {f.assumes.length > 0 && <div><h3>True only if</h3><ul className="plainlist">{f.assumes.map((a) => <li key={a}>{a}</li>)}</ul></div>}
      {r && (
        <div className="skeptic">
          <h3>What the Skeptic says</h3>
          <p>{r.reason}</p>
          {r.counter_quotes.map((q, n) => <Quote key={n} q={q} />)}
          <p className="verdicts">Three readings: {r.verdicts.map((v) => VERDICTS[v].toLowerCase()).join(', ')}.</p>
          {f.label_before_skeptic !== f.label && <p>Without the Skeptic, this would have been marked {f.label_before_skeptic}.</p>}
          <details><summary>The five questions it had to answer</summary>
            <dl>{Object.entries(CHECKS).map(([k, v]) => <div key={k}><dt>{v}</dt><dd>{r.checks[k]}</dd></div>)}</dl>
          </details>
        </div>
      )}
    </div>
  )
}

const wide = () => matchMedia('(min-width: 1081px)').matches

function Bench({ result }) {
  const { data, open } = useApp()
  const [chosen, setChosen] = useState(null)
  const [only, setOnly] = useState('')
  const pane = useRef(null)
  const state = (f) => data.decisions[f.id]?.decision ?? 'undecided'
  const fits = (f, k) => !k || f.label === k || state(f) === k
  const list = result.findings.filter((f) => fits(f, only))
  const f = list.find((x) => x.id === chosen) ?? list[0]
  // Where there is room for it, the document behind the finding opens beside it.
  useEffect(() => { if (f?.supports.length && wide()) open(f.supports) }, [f?.id])
  const choice = (k, name) => { const n = result.findings.filter((x) => fits(x, k)).length; return <option key={k} value={k} disabled={!n}>{name} ({n})</option> }
  return (
    <section className="bench" aria-label="Findings and their reasoning">
      <div className="findings">
        <div className="title"><h2>Findings</h2>
          <label><span className="sr">Show findings that are</span>
            <select value={only} onChange={(e) => setOnly(e.target.value)}>
              <option value="">All findings</option>
              <optgroup label="How sure it is">{Object.keys(LABELS).map((k) => choice(k, k))}</optgroup>
              <optgroup label="What the officer decided">{Object.entries(MADE).map(([k, v]) => choice(k, v))}</optgroup>
            </select>
          </label>
        </div>
        <ol className="scroll">
          {list.map((x) => (
            <li key={x.id} className="finding">
              <button className={x === f ? 'on' : ''} aria-pressed={x === f} onClick={() => { setChosen(x.id); if (!wide()) pane.current.scrollIntoView() }}>
                <span className="text">{x.text}</span>
                <small><b className={x.label.toLowerCase()} title={LABELS[x.label]}><i />{x.label}</b> {data.decisions[x.id] && MADE[state(x)]}</small>
              </button>
            </li>
          ))}
          {!list.length && <li className="blank">No finding is left in this group.</li>}
        </ol>
      </div>
      <div className="reasoning" ref={pane}>
        <div className="title"><h2>Reasoning</h2></div>
        {f && <><Reasoning f={f} /><Decide key={f.id} f={f} /></>}
      </div>
      <Source />
    </section>
  )
}

const names = (some) => some.map((e) => e.name).join(', ') || 'None'

function Rivals({ result }) {
  const { data } = useApp()
  const { tied, depends_on: depends, doesnt_help: useless, set_aside: aside = [] } = result.ranking
  return (
    <section className="rivals">
      <div className="title"><h2>Explanations that compete</h2></div>
      <p className="lead">{tied
        ? 'The first two are level. The evidence cannot tell them apart yet.'
        : 'The one with the least evidence against it comes first. That does not make it true.'}</p>
      <ol>
        {result.rivals.map((r, n) => {
          const side = (v) => names(data.evidence.filter((e) => !aside.includes(e.id) && r.ratings[e.id] === v))
          return (
            <li key={n}>
              <div><p>{r.explanation}</p><small>To settle it: {r.would_settle}</small></div>
              <dl>
                <div className="for"><dt>For</dt><dd>{side('for')}</dd></div>
                <div className="against"><dt>Against</dt><dd>{side('against')}</dd></div>
              </dl>
            </li>
          )
        })}
      </ol>
      <dl className="matter">
        <div><dt>Decides the order</dt><dd>{names(data.evidence.filter((e) => depends.includes(e.id)))}</dd></div>
        <div><dt>Fits all of them equally</dt><dd>{names(data.evidence.filter((e) => useless.includes(e.id)))}</dd></div>
        <div><dt>Set aside</dt><dd>{names(data.evidence.filter((e) => aside.includes(e.id)))}{aside.length > 0 && '. It repeats others, is unsigned, or was proven wrong.'}</dd></div>
      </dl>
    </section>
  )
}

export default function Findings() {
  const { data } = useApp()
  const result = data.result
  if (!result) return <Empty>There is no reasoning yet. Submit all evidence first.</Empty>
  return (
    <>
      {result.cautions.map((c) => <p key={c.evidence_id} className="caution">{c.text}</p>)}
      <Bench key={`${data.open}${result.made}`} result={result} />
      <Rivals result={result} />
    </>
  )
}
