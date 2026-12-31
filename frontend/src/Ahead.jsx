import { useState } from 'react'
import { Empty, Quote, useApp } from './parts.jsx'

const STATES = { 'asked for': 'Asked for', found: 'Found', 'not available': 'Not available' }
const None = ({ result, what }) => (!result ? <Empty>Nothing has been analysed yet. Submit all evidence first.</Empty> :
  <p className="blank">{result.ahead?.problem ? `The findings are finished, but this part failed. ${result.ahead.problem}` : `The AI found no ${what} for this file.`}</p>
)

export function Missing() {
  const { data, noteMissing, busy } = useApp()
  const items = data.result?.ahead?.missing?.items ?? []
  if (!items.length) return <None result={data.result} what="missing evidence" />
  const got = items.filter((m) => data.decisions[m.id]).length
  return (
    <section className="ahead">
      <h2>Evidence worth looking for</h2>
      <p className="lead">The file points to these things but does not contain them. An AI suggested them, and code checked that each one rests on real words in the file. What could settle the most open findings comes first.</p>
      <p className="hint">{got} of {items.length} followed up.</p>
      <ol>
        {items.map((m) => (
          <li key={m.id}>
            <p className={`hurry ${m.hurry.replace(' ', '-')}`}>{{ now: 'Now, it may disappear', today: 'Today', 'this week': 'This week' }[m.hurry]}</p>
            <div>
              <h3>{m.what}</h3>
              <p>{m.why}</p>
              <p className="from">Where: {m.where}</p>
              <Quote q={m.seen_in} />
              <dl className="either"><div><dt>One way</dt><dd>{m.if_yes}</dd></div><div><dt>The other way</dt><dd>{m.if_no}</dd></div></dl>
              {m.settles.length > 0 && <p className="from">Could settle: {m.settles.map((id) => data.result.findings.find((f) => f.id === id)).filter(Boolean).map((f) => `${f.id} (${f.text.length > 90 ? `${f.text.slice(0, 88).trim()}…` : f.text})`).join('; ')}</p>}
              <div className="states" role="group" aria-label={`What became of ${m.id}`}>
                {Object.entries(STATES).map(([k, v]) => <button key={k} aria-pressed={data.decisions[m.id]?.state === k} disabled={busy} onClick={() => noteMissing(m.id, k)}>{v}</button>)}
                {data.decisions[m.id] && <span>{data.decisions[m.id].officer}</span>}
              </div>
            </div>
          </li>
        ))}
      </ol>
    </section>
  )
}

function Scenario({ s, start }) {
  const { data } = useApp()
  const [shown, setShown] = useState(start)
  return (
    <li className="scenario">
      <button className="head" onClick={() => setShown(!shown)} aria-expanded={shown}>
        {s.asked && <small>You asked: {s.asked}</small>}
        <b>{s.title}</b>
        <span>{s.needs}</span>
      </button>
      {shown && (
        <div className="tale">
          <ol>
            {s.steps.map((x, n) => <li key={n} className={x.seen_in ? 'known' : 'imagined'}>{x.seen_in ? <Quote q={x.seen_in} /> : <p>{x.text} <small>Imagined</small></p>}</li>)}
          </ol>
          <div className="sides">
            {[['fits', 'What fits'], ['clashes', 'What clashes']].map(([k, title]) => s[k].length > 0 && (
              <div key={k}><h4>{title}</h4>{s[k].map((q, n) => <Quote key={n} q={q}><span className="from">{q.reason}</span></Quote>)}</div>
            ))}
          </div>
          {s.breaks.length > 0 && <p className="caution">This can only be so if a confirmed finding is wrong: {s.breaks.map((id) => data.result.findings.find((f) => f.id === id)?.text).join(' ')}</p>}
          {s.weakest_point && <div className="skeptic"><h4>The Skeptic on its weakest point</h4><p>{s.weakest_point}</p><p><b>Check first:</b> {s.first_check}</p></div>}
          <div><h4>If this were so, look for</h4><ul className="plainlist">{s.look_for.map((x) => <li key={x}>{x}</li>)}</ul></div>
          <div><h4>A new question for the case</h4><p className="angle">{s.angle}</p></div>
        </div>
      )}
    </li>
  )
}

export function WhatIf() {
  const { data, askWhatIf, busy } = useApp()
  const [asking, setAsking] = useState(false)
  const items = data.result?.ahead?.scenarios?.items ?? []
  if (!data.result) return <None result={null} />
  return (
    <section className="ahead">
      <h2>What if it happened another way?</h2>
      <p className="lead">These are ideas to test, not findings. They describe the access, knowledge and tools it would have taken, and never a person in the file. The one that breaks the fewest confirmed findings comes first.</p>
      {data.live && !data.stale && (
        <form className="ask" onSubmit={async (e) => { e.preventDefault(); const form = e.target; setAsking(true); if (await askWhatIf(form.text.value, form.code.value)) form.text.value = ''; setAsking(false) }}>
          <label>Ask your own <input name="text" maxLength="300" required placeholder="What if the lock was opened with a copied key?" /></label>
          <label>Access code <input name="code" type="password" autoComplete="off" required /></label>
          <button disabled={busy}>{asking ? 'Imagining it' : 'Imagine it'}</button>
        </form>
      )}
      {items.length ? <ol className="scenarios">{items.map((s, n) => <Scenario key={`${data.result.made}${s.id}`} s={s} start={n === 0} />)}</ol> : <None result={data.result} what="other way it could have happened" />}
    </section>
  )
}
