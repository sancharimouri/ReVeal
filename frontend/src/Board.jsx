import { useEffect, useRef, useState } from 'react'
import { RECORDINGS, STATUS, useApp } from './parts.jsx'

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

function Add() {
  const { data, addLetter, addFile, busy } = useApp()
  const [shown, setShown] = useState(false)
  return (
    <div className="add">
      {data.letter && !data.letter.added && (
        <div className="incoming">
          <p>An anonymous letter has arrived at the station.</p>
          <button onClick={addLetter} disabled={busy}>Add the letter</button>
        </div>
      )}
      <button className="plain" onClick={() => setShown(!shown)} aria-expanded={shown}>Add another document</button>
      {shown && (
        <form onSubmit={async (e) => { e.preventDefault(); if (await addFile(new FormData(e.target))) setShown(false) }}>
          <label>Text file <input type="file" name="file" accept=".txt,.md,.csv" required /></label>
          <label>Name <input name="name" maxLength="80" required /></label>
          <label>Kind
            <select name="kind" defaultValue="document">
              {Object.entries(data.kinds).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
          <p className="hint">Use invented or public text only. A live run sends it to an AI service.</p>
          <button disabled={busy}>Lock and add</button>
        </form>
      )}
    </div>
  )
}

export default function Board() {
  const { data, open, source } = useApp()
  const [chosen, setChosen] = useState(null)
  const result = data.result
  const order = Object.keys(STATUS)
  const claims = result ? [...result.claims].sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status)) : []
  const pick = (c) => {
    setChosen(chosen === c.id ? null : c.id)
    open([c])
  }
  return (
    <>
      {result && <Night result={result} />}
      <div className="columns">
        <section className="evidence">
          <h2>Evidence</h2>
          <ul>
            {data.evidence.map((e) => (
              <li key={e.id}>
                <button className={source?.id === e.id ? 'on' : ''} onClick={() => open([], e.id)}>
                  <b>{e.name}</b>
                  <span>{data.kinds[e.kind] === e.name ? '' : `${data.kinds[e.kind]}, `}{e.segments.length} passages</span>
                  {e.segments.some((s) => s.held) && <em className="flag">Text held back</em>}
                  {!e.clock_checked && <em className="flag">Clock not checked</em>}
                </button>
              </li>
            ))}
          </ul>
          <Add />
        </section>
        <section className="claims">
          <h2>Claims</h2>
          {!result && <p className="blank">Nothing has been analysed yet. Show the saved run, or start a live one, to split these documents into claims.</p>}
          <ul>
            {claims.map((c) => (
              <li key={c.id} className={chosen === c.id ? 'open' : ''}>
                <button className="claim" onClick={() => pick(c)} aria-expanded={chosen === c.id}>
                  <span className={`status ${c.status.replace(' ', '-')}`}>{STATUS[c.status]}</span>
                  <span>{c.text}</span>
                  <small>{data.evidence.find((e) => e.id === c.evidence_id)?.name}</small>
                </button>
                {chosen === c.id && c.links.length > 0 && (
                  <ul className="links">
                    {c.links.map((k, n) => (
                      <li key={n}>
                        <button onClick={() => open([k])}>
                          <b>{k.relation === 'supports' ? 'For' : 'Against'}</b>
                          <q>{k.quote}</q>
                          <span>{k.reason}</span>
                          {k.assumes.length > 0 && <span className="assumes">Only if: {k.assumes.join('; ')}</span>}
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            ))}
          </ul>
        </section>
      </div>
    </>
  )
}
