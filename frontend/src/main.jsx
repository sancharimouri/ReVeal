import '@fontsource-variable/anek-latin/wdth.css'
import '@fontsource/tiro-devanagari-hindi/400.css'
import './style.css'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { get, post, send } from './api.js'
import Board from './Board.jsx'
import Findings from './Findings.jsx'
import { Log, Report, Steps } from './Others.jsx'
import { App, Source, model } from './parts.jsx'

const TABS = { board: ['Case board', Board], findings: ['Findings', Findings], steps: ['Next steps', Steps], log: ['Log', Log], report: ['Report', Report] }
const STEP = {
  claims: 'Splitting the documents into claims', judge: 'Comparing every claim with the other evidence', rivals: 'Looking for other explanations',
  timeline: 'Checking who was where, and when', findings: 'Writing the findings', skeptic: 'The Skeptic is attacking the findings', done: 'Setting the labels',
}
const here = () => (TABS[location.hash.slice(1)] ? location.hash.slice(1) : 'board')

function Runner({ data, run, start, busy }) {
  const [asking, setAsking] = useState(false)
  const r = data.result
  const running = run.state === 'running'
  return (
    <div className={`runner ${data.stale ? 'stale' : ''}`} aria-live="polite">
      <p>
        {running ? `${STEP[run.step] ?? 'Working'}. A live run takes about a minute.`
          : run.state === 'failed' ? `The last run failed, so nothing was changed. ${run.problem}`
          : !r ? 'Every document is locked. Nothing has been analysed yet.'
          : data.stale ? 'Evidence was added after this analysis. Run it again to include it.'
          : `${r.mode === 'saved' ? 'Saved run' : 'Live run'} from ${new Date(r.made).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}, ${r.seconds} seconds. ${model(r.models.main)} investigated, ${model(r.models.skeptic)} attacked.`}
      </p>
      {!running && (
        <div className="actions">
          {data.saved && (!r || data.stale || r.mode !== 'saved') && <button className={r && !data.stale ? 'second' : ''} disabled={busy} onClick={() => start('saved')}>Show the saved run</button>}
          {data.live && !asking && <button className="second" onClick={() => setAsking(true)}>Run it live</button>}
          {data.live && asking && (
            <form onSubmit={async (e) => { e.preventDefault(); if (await start('live', new FormData(e.target).get('code'))) setAsking(false) }}>
              <label>Access code <input name="code" type="password" autoComplete="off" autoFocus required /></label>
              <button disabled={busy}>Start</button>
              <button type="button" className="plain" onClick={() => setAsking(false)}>Cancel</button>
            </form>
          )}
        </div>
      )}
    </div>
  )
}

function Main() {
  const [data, setData] = useState(null)
  const [tab, setTab] = useState(here())
  const [source, setSource] = useState(null)
  const [run, setRun] = useState({ state: 'idle' })
  const [problem, setProblem] = useState(null)
  const [busy, setBusy] = useState(false)
  const [officer, setOfficer] = useState('')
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
    const timer = setInterval(() => get('run').then((r) => { setRun(r); if (r.state !== 'running') load().catch(fail) }, fail), 1000)
    return () => clearInterval(timer)
  }, [run.state])

  const evidence = useMemo(() => Object.fromEntries((data?.evidence ?? []).map((e) => [e.id, e])), [data])
  if (!data) return <p className="blank">{problem ?? 'Opening the case.'}</p>

  const openCase = (id) => act(async () => { await post(`open/${id}`); setSource(null); setRun(await get('run')) })
  const app = {
    data, evidence, source, busy, openCase, officer, setOfficer, district, setDistrict, fail,
    open: (hits, id) => setSource({ id: id ?? hits[0].evidence_id, hits }),
    close: () => setSource(null),
    addLetter: () => act(async () => { const r = await post('evidence/letter'); setSource({ id: r.id, hits: [] }) }),
    addFile: (form) => act(async () => { const r = await send('evidence', form); setSource({ id: r.id, hits: [] }) }),
    readRecording: (form) => act(() => send('recording/read', form)),
    release: (id, person) => act(() => post(`segments/${id}/release`, { person })),
    decide: (id, decision, note) => act(() => post(`findings/${id}/decision`, { decision, officer, note })),
  }
  const start = (mode, code = '') => act(async () => { setRun(await post('run', { mode, code })) })
  const Screen = TABS[tab][1]
  const withSource = tab === 'board' || tab === 'findings'
  return (
    <App value={app}>
      <header className="top">
        <div className="name">RE<i>:</i>VEAL</div>
        <div className="case"><h1>{data.title}</h1><p>{data.notice}</p></div>
        <div className="switch" role="group" aria-label="Case">
          {data.cases.map((c) => <button key={c.id} aria-pressed={c.id === data.open} disabled={busy} onClick={() => c.id !== data.open && openCase(c.id)}>{c.label}</button>)}
        </div>
        <button className="plain" disabled={busy || run.state === 'running'} onClick={() => act(async () => { await post('restart'); setSource(null); setRun({ state: 'idle' }) })}>Start the case again</button>
      </header>
      <nav aria-label="Case file">{Object.entries(TABS).map(([k, [title]]) => <a key={k} href={`#${k}`} aria-current={k === tab ? 'page' : undefined}>{title}</a>)}</nav>
      <main className={withSource ? 'with-source' : ''}>
        <div className="screen">
          {problem && <p className="problem" role="alert">{problem} <button className="plain" onClick={() => setProblem(null)}>Dismiss</button></p>}
          {tab !== 'report' && <Runner data={data} run={run} start={start} busy={busy} />}
          <Screen />
        </div>
        {withSource && <Source />}
      </main>
    </App>
  )
}

createRoot(document.getElementById('root')).render(<Main />)
