// Every refusal from the server is one plain sentence, so it can be shown as it is.
async function call(path, options) {
  let answer
  try {
    answer = await fetch(`/api/${path}`, options)
  } catch {
    throw new Error('The server cannot be reached. Check the connection and try again.')
  }
  const body = await answer.json().catch(() => null)
  if (!answer.ok) throw new Error(typeof body?.detail === 'string' ? body.detail : 'That did not work. Check what you entered and try again.')
  return body
}

export const get = (path) => call(path)
export const post = (path, body) =>
  call(path, { method: 'POST', ...(body && { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }) })
export const send = (path, form) => call(path, { method: 'POST', body: form })
