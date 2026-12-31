import '@fontsource-variable/anek-latin/wdth.css'
import '@fontsource/tiro-devanagari-hindi/400.css'
import '@fontsource-variable/league-gothic/wdth.css'
import './style.css'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { get, post, send } from './api.js'
import Board from './Board.jsx'
import Collect from './Collect.jsx'
import Findings from './Findings.jsx'
import CaseMap from './Map.jsx'
import { Missing, WhatIf } from './Ahead.jsx'
import { Log, Report, Steps } from './Others.jsx'
import { App, Source, model, useApp } from './parts.jsx'

const TABS = { collect: ['Evidence', Collect], board: ['Case board', Board], findings: ['Reasoning', Findings], map: ['Evidence map', CaseMap], missing: ['Missing evidence', Missing], whatif: ['What if', WhatIf], steps: ['Next steps', Steps], log: ['Log', Log], report: ['Report', Report] }
const SIGNS = {
  collect: 'M4 8h16v12H4zM8 8V4h8v4M9 13h6', board: 'M4 4h7v9H4zM15 4h5v5h-5zM15 13h5v7h-5zM4 17h7v3H4z', findings: 'M9 18h6M10 21h4M12 3a6 6 0 0 0-3 11v1h6v-1a6 6 0 0 0-3-11z',
  map: 'M3 6a2 2 0 1 0 4 0 2 2 0 1 0-4 0M17 5a2 2 0 1 0 4 0 2 2 0 1 0-4 0M10 19a2 2 0 1 0 4 0 2 2 0 1 0-4 0M7 6l10-1M6 8l5 9M18 7l-5 10', missing: 'M4 10.5a6.5 6.5 0 1 0 13 0 6.5 6.5 0 1 0-13 0M15.5 15.5L20 20',
  whatif: 'M6 3v18M6 12h6a5 5 0 0 0 5-5V4M14 7l3-3 3 3', steps: 'M4 6l2 2 3-4M4 16l2 2 3-4M13 6h7M13 16h7', log: 'M4 12a8 8 0 1 0 16 0 8 8 0 1 0-16 0M12 8v4l3 2', report: 'M6 3h9l4 4v14H6zM9 12h7M9 16h7',
}
const STEP = {
  claims: 'Splitting the documents into claims', judge: 'Comparing every claim with the other evidence', rivals: 'Looking for other explanations',
  timeline: 'Checking who was where, and when', findings: 'Writing the findings', skeptic: 'The Skeptic is attacking the findings', done: 'Setting the labels', ahead: 'Looking for missing evidence and other ways it could have happened',
}
const here = () => (TABS[location.hash.slice(1)] ? location.hash.slice(1) : 'collect')

/** How the analysis is going, on every tab that depends on it. */
function Status({ data, run }) {
  const r = data.result
  if (run.state === 'running') return <div className="runner" aria-live="polite"><p><Progress step={run.step} /></p></div>
  if (!r) return null
  return (
    <div className={`runner ${data.stale ? 'stale' : ''}`} aria-live="polite">
      {data.stale ? <p>Evidence was added after this analysis. <a href="#collect">Submit all evidence again</a> to include it.</p> : <p>{made(r)}</p>}
    </div>
  )
}
const Progress = ({ step }) => <><progress max={Object.keys(STEP).length} value={Object.keys(STEP).indexOf(step) + 1} />{STEP[step] ?? 'Working'}. A live run takes about a minute and a half.</>
const made = (r) => `${r.mode === 'saved' ? 'Saved run' : 'Live run'} from ${new Date(r.made).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}, ${r.seconds} seconds. ${model(r.models.main)} investigated, ${model(r.models.skeptic)} attacked.`

/** The one button that turns the collected evidence into a case. Evidence that was analysed before gets its saved result, anything new needs a live run. */
function Submit({ data, run, start, signed, busy }) {
  const [asking, setAsking] = useState(false)
  const r = data.result
  const done = r && !data.stale
  const live = data.live && asking
  const submit = () => signed(async () => { if (!data.saved) return setAsking(true); if (await start('saved')) location.hash = 'board' })
  return (
    <div className="submit" aria-live="polite">
      <p>
        {run.state === 'running' ? <Progress step={run.step} />
          : run.state === 'failed' ? `The last run failed, so nothing was changed. ${run.problem}`
          : done ? `All evidence is submitted. ${made(r)}`
          : live ? 'The AI works through all evidence now. This takes about a minute and a half and needs the access code.'
          : data.saved ? 'Every file is locked. This evidence was analysed before, so its saved result appears at once.'
          : data.live ? 'Every file is locked. This evidence is new, so the AI has to analyse it live.'
          : 'This evidence is new, and live analysis is switched off here. Start the case again to use the saved result.'}
      </p>
      {run.state !== 'running' && (
        <div className="actions">
          {live ? (
            <form onSubmit={async (e) => { e.preventDefault(); if (await start('live', new FormData(e.target).get('code'))) setAsking(false) }}>
              <label>Access code <input name="code" type="password" autoComplete="off" autoFocus required /></label>
              <button disabled={busy}>Start</button>
              <button type="button" className="plain" onClick={() => setAsking(false)}>Cancel</button>
            </form>
          ) : <>
            {data.live && (done || data.saved) && <button className="second" onClick={() => signed(() => setAsking(true))}>Run it live</button>}
            {done ? <a className="go" href="#board">Open the case board</a> : <button className="main" disabled={busy || !(data.saved || data.live)} onClick={submit}>Submit all evidence</button>}
          </>}
        </div>
      )}
    </div>
  )
}

