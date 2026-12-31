import { useEffect, useRef, useState } from 'react'
import { Icon, Player, Source, lots, sortOf, useApp } from './parts.jsx'

const TYPES = { video: /\.(mp4|mov|webm)$/i, audio: /\.(mp3|m4a|wav|ogg|opus)$/i, photo: /\.(jpe?g|png|webp)$/i }
const typeOf = (f) => Object.keys(TYPES).find((k) => TYPES[k].test(f.name))

/** Everything the AI reads is text. Here a recording or picture becomes text: the AI drafts, a person corrects and signs, then it is locked. */
function Add({ added }) {
  const { data, addFile, readRecording, busy } = useApp()
  const [file, setFile] = useState(null)
  const [url, setUrl] = useState(null)
  const [lines, setLines] = useState('')
  const [reading, setReading] = useState(false)
  const type = file && typeOf(file)
  useEffect(() => {
    setLines('')
    if (!file) return
    if (!type) file.text().then((t) => setLines(t.slice(0, 1500)))
    const made = URL.createObjectURL(file)
    setUrl(made)
    return () => { URL.revokeObjectURL(made); setUrl(null) }
  }, [file])
  const read = async (e) => {
    const form = new FormData()
    form.set('file', file)
    form.set('code', e.target.form.code.value)
    setReading(true)
    const draft = await readRecording(form)
    setReading(false)
    if (draft) setLines(draft.lines)
  }
  return (
    <section className="add" aria-label="Add evidence">
      <header><h2>Evidence Collection Box</h2></header>
      <form onSubmit={async (e) => { e.preventDefault(); const form = e.target; if (await addFile(new FormData(form))) { form.reset(); setFile(null); added() } }}>
        <div className="stage">
          <h3>1. Choose a file</h3>
          <label className="drop">
            <input type="file" name="file" accept={`.txt,.md,.csv${data.live ? ',.mp4,.mov,.webm,.mp3,.m4a,.wav,.ogg,.opus,.jpg,.jpeg,.png,.webp' : ''}`} onChange={(e) => setFile(e.target.files[0] ?? null)} required />
            {file ? <><b>{file.name}</b><span>{file.size < 1e5 ? `${Math.ceil(file.size / 1000)} KB` : `${(file.size / 1e6).toFixed(1)} MB`}. Choose another</span></> : <><b>Drop a file here</b><span>or click to choose one</span></>}
          </label>
          <ul className="takes">
            <li><Icon of="text" />Text: TXT, MD, CSV</li>
            {data.live && <><li><Icon of="video" />Video: MP4, MOV, WEBM</li><li><Icon of="audio" />Audio: MP3, M4A, WAV, OGG</li><li><Icon of="pictures" />Pictures: JPG, PNG, WEBP</li></>}
          </ul>
        </div>
        <div className="stage">
          <h3>2. Turn it into text</h3>
          {!file ? <p className="hint">Your file appears here. For a video, a sound recording or a picture, the AI writes a first draft and you correct it.</p>
            : !type ? <><p className="hint">This is text already, so nothing has to be turned.</p><pre>{lines}</pre></>
            : <>
              <input type="hidden" name="kind" value={type} />
              {url && <Player video={type === 'video'} photo={type === 'photo'} src={url} aria-label="The file you chose" />}
              <div className="draft">
                <label>Access code <input name="code" type="password" autoComplete="off" required /></label>
                <button type="button" className="second" disabled={busy} onClick={read}>{reading ? 'Reading the file' : 'Let the AI write a draft'}</button>
              </div>
              <label>{type === 'photo' ? 'What is seen, an empty line between two things' : 'What is seen and heard, one line for each moment'}
                <textarea name="lines" rows="9" required value={lines} onChange={(e) => setLines(e.target.value)} placeholder={type === 'photo' ? 'The lock on the shutter is broken.' : '[00:42] A person lifts the shutter.'} />
              </label>
            </>}
        </div>
        <div className="stage">
          <h3>3. Check it and lock it</h3>
          <label>Name of this evidence <input name="name" maxLength="80" required /></label>
          {type ? <>
            <label>Checked by <input name="person" maxLength="80" defaultValue={data.officer} required /></label>
            {type !== 'photo' && <label className="tick"><input type="checkbox" name="clock" value="yes" /> The clock was compared with a correct clock</label>}
            <p className="hint">{type === 'audio' ? 'The AI can mishear, and it does not know who is speaking.' : type === 'photo' ? 'The AI can miss things or get them wrong.' : 'The AI looks at still pictures some seconds apart, so it can miss things or get them wrong.'} Compare every line with the original.</p>
          </> : (
            <label>Kind
              <select name="kind" defaultValue="document">
                {Object.entries(data.kinds).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </label>
          )}
          <p className="hint">Use invented or public material only. {type ? 'A draft and a live run send it to AI services.' : 'A live run sends it to an AI service.'}</p>
          <button disabled={busy || !file}>Lock and add</button>
        </div>
      </form>
    </section>
  )
}

/** The first tab: everything that belongs to the case goes in here, and is submitted together. */
export default function Collect() {
  const { data, open, source, addLetter, busy } = useApp()
  const box = useRef(null)
  return (
    <>
      <Add added={() => box.current.scrollIntoView()} />
      <section className="bench pair" ref={box} aria-label="Collected evidence">
        <div className="evidence">
          <div className="title"><h2>In the box</h2><span>{lots(data.evidence.length, 'file')}</span></div>
          <div className="scroll">
            {data.letter && !data.letter.added && <div className="incoming"><p>An anonymous letter has arrived at the station.</p><button onClick={addLetter} disabled={busy}>Add the letter</button></div>}
            <ul>
              {data.evidence.map((e) => (
                <li key={e.id}>
                  <button className={source?.id === e.id ? 'on' : ''} onClick={() => open([], e.id)}>
                    <Icon of={sortOf(e.kind)} />
                    <b>{e.name}</b>
                    <span>{data.kinds[e.kind] === e.name ? '' : `${data.kinds[e.kind]}, `}{lots(e.segments.length, 'passage')}</span>
                    {e.read_by && <span>{e.read_by}</span>}
                    {e.segments.some((s) => s.held) && <em className="flag">Text held back</em>}
                    {!e.clock_checked && <em className="flag">Clock not checked</em>}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </div>
        <Source />
      </section>
    </>
  )
}
