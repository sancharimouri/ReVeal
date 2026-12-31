import { useEffect, useState } from 'react'
import { get, post } from './api.js'
import { Empty, Label, LABELS, model, useApp } from './parts.jsx'

const URGENCY = { now: 'Now', today: 'Today', 'this week': 'This week' }
const name = (d) => d[0].toUpperCase() + d.slice(1)

export function Steps() {
  const { data, district, setDistrict, openCase, fail } = useApp()
  const [{ steps, note }, setSteps] = useState({ steps: [] })
  useEffect(() => {
    let current = true
    get(`steps?district=${encodeURIComponent(district)}`).then((r) => current && setSteps(r), fail)
    return () => { current = false }
  }, [district])
  if (!data.district) return (
    <div className="blank">
      <p>The next steps are written for districts in India, so there are none for this case.</p>
      <div className="actions"><button onClick={() => openCase('shop')}>Open the invented case</button></div>
    </div>
  )
  return (
    <section className="steps">
      <div className="switch" role="group" aria-label="District">
        {data.districts.map((d) => <button key={d} aria-pressed={d === district} onClick={() => setDistrict(d)}>{name(d)}</button>)}
      </div>
      <p className="lead">Places and records to check for a phone theft. These steps come from published sources, not from AI, and they never change a finding. {note}</p>
      {Object.entries(URGENCY).map(([u, title]) => {
        const some = steps.filter((s) => s.urgency === u)
        return some.length > 0 && (
          <div key={u} className={`when ${u.replace(' ', '-')}`}>
            <h2>{title}</h2>
            <ul>
              {some.map((s) => (
                <li key={s.text} className={s.from}>
                  <b>{s.text}</b>
                  <p>{s.why}</p>
                  <p className="from">{s.from === 'district' ? `Only for ${name(district)}. ` : ''}<a href={s.source.link} target="_blank" rel="noreferrer">{s.source.title}</a>{s.source.page ? `, page ${s.source.page}` : ''}, {s.source.date}</p>
                </li>
              ))}
            </ul>
          </div>
        )
      })}
    </section>
  )
}

const when = (t) => new Date(t).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'medium' })
const HIDDEN = new Set(['seq', 'time', 'event', 'prev', 'hash'])

export function Log() {
  const { fail } = useApp()
  const [log, setLog] = useState(null)
  const [test, setTest] = useState(null)
  const [files, setFiles] = useState(null)
  useEffect(() => { get('log').then(setLog, fail) }, [])
  if (!log) return <p className="blank">Reading the log.</p>
  return (
    <section className="log">
      <p className={log.check.ok ? 'good' : 'bad'}>
        {log.check.ok ? `All ${log.check.checked} entries are intact.` : `The log has been changed: ${log.check.problem}.`}
      </p>
      <div className="tests">
        <div>
          <h2>Would a change be noticed?</h2>
          <p>This changes one entry in a copy of the log, then checks both.</p>
          <button onClick={() => post('log/tamper-test').then(setTest, fail)}>Tamper with a copy</button>
          {test && <p className="answer">In the copy, the time of entry {test.changed.seq} ({test.changed.event}) was altered. The check says: <b>{test.copy.problem}</b>. The real log is {test.real.ok ? 'untouched' : 'damaged'}.</p>}
        </div>
        <div>
          <h2>Are the originals unchanged?</h2>
          <p>This takes the fingerprint of every evidence file again.</p>
          <button onClick={() => get('evidence/check').then(setFiles, fail)}>Check the originals</button>
          {files && <p className="answer">{files.ok ? `All ${files.checked} files match their fingerprints.` : `Changed: ${files.changed.join(', ')}.`}</p>}
        </div>
      </div>
      <p className="cols" aria-hidden="true"><span>No.</span><span>What happened</span><span>When</span></p>
      <ol>
        {[...log.entries].reverse().map((e) => (
          <li key={e.seq} value={e.seq}>
            <details>
              <summary><span>{e.seq}</span><b>{e.event}</b><time>{when(e.time)}</time></summary>
              <dl>{Object.entries(e).filter(([k]) => !HIDDEN.has(k)).map(([k, v]) => <div key={k}><dt>{k.replaceAll('_', ' ')}</dt><dd>{typeof v === 'string' ? v : JSON.stringify(v)}</dd></div>)}
                <div><dt>fingerprint</dt><dd>{e.hash}</dd></div></dl>
            </details>
          </li>
        ))}
      </ol>
    </section>
  )
}