/** Closes an open box as soon as something outside it is pressed. */
const shut = (e) => { if (!e.currentTarget.contains(e.relatedTarget)) e.currentTarget.open = false }

/** A name that is changed by double-clicking it, or with Enter. */
const edits = (go) => ({ tabIndex: 0, title: 'Double-click to edit', onDoubleClick: go, onKeyDown: (e) => e.key === 'Enter' && go() })

/** Asked once, when the evidence is submitted. The case and every decision in it are logged under this name. */
function SignIn({ now, last, busy, save, close }) {
  const box = useRef(null)
  useEffect(() => box.current.showModal(), [])
  return (
    <dialog ref={box} onClose={close} aria-labelledby="who">
      <div className="title"><h2 id="who">{now ? 'Change the name' : 'Who is opening this case?'}</h2></div>
      <form onSubmit={(e) => { e.preventDefault(); save(new FormData(e.target).get('officer')) }}>
        <p>{now ? 'From now on, decisions are logged under the new name. Earlier ones keep the old name.' : 'The case and every decision you make in it are logged under your name.'}</p>
        <label>Your name and rank <input name="officer" maxLength="80" pattern=".*\S.*" defaultValue={now || last} autoFocus required /></label>
        <div className="actions"><button disabled={busy}>{now ? 'Save name' : 'Open the case'}</button><button type="button" className="plain" onClick={close}>Cancel</button></div>
      </form>
    </dialog>
  )
}

/** What the case is, in the words of the officer in charge. */
function About() {
  const { data, describe, busy } = useApp()
  const [writing, setWriting] = useState(false)
  if (!writing) {
    return (
      <div className="case">
        <h1 {...edits(() => setWriting(true))}>{data.title}</h1>
        <details className="notice" onBlur={shut}>
          <summary aria-label="About this case" title="About this case">!</summary>
          <p tabIndex="-1">{data.notice || 'Nobody has described this case yet.'}{data.written_by && ` Written by ${data.written_by}.`}</p>
        </details>
      </div>
    )
  }
  return (
    <form className="case" onSubmit={async (e) => { e.preventDefault(); if (await describe(Object.fromEntries(new FormData(e.target)))) setWriting(false) }}>
      <label>Title of the case <input name="title" maxLength="120" defaultValue={data.title} autoFocus required /></label>
      <label>Description <textarea name="notice" rows="3" maxLength="600" defaultValue={data.notice} placeholder="What happened, where and when, and anything a reader should know first" /></label>
      <div className="actions"><button disabled={busy}>Save description</button><button type="button" className="plain" onClick={() => setWriting(false)}>Cancel</button></div>
    </form>
  )
}

/** Decisions are kept on the server as they are made. This is the copy an officer takes away. */
function Save({ fail }) {
  const box = useRef(null)
  const { data } = useApp()
  const file = async () => {
    box.current.open = false
    try {
      const a = document.createElement('a')
      a.href = URL.createObjectURL(new Blob([JSON.stringify({ ...data, log: (await get('log')).entries }, null, 1)], { type: 'application/json' }))
      a.download = `${data.title.toLowerCase().replace(/[^a-z0-9]+/g, '-')}.json`
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 1000)
    } catch (e) { fail(e) }
  }
  const report = () => { box.current.open = false; location.hash = 'report'; setTimeout(print, 400) }
  return (
    <details className="save" ref={box} onBlur={shut}>
      <summary>Save</summary>
      <div tabIndex="-1">
        <p>Your decisions are kept as you make them. Take a copy with you:</p>
        <button disabled={!data.result} onClick={report}><b>The report</b><span>{data.result ? 'To print, or as a PDF' : 'Ready after the analysis'}</span></button>
        <button onClick={file}><b>The whole case file</b><span>Evidence, claims, findings and the log, as one JSON file</span></button>
      </div>
    </details>
  )
}

