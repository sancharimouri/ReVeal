/* Crows and bats inside a line of big letters. They have the colour of the page, so they can only be seen where they cross the letters. */
function wings(to, b, bat) {
  const s = b.size, tip = -Math.sin(b.beat) * .75 - .1, at = (x, y) => [b.x + x * s, b.y + y * s]
  to.moveTo(...at(0, -.16))
  for (const k of [1, -1]) {
    to.quadraticCurveTo(...at(k * .4, tip * .7 - .34), ...at(k * 1.05, tip))
    if (bat) { to.quadraticCurveTo(...at(k * .82, tip * .7), ...at(k * .7, tip * .55 + .3)); to.quadraticCurveTo(...at(k * .52, tip * .4 + .06), ...at(k * .36, tip * .2 + .36)); to.quadraticCurveTo(...at(k * .2, .12), ...at(0, .4)) }
    else { to.quadraticCurveTo(...at(k * .62, tip * .5 + .2), ...at(k * .16, .16)); to.lineTo(...at(0, .55)) }
    to.lineTo(...at(0, -.16))
  }
  if (bat) for (const k of [1, -1]) { to.moveTo(...at(0, -.12)); to.lineTo(...at(k * .15, -.42)); to.lineTo(...at(k * .2, -.06)) }
  else { to.moveTo(...at(0, -.38)); to.lineTo(...at(.13, -.12)); to.lineTo(...at(-.13, -.12)) }
}
function haunt(line, colour) {
  const canvas = document.createElement('canvas'), ctx = canvas.getContext('2d'); canvas.ariaHidden = 'true'; line.append(canvas)
  let flock = [], before = 0, running = false, last = null
  function frame(t) {
    const dt = Math.min(t - before, 40) / 1000, w = canvas.width / 2, h = canvas.height / 2, all = new Path2D(); before = t
    for (const b of flock) { b.vy += Math.sin(b.beat * .5) * 30 * dt - 14 * dt; b.x += b.vx * dt; b.y += b.vy * dt; b.beat += b.rate * dt; wings(all, b, b.bat) }
    flock = flock.filter((b) => b.x > -40 && b.x < w + 40 && b.y > -40 && b.y < h + 40)
    ctx.setTransform(2, 0, 0, 2, 0, 0); ctx.clearRect(0, 0, w, h); ctx.fillStyle = colour; ctx.fill(all)
    running = flock.length > 0; if (running) requestAnimationFrame(frame)
  }
  function scare(x, y, way) {
    if (flock.length > 40) return
    const size = canvas.height / 2 * (.13 + Math.random() * .15), v = 110 + Math.random() * 170
    flock.push({ x, y, size, vx: way * v, vy: (Math.random() - .55) * 130, beat: Math.random() * 6, rate: 15 + Math.random() * 11, bat: Math.random() < .4 })
    if (!running) { running = true; before = performance.now(); requestAnimationFrame(frame) }
  }
  function pass(e) {
    const r = canvas.getBoundingClientRect(), x = e.clientX - r.x, y = e.clientY - r.y
    if (!last) { // the first touch: a flock comes in from the side
      canvas.width = r.width * 2; canvas.height = r.height * 2; last = [x, y]; const way = x < r.width / 2 ? 1 : -1
      for (let i = 0; i < 11; i++) scare(way > 0 ? -Math.random() * 38 : r.width + Math.random() * 38, r.height * (.15 + Math.random() * .75), way)
    }
    if (Math.hypot(x - last[0], y - last[1]) < 17) return
    const way = Math.sign(x - last[0]) || 1; last = [x, y]; for (let i = 0; i < 2; i++) scare(x + (Math.random() - .5) * 30, y + (Math.random() - .5) * 34, Math.random() < .8 ? way : -way)
  }
  for (const e of ['pointerenter', 'pointermove', 'pointerdown']) line.addEventListener(e, pass)
  line.addEventListener('pointerleave', () => { last = null })
}
if (!matchMedia('(prefers-reduced-motion: reduce)').matches) { haunt(document.querySelector('.maker'), '#000'); haunt(document.querySelector('.cta h2'), '#ffcb05') }