export function Report() {
  const { data, evidence } = useApp()
  const r = data.result
  if (!r) return <Empty>There is nothing to report yet. Submit all evidence first.</Empty>
  const groups = [['Accepted by the officer', 'accepted'], ['Rejected by the officer', 'rejected'], ['Not decided yet', undefined]]
  const held = data.evidence.flatMap((e) => e.segments.filter((s) => s.held).map((s) => `${e.name}, ${s.where}`))
  return (
    <article className="report">
      <button className="print" onClick={() => window.print()}>Print or save as PDF</button>
      <h1>{data.title}</h1>
      <p className="lead">{data.notice} {data.officer && `Officer: ${data.officer}. `}Report made {when(new Date())}.</p>
      {data.stale && <p className="caution">Evidence was added after this analysis. Run it again before using this report.</p>}
      {groups.map(([title, d]) => {
        const some = r.findings.filter((f) => data.decisions[f.id]?.decision === d)
        return some.length > 0 && (
          <section key={title}>
            <h2>{title}</h2>
            {some.map((f) => (
              <div key={f.id} className="item">
                <p><Label is={f.label} /> {f.text}</p>
                <p className="why">{f.why}</p>
                {f.supports.filter((q) => !f.review?.unrelated_quotes.includes(q.segment_id)).map((q, n) => <p key={n} className="cite"><q>{q.quote}</q> {evidence[q.evidence_id]?.name}, {q.where}</p>)}
                {data.decisions[f.id] && <p className="by">{data.decisions[f.id].officer}{data.decisions[f.id].note && `: ${data.decisions[f.id].note}`}</p>}
              </div>
            ))}
          </section>
        )
      })}
      {r.cautions.length > 0 && <section><h2>Check before relying on this</h2>{r.cautions.map((c) => <p key={c.evidence_id}>{c.text}</p>)}</section>}
      <section>
        <h2>Evidence examined</h2>
        <table><thead><tr><th scope="col">Evidence</th><th scope="col">Fingerprint</th></tr></thead><tbody>{data.evidence.map((e) => <tr key={e.id}><th scope="row">{e.name}</th><td className="hash">{e.sha256}{e.media_sha256 && <><br />Recording: {e.media_sha256}</>}</td></tr>)}</tbody></table>
      </section>
      <section className="ai-use">
        <h2>How AI was used</h2>
        <ul>
          <li>{model(r.models.main)} split the documents into claims, compared them and proposed findings.</li>
          <li>{model(r.models.skeptic)} tried to break every finding. It could lower a label, never raise one.</li>
          <li>Ordinary code, not AI, checked {r.stats.quotes_checked} quotes word for word, rejected {r.stats.quotes_rejected}, and set every label.</li>
          <li>{r.mode === 'saved' ? `This is a saved run from ${when(r.made)}, shown again without calling any AI.` : `This was a live run, finished ${when(r.made)}.`}</li>
          <li>{held.length ? `The AI did not read: ${held.join('; ')}. Those passages gave it orders.` : 'No passage was held back from the AI.'}</li>
          {data.evidence.filter((e) => e.read_by).map((e) => <li key={e.id}>{e.name}: {e.read_by}</li>)}
          {r.ahead && !r.ahead.problem && <li>Afterwards the same two models suggested {r.ahead.missing?.items.length ?? 0} pieces of missing evidence and {r.ahead.scenarios?.items.length ?? 0} other ways it could have happened. These are ideas to test. They changed no finding and are not part of this report.</li>}
          <li>AI did not name a suspect or rate any person. The steps on the Next steps page come from published guidance, not from AI.</li>
        </ul>
        <h3>What each label means</h3>
        <dl>{Object.entries(LABELS).map(([k, v]) => <div key={k}><dt><Label is={k} /></dt><dd>{v}</dd></div>)}</dl>
      </section>
    </article>
  )
}