function Main() {
  const [data, setData] = useState(null)
  const [tab, setTab] = useState(here())
  const [source, setSource] = useState(null)
  const [run, setRun] = useState({ state: 'idle' })
  const [problem, setProblem] = useState(null)
  const [busy, setBusy] = useState(false)
  const [asked, setAsked] = useState(null) // what goes on once there is a name
  const [last, setLast] = useState('')
  const [district, setDistrict] = useState(null)

  const fail = useCallback((e) => setProblem(e.message), [])
  const load = useCallback(() => get('case').then((d) => { setData(d); setDistrict((x) => x ?? d.district ?? d.districts[0]) }), [])
  // Every action goes the same way: do it, read the case again, and show a refusal in the server's own words.
  const act = async (work) => {
    setBusy(true)
    setProblem(null)
    try {
      const answer = await work()
      await load()
      return answer ?? true
    } catch (e) {
      fail(e)
      return null
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    load().then(() => get('run')).then(setRun).catch(fail)
    const move = () => { setTab(here()); setSource(null); scrollTo(0, 0) }
    addEventListener('hashchange', move)
    return () => removeEventListener('hashchange', move)
  }, [])
  useEffect(() => {
    if (run.state !== 'running') return
    const timer = setInterval(() => get('run').then((r) => { setRun(r); if (r.state !== 'running') load().then(() => { if (r.state !== 'failed' && here() === 'collect') location.hash = 'board' }).catch(fail) }, fail), 1000)
    return () => clearInterval(timer)
  }, [run.state])

  const evidence = useMemo(() => Object.fromEntries((data?.evidence ?? []).map((e) => [e.id, e])), [data])
  if (!data) return <p className="blank">{problem ?? 'Opening the case.'}</p>

  // Whatever needs a name waits here until there is one.
  const signed = (then) => (data.officer ? then() : new Promise((done) => setAsked({ go: () => done(then()) })))
  const signIn = async (name) => { if (await act(() => post('officer', { name }))) { setLast(name); setAsked(null); asked.go?.() } }
  const openCase = (id) => act(async () => { await post(`open/${id}`); setSource(null); setRun(await get('run')) })
  const app = {
    data, evidence, source, busy, openCase, district, setDistrict, fail,
    open: (hits, id) => setSource({ id: id ?? hits[0].evidence_id, hits }),
    close: () => setSource(null),
    addLetter: () => act(async () => { const r = await post('evidence/letter'); setSource({ id: r.id, hits: [] }) }),
    addFile: (form) => act(async () => { const r = await send('evidence', form); setSource({ id: r.id, hits: [] }) }),
    readRecording: (form) => act(() => send('recording/read', form)),
    release: (id, person) => act(() => post(`segments/${id}/release`, { person })),
    noteMissing: (id, state) => signed(() => act(() => post(`missing/${id}`, { state }))),
    askWhatIf: (text, code) => act(() => post('whatif', { text, code })),
    describe: (about) => signed(() => act(() => post('about', about))),
    decide: (id, decision, note) => signed(() => act(() => post(`findings/${id}/decision`, { decision, note }))),
  }
  const start = (mode, code = '') => act(async () => { setRun(await post('run', { mode, code })) })
  const Screen = TABS[tab][1]
  const withSource = ['missing', 'whatif'].includes(tab)
  const r = data.result
  const count = { collect: data.evidence.length, board: r?.claims.length, findings: r?.findings.length, missing: r?.ahead?.missing?.items.length, whatif: r?.ahead?.scenarios?.items.length }
  // The first tab may still have to appear. Then the file chooser opens.
  const upload = () => { const there = tab === 'collect'; location.hash = 'collect'; setTimeout(() => { document.querySelector('.add').scrollIntoView(); document.querySelector('.add input[type=file]').click() }, there ? 0 : 150) }
  return (
    <App value={app}>
      <aside className="panel">
        <a className="name" href="/" aria-label="RE:VEAL, back to the home page" />
        <nav aria-label="Case file" style={{ '--at': Object.keys(TABS).indexOf(tab) }}>{Object.entries(TABS).map(([k, [title]]) => <a key={k} href={`#${k}`} aria-current={k === tab ? 'page' : undefined}><svg className="icon" viewBox="0 0 24 24" aria-hidden="true"><path d={SIGNS[k]} /></svg><span>{title}</span>{count[k] > 0 && <small>{count[k]}</small>}</a>)}</nav>
        <div className="cases">
          <div role="group" aria-label="Case">
            {data.cases.map((c) => <button key={c.id} aria-pressed={c.id === data.open} disabled={busy} onClick={() => c.id !== data.open && openCase(c.id)}>{c.label}</button>)}
          </div>
          <button className="again" disabled={busy || run.state === 'running'} onClick={() => act(async () => { await post('restart'); setSource(null); setRun({ state: 'idle' }); location.hash = 'collect' })}>Start the case again</button>
        </div>
      </aside>
      <header className="top">
        <About key={data.open} />
        <Save fail={fail} />
        <button className="upload" onClick={upload}>Upload evidence</button>
        {data.officer && <p className="who" {...edits(() => setAsked({}))}><small>Now using this system</small><b>{data.officer}</b></p>}
      </header>
      <main className={withSource ? 'with-source' : ''}>
        <div className="screen">
          {problem && <p className="problem" role="alert">{problem} <button className="plain" onClick={() => setProblem(null)}>Dismiss</button></p>}
          {!['collect', 'report'].includes(tab) && <Status data={data} run={run} />}
          <Screen />
          {tab === 'collect' && <Submit data={data} run={run} start={start} signed={signed} busy={busy} />}
        </div>
        {withSource && <Source />}
      </main>
      {asked && <SignIn now={data.officer} last={last} busy={busy} save={signIn} close={() => setAsked(null)} />}
    </App>
  )
}

createRoot(document.getElementById('root')).render(<Main />)
