import { useState } from 'react'
import { Label, Quote, useApp } from './parts.jsx'

const CHECKS = {
  same_thing: 'Is it about the same person, place or object?',
  corrected_later: 'Was a statement corrected later?',
  different_occasions: 'Could these be different occasions?',
  fact_or_hearsay: 'Was it seen, or only heard from someone?',
  clock_or_record: 'Could a clock or record be wrong?',
}
const VERDICTS = { 'finding is right': 'Could not break it', 'finding is not shown directly': 'Not shown directly', 'finding is wrong': 'Says it is wrong' }

function Decide({ f }) {
  const { data, decide, officer, busy } = useApp()
  const [note, setNote] = useState('')
  const [changing, setChanging] = useState(false)
  const [rejecting, setRejecting] = useState(false)
  const made = data.decisions[f.id]
  if (made && !changing) {
    return (
      <div className="decided">
        <span className={`stamp ${made.decision}`}>{made.decision === 'accepted' ? 'Accepted' : 'Rejected'}</span>
        <span>{made.officer}{made.note && `: ${made.note}`}</span>
        <button className="plain" onClick={() => { setChanging(true); setRejecting(false) }}>Change</button>
      </div>
    )
  }
  const say = async (decision) => (await decide(f.id, decision, note)) && setChanging(false)
  return (
    <form className="decide" onSubmit={(e) => { e.preventDefault(); say('rejected') }}>
      {rejecting ? (
        <>
          <label>Why? <input value={note} onChange={(e) => setNote(e.target.value)} maxLength="500" autoFocus /></label>
          <button disabled={busy}>Reject finding</button>
          <button type="button" className="plain" onClick={() => setRejecting(false)}>Cancel</button>
        </>
      ) : (
        <>
          <button type="button" disabled={busy || !officer.trim()} onClick={() => say('accepted')}>Accept</button>
          <button type="button" disabled={busy || !officer.trim()} className="second" onClick={() => setRejecting(true)}>Reject</button>
        </>
      )}
    </form>
  )
}

function Finding({ f, start }) {
  const [shown, setShown] = useState(start)
  const r = f.review
  return (
    <li className={`finding ${shown ? 'open' : ''}`}>
      <button className="head" onClick={() => setShown(!shown)} aria-expanded={shown}>
        <Label is={f.label} />
        <span className="text">{f.text}</span>
        <span className="why">{f.why}</span>
      </button>
      {shown && (
        <div className="body">
          {f.supports.length > 0 && (
            <div>
              <h4>{f.kind === 'dispute' || f.kind === 'open question' ? 'What the documents say' : 'Shown by'}</h4>
              {f.supports.map((q, n) => (
                <Quote key={n} q={q}>{r?.unrelated_quotes.includes(q.segment_id) && <em>The Skeptic says this one does not count.</em>}</Quote>
              ))}
            </div>
          )}
          {f.assumes.length > 0 && <div><h4>True only if</h4><ul className="plainlist">{f.assumes.map((a) => <li key={a}>{a}</li>)}</ul></div>}
          {r && (
            <div className="skeptic">
              <h4>The Skeptic’s attack</h4>
              <p>{r.reason}</p>
              <p className="verdicts">Three readings: {r.verdicts.map((v) => VERDICTS[v].toLowerCase()).join(', ')}.</p>
              <dl>{Object.entries(CHECKS).map(([k, v]) => <div key={k}><dt>{v}</dt><dd>{r.checks[k]}</dd></div>)}</dl>
              {r.counter_quotes.map((q, n) => <Quote key={n} q={q} />)}
              {f.label_before_skeptic !== f.label && <p>Without the Skeptic, this would have been marked {f.label_before_skeptic}.</p>}
            </div>
          )}
        </div>
      )}
      <Decide f={f} />
    </li>
  )
}

function Rivals({ result }) {
  const { data } = useApp()
  const { tied, depends_on: depends, doesnt_help: useless, set_aside: aside = [] } = result.ranking
  return (
    <section className="rivals">
      <h2>Explanations that compete</h2>
      <p className="lead">{tied
        ? 'The first two are level. The evidence cannot tell them apart yet.'
        : 'The one with the least evidence against it comes first. That does not make it true.'}</p>
      <div className="scroll">
        <table>
          <thead>
            <tr><th>Explanation</th>{data.evidence.map((e) => <th key={e.id} className="ev">{e.name}</th>)}</tr>
          </thead>
          <tbody>
            {result.rivals.map((r, n) => (
              <tr key={n}>
                <th scope="row">{r.explanation}<small>To settle it: {r.would_settle}</small></th>
                {data.evidence.map((e) => {
                  const v = r.ratings[e.id] ?? 'neutral'
                  return <td key={e.id} className={aside.includes(e.id) ? 'aside' : v}>{{ for: 'For', against: 'Against', neutral: 'Neither' }[v]}</td>
                })}
              </tr>
            ))}
            <tr className="matter">
              <th scope="row">Does it decide the order?</th>
              {data.evidence.map((e) => <td key={e.id}>{aside.includes(e.id) ? 'Set aside. It repeats others, is unsigned, or was proven wrong' : depends.includes(e.id) ? 'Yes, without it the order changes' : useless.includes(e.id) ? 'No, it fits all of them equally' : 'Not alone'}</td>)}
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  )
}

export default function Findings() {
  const { data, officer, setOfficer } = useApp()
  const result = data.result
  if (!result) return <p className="blank">There are no findings yet. Show the saved run, or start a live one.</p>
  return (
    <>
      {result.cautions.map((c) => <p key={c.evidence_id} className="caution">{c.text}</p>)}
      <label className="officer">Officer deciding on these findings
        <input value={officer} onChange={(e) => setOfficer(e.target.value)} maxLength="80" placeholder="Name and rank" />
      </label>
      {!officer.trim() && <p className="hint">Enter your name to accept or reject findings. It is written to the log.</p>}
      <ol className="findings">{result.findings.map((f, n) => <Finding key={`${result.made}${f.id}`} f={f} start={n === 0} />)}</ol>
      <Rivals result={result} />
    </>
  )
}
