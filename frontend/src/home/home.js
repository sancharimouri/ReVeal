import './home.css'
import './birds.js'

/* The scroll moves a camera along one thread that already lies on the ground, all the way. It runs through
   round holes, and each hole leads into the other colour. One plain 2D canvas, far things first.
   The words have a canvas of their own on top, always as sharp as the screen. */
const ART = Object.fromEntries(Object.entries(import.meta.glob('./art/*.webp', { eager: true, query: '?url', import: 'default' })).map(([k, v]) => [k.slice(6, -5), v]))
const INKS = ['#ffcb05', '#000']
const D = 9 // how deep one chapter is
const FLOOR = -1.12 // the ground, below the eye
const RED = '#e0140c' // the main thread, nothing else
const story = document.querySelector('#story'), [canvas, sheet] = story.querySelectorAll('canvas'), ctx = canvas.getContext('2d'), pen = sheet.getContext('2d')
const sections = [...story.querySelectorAll('section')], END = sections.length // behind the last chapter there is one more room: black and empty

// What stands or hangs beside the thread: [picture, how far out from the words, depth, height, place above the ground if it hangs].
// Everything that stands has its feet on the ground, so the thread always runs behind or under it, never across it.
const CAST = [
  { side: -1, things: [['detective', 1.35, 4.3, 2.3], ['mailbox', -.55, 7.2, 1.7]] },
  { side: 1, things: [['officer', 1.0, 7.0, 2.2], ['file', -.55, 6.7, .75], ['print', -.45, 7.8, .8, .85], ['bag', .35, 8.2, .7, .95]] },
  { side: -1, things: [['guard', 1.0, 7.0, 1.95], ['tea', -.6, 6.7, .55], ['clock', -.35, 7.7, .8, .85], ['victim', 1.95, 8.3, 1.95]] },
  { side: 1, things: [['cctv', .75, 6.9, 1.1, .5], ['recorder', 1.1, 6.8, .95], ['phone', -.5, 7.8, .8, .75], ['scooter', -.5, 8.2, 1.15]] },
  { side: -1, things: [['hooded', 1.0, 7.0, 2.2], ['stamp', -.55, 6.7, .7], ['lock', -.4, 7.8, .75, .85]] },
  { side: 1, things: [['raven', 1.0, 7.0, 2.1], ['ledger', -.6, 6.7, .7], ['glass', -.4, 7.8, .85, .85]] },
  { side: -1, things: [['spool', .95, 6.8, 1.35], ['print', -.45, 7.4, .65, .8], ['phone', .25, 7.8, .65, .95], ['bag', 1.0, 7.6, .65, .75], ['drive', 1.85, 8.2, .65, .9]] },
  { side: 1, things: [['mailbox_gone', 1.0, 7.0, 2.0], ['shoe', -.55, 6.7, .55], ['drive', -.35, 7.7, .7, .85], ['cuffs', .4, 8.2, .7, .95]] },
  { side: -1, things: [['jogger', 1.0, 6.9, 2.1], ['golfball', -.6, 6.7, .5], ['golfer', 1.95, 8.3, 1.95], ['sedan', -.35, 8.3, 1.15]] },
  { side: 1, things: [['detective', 1.0, 7.0, 2.2], ['shoe', -.55, 6.7, .5], ['victim', 2.0, 8.4, 1.95]] },
  { side: -1, things: [['judge', 1.0, 7.0, 2.2], ['cuffs', -.35, 7.6, .75, .85], ['scales', 1.7, 8.3, 1.4]] },
]

const clamp = (v, a, b) => Math.min(b, Math.max(a, v)), mix = (a, b, t) => a + (b - a) * t
const soft = (t) => { t = clamp(t, 0, 1); return t * t * t * (t * (t * 6 - 15) + 10) } // starts and stops without a jolt
const noise = (n) => { const s = Math.sin(n * 127.1) * 43758.5453; return s - Math.floor(s) }

/** Which side of the picture belongs to the thread at depth z: always the one without the words. -1 left, 1 right. */
function lean(z) {
  const t = z / D - .5, n = Math.floor(t), side = (k) => -CAST[clamp(k, 0, CAST.length - 1)].side
  return mix(side(n), side(n + 1), soft((t - n - .1) / .8))
}
/** The road the camera follows: one wide, slow bend from chapter to chapter. */
const road = (z) => -.42 * lean(z)
/** The thread lies along the road and wanders a little. In the black room it leaves the picture, so nobody sees its end. */
function thread(z) {
  const over = Math.max(0, z - END * D - 1.4)
  return road(z) + .34 * Math.sin(z * .62 + .8) + .1 * Math.sin(z * 1.31) + .4 * over ** 2
}

let ease = 1, slow = 16 // on a computer that cannot keep up, the drawings get a little coarser while they fly past. At rest they are always sharp
let W, H, F, dpr, sharp, narrow, texts = [], small = 1
// The title: RE, VEAL and the slash as outlines. How wide it is, where the slash stands, where VEAL begins.
const TITLE = { wide: 5858, cut: 2045, second: 2416 }, WHOLE = [...document.querySelectorAll('#big path')].map((p) => new Path2D(p.getAttribute('d')))
/** The letters have thousands of specks, too many to draw anew for every step of the scroll: while they move, a picture of them does. */
const SPAN = [[-8, 1643], [2408, 5866], [1695, 2395]], TOP = -139, TALL = 1269
function plates(k) {
  return INKS.map((ink) => WHOLE.map((path, i) => {
    const c = document.createElement('canvas'), g = c.getContext('2d'), q = k * 1.7 * sharp, [from, to] = SPAN[i]; c.width = Math.ceil((to - from) * q); c.height = Math.ceil(TALL * q)
    g.scale(q, q); g.translate(-from, -TOP); g.fillStyle = ink; g.fill(path); return c
  }))
}
/** Every dot of the canvas on exactly one dot of the screen: at 110% zoom the page is not a whole number of dots wide, and stretching it to fit blurs everything. */
function fit(c, scale, e = 1) { c.width = Math.ceil(W * scale * e); c.height = Math.ceil(H * scale * e); c.style.width = `${Math.ceil(W * scale) / scale}px`; c.style.height = `${Math.ceil(H * scale) / scale}px`; c.style.imageRendering = e === 1 && scale === devicePixelRatio ? 'pixelated' : '' }
function grain(e) { ease = e; slow = 16; const real = Math.min(devicePixelRatio || 1, 1.5); dpr = real * e; fit(canvas, real, e) }
function measure() {
  W = story.clientWidth; H = canvas.parentElement.clientHeight; sharp = Math.min(devicePixelRatio || 1, 2)
  grain(1); fit(sheet, sharp); written = ''
  narrow = W < H * .9; F = narrow ? H * .5 : Math.min(H * .82, W * .56); small = narrow ? .8 : .86
  texts = sections.map((s, n) => {
    const top = n === 0, words = s.querySelector('h1, h2').textContent.trim(), more = s.querySelector('.copy p').textContent
    const body = top ? (narrow ? 24 : Math.max(28, H * .046)) : narrow ? Math.max(16, H * .021) : clamp(H * .026, 17, 25), left = narrow || top || CAST[n].side < 0 ? W * .06 : W * .54
    ctx.font = `500 ${body}px 'Besley Variable'`
    const small = wrap(more, narrow ? W * .88 : top ? W * .8 : Math.min(W * .34, body * 25))
    if (top) { // on a phone the halves stand on two lines
      const k = narrow ? Math.min(W * .6 / 3442, H * .24 / 2400) : Math.min(W * .4115 / TITLE.wide, H * .25 / 1000), y = (narrow ? H * .14 : H * .27) + 130 * k, high = (narrow ? 2300 : 1130) * k
      return { top, plates: plates(k), k, x: left, y, body, small, under: y + high + body * .5, box: [0, 0, W * (narrow ? 1 : .9), y + high + body * (narrow ? 8 : 2)] }
    }
    const wide = narrow ? W * .88 : W * .39
    let size = narrow ? Math.min(W * .19, H * .1) : Math.min(W * .098, H * .21)
    const lay = () => { ctx.font = `400 ${size}px 'League Gothic Variable'`; return wrap(words.toUpperCase(), wide) }
    let lines = lay(); while (Math.max(...lines.map((l) => ctx.measureText(l).width)) > wide || lines.length > 4) { size *= .95; lines = lay() }
    const high = lines.length * size * .86 + body * 1.1 + small.length * body * 1.48, y = narrow ? H * .11 : H * .52 - high / 2
    const t = { size, lines, body, small, x: left, y, high, box: [left, y, left + wide, y + high] }; return { ...t, wide, plain: print(t, wide, sharp) }
  })
  const first = texts[0], top = first.under + first.small.length * first.body * 1.4 + first.body * (narrow ? .25 : .5); begin.style.top = `${top}px`; first.box[3] = top + begin.offsetHeight + 12
  large.n = -1
  places = [...fixed].map((e) => { const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2] })
}
/** Letters are slow to draw at a new size, so each text is drawn once in both inks: at its true size, and large for when it flies past. */
function print(t, wide, fine) {
  return INKS.map((ink) => {
    const c = document.createElement('canvas'), g = c.getContext('2d'); c.width = Math.ceil(wide * fine) + 2; c.height = Math.ceil((t.high + t.body) * fine); g.scale(fine, fine); g.fillStyle = ink; g.textBaseline = 'top'
    g.font = `400 ${t.size}px 'League Gothic Variable'`; t.lines.forEach((l, i) => g.fillText(l, 0, i * t.size * .86))
    g.font = `500 ${t.body}px 'Besley Variable'`; t.small.forEach((l, i) => g.fillText(l, 0, t.lines.length * t.size * .86 + t.body * 1.1 + i * t.body * 1.48)); return c
  })
}
const large = { n: -1, print: null }
function wrap(text, wide) {
  const out = []; let line = ''
  for (const w of text.split(' ')) { const next = line ? `${line} ${w}` : w; if (line && ctx.measureText(next).width > wide) { out.push(line); line = w } else line = next }
  return [...out, line]
}

const pictures = {}
function picture(name, high = 0) { // each in three sizes: a small figure far away is drawn from a small picture
  if (!ART[name]) return null
  if (!pictures[name]) { // unpacked ahead of time, or the first look at each one would make the scroll stumble
    const p = pictures[name] = [], big = narrow ? 600 : 900
    fetch(ART[name]).then((r) => r.blob()).then((b) => Promise.all([4, 2, 1].map((k) => createImageBitmap(b, { resizeHeight: big / k, resizeQuality: 'high' })))).then((all) => { p.push(...all); for (const i of p) ctx.drawImage(i, 0, 0, 1, 1); again() }, () => { delete pictures[name] })
  }
  const p = pictures[name]; return p?.find((i) => i.height >= high) || p?.at(-1)
}

let written = '', cam = 0, speed = 0, now = 0, flow = 0, eye, cos, sin, roll, croll, sroll, mid, horizon
/** Set the camera at depth cam: it looks along the road, and leans into the bend like a plane. */
function aim() {
  const yaw = Math.atan((road(cam + 2.2) - road(cam - .2)) / 2.4); eye = road(cam); cos = Math.cos(yaw); sin = Math.sin(yaw)
  roll = -yaw * .22; croll = Math.cos(roll); sroll = Math.sin(roll)
  mid = W / 2 + (narrow ? 0 : lean(cam) * W * .19); horizon = H * mix(narrow ? .76 : .715, narrow ? .62 : .47, soft(cam / (D * .55)))
}
/** From a place in the world to the screen. The last number is the distance from the camera. */
function see(x, y, z) {
  const dx = x - eye, dz = z - cam, d = Math.max(dz * cos + dx * sin, .02), px = (dx * cos - dz * sin) * F / d, py = -y * F / d
  return [mid + px * croll - py * sroll, horizon + px * sroll + py * croll, d]
}

function rim(n) { const [x, y, d] = see(road(n * D), .05, n * D); return [x, y, 1.5 * F / d] }
const rough = (n, a) => 1 + .012 * Math.sin(a * 5 + n) + .009 * Math.sin(a * 13 + n * 2) + .004 * Math.sin(a * 41 + n * 5) // cut by hand
/** The chapter whose ground is seen at this point of the screen. */
function ground(x, y, n, ports) {
  while (ports[n + 1] && Math.hypot(x - ports[n + 1][0], y - ports[n + 1][1]) < ports[n + 1][2] * rough(n + 1, Math.atan2(y - ports[n + 1][1], x - ports[n + 1][0]))) n++
  return n
}
function hole(n, on = ctx) { // the round opening between chapter n - 1 and n
  const [x, y, r] = rim(n)
  on.beginPath()
  for (let i = 0; i <= 150; i++) { const a = i / 150 * Math.PI * 2, k = r * rough(n, a); on.lineTo(x + Math.cos(a) * k, y + Math.sin(a) * k) }
  return r
}

const DEEP = 17
function marks(t, p, n, ports) { // cuts in the lino that fly past along the road. The faster the scroll, the longer they get
  const calm = 1 - soft((cam - END * D + 1) / 3.4); if (!calm) return // they die down in the black room
  const reading = soft((p + .2) / .25) * soft((.98 - p) / .22), long = Math.min(Math.abs(speed) * .17, 2.6)
  const inks = [new Path2D(), new Path2D()]
  for (let i = 0; i < 84; i++) {
    const far = ((noise(i * 1.7) * DEEP - cam - flow) % DEEP + DEEP) % DEEP + .5, z = cam + far, a = noise(i * 3.3) * Math.PI * 2, r = 1.75 + noise(i * 7.7) * 3.2
    const l = .3 + noise(i * 5.1) * .45 + long, x = Math.cos(a) * r, y = Math.sin(a) * r * .8 + .15, half = z + l * .3
    const [x1, y1, d] = see(road(z) + x, y, z), [x2, y2] = see(road(z + l) + x, y, z + l), [mx, my] = see(road(half) + x, y, half)
    if (t?.top && mx < W * .65 && my > H * .8) continue // the first screen has more words down there
    if (mx < -200 || mx > W + 200 || my < -200 || my > H + 200) continue
    const [bx, by, cx, cy] = t?.box || [0, 0, -W, -H], out = Math.max(bx - mx, mx - cx, by - my, my - cy) / (W * .06) // thinner towards the words, gone behind them
    const w = Math.min(.017 * F / d, 6) * soft((DEEP - far) / 5) * mix(1, soft(out) * soft((my - 40) / 70), reading) * calm; if (w < .25) continue
    const nx = y2 - y1, ny = x1 - x2, k = w / (Math.hypot(nx, ny) || 1)
    const to = inks[(ground(mx, my, n, ports) + 1) % 2]; to.moveTo(x1, y1); to.quadraticCurveTo(mx + nx * k, my + ny * k, x2, y2); to.quadraticCurveTo(mx - nx * k, my - ny * k, x1, y1);to.closePath()
  }
  inks.forEach((q, i) => { ctx.fillStyle = INKS[i]; ctx.fill(q) })
}

const thick = (d) => H * (narrow ? .0052 : .0088) * (1.9 / d) ** .55 // thinner than real distance would make it up close, so it stays fine
/** The thread, from under the camera to as far as the eye goes */
function lay(n, ports) {
  let last, z = cam + .75, on = -1, left = [], right = []
  const at = (z) => { const [x, y, d] = see(thread(z), FLOOR, z); return [x, y, d, ground(x, y, n, ports)] }
  const put = () => { ctx.fillStyle = RED; ctx.beginPath(); for (const q of [...left, ...right.reverse()]) ctx.lineTo(...q); ctx.fill(); left = []; right = [] }
  const add = ([x, y, d]) => { const dx = x - last[0], dy = y - last[1], l = Math.hypot(dx, dy) || 1, w = thick(d) / 2, nx = -dy / l * w, ny = dx / l * w; if (!left.length) { left.push([last[0] + nx, last[1] + ny]); right.push([last[0] - nx, last[1] - ny]) } left.push([x + nx, y + ny]); right.push([x - nx, y - ny]) }
  for (; z < cam + 30; z += Math.max(.035, (z - cam) * .022)) {
    let p = at(z); const k = Math.min(Math.floor(z / D), END); if (k > n && ports[k] && p[3] < k) break // out of sight behind the rim
    if (last && p[3] !== on) { // find the rim exactly, so no gap shows
      let a = z - Math.max(.035, (z - cam) * .022), b = z; for (let i = 0; i < 7; i++) { const m = (a + b) / 2; at(m)[3] === on ? a = m : b = m }
      const edge = at(b); add(edge); put(); last = edge
    }
    if (last) add(p)
    last = p; on = p[3]
  }
  if (left.length) put()
  const nicks = [new Path2D(), new Path2D()] // the twist shows only close by, in the colour of the ground
  for (z = Math.ceil((cam + 1.2) / .07) * .07; z < cam + 3.4; z += .07) {
    const [x, y, d, k] = at(z), [x2, y2] = at(z + .05), w = thick(d) * .5, l = Math.hypot(x2 - x, y2 - y) || 1, ux = (x2 - x) / l, uy = (y2 - y) / l, to = nicks[k % 2]
    to.moveTo(x + (-uy - ux * .8) * w, y + (ux - uy * .8) * w); to.lineTo(x + (uy + ux * .8) * w, y + (-ux + uy * .8) * w)
  }
  ctx.lineWidth = Math.max(.8, H * .0013); nicks.forEach((q, i) => { ctx.strokeStyle = INKS[i]; ctx.stroke(q) })
}

function thing([name, out, dz, h, up], n, ink, port) { // port: the hole we see it through, none for what is on this side
  const z = n * D + dz
  const x = road(z) - CAST[n].side * out * (narrow ? .55 : 1), [sx, sy, d] = see(x, up ?? FLOOR, z); if (d < .4) return
  const high = h * small * F / d, pic = picture(name, high * dpr); if (!pic) return
  const wide = high * pic.width / pic.height; if (sx + wide < 0 || sx - wide > W) return
  const mid = up === undefined ? sy - high / 2 : sy, half = Math.hypot(wide, high) / 2, off = port ? Math.hypot(sx - port[0], mid - port[1]) : 0; if (port && off - half > port[2]) return
  ctx.save(); if (port && off + half > port[2] * .97) { hole(n); ctx.clip() } // cutting is slow, so only where a figure really crosses the rim
  ctx.translate(sx, sy)
  if (up === undefined) { ctx.rotate(roll); ctx.drawImage(pic, -wide / 2, -high, wide, high) }
  else { // it hangs on a fine thread from somewhere above, on a phone from the words
    ctx.translate(0, -H * 1.5); ctx.rotate(roll + Math.sin(now / 1100 + dz * 3) * .012 + clamp(speed, -9, 9) * .0016); ctx.translate(0, H * 1.5)
    ctx.strokeStyle = ink; ctx.lineWidth = thick(d) * .55; ctx.beginPath(); ctx.moveTo(0, port ? Math.min(port[1] - Math.sqrt(Math.max(0, port[2] ** 2 - (sx - port[0]) ** 2)) - sy, -high * .47) : narrow ? Math.min(texts[n].box[3] + 8 - sy, -high * .47) : -H * 3); ctx.lineTo(0, -high * .47); ctx.stroke(); ctx.drawImage(pic, -wide / 2, -high / 2, wide, high)
  }
  ctx.restore()
}

/** How far the title has been cut open. 0: whole, 1: both halves have left the picture. */
const opened = () => soft((cam / D - .06) / .5)
/** Where RE, VEAL and the slash stand on the screen, and how large. The camera goes through the cut: the halves slide away to both sides. */
function halves(t, o) {
  const k = t.k * (1 + o * .7), cx = t.x + TITLE.cut * t.k, y = H * .4 + (t.y - H * .4) * k / t.k, side = o * W * 1.05
  return { k, at: [[cx - TITLE.cut * k - side, y + side * .1], [(narrow ? t.x - TITLE.second * k : cx - TITLE.cut * k) + side, y + (narrow ? 1190 * k : 0) - side * .1], [cx - TITLE.cut * k * Math.max(0, 1 - o * 2), y]], thin: Math.max(0, 1 - o * 2) }
}
function title(t, ink) {
  const o = opened(); if (o >= 1) return
  const { k, at, thin } = halves(t, o); pen.fillStyle = ink
  WHOLE.forEach((path, i) => {
    if (i === 2 && !thin) return; pen.save(); pen.translate(...at[i]); pen.scale(i === 2 ? k * thin : k, k)
    if (o && flying) pen.drawImage(t.plates[INKS.indexOf(ink)][i], SPAN[i][0], TOP, SPAN[i][1] - SPAN[i][0], TALL); else pen.fill(path); pen.restore()
  })
  pen.font = `600 ${t.body}px 'Besley Variable'`; pen.textBaseline = 'top'; t.small.forEach((l, i) => pen.fillText(l, Math.round(t.x - o * W * 1.05), Math.round(t.under + i * t.body * 1.4)))
}
function words(n, ink) { // they come out of the distance, wait to be read, and pass by
  const t = texts[n], p = cam / D - n; if (n === 0) return title(t, ink)
  const d = 1 + 8 * (1 - clamp((p + .02) / .36, 0, 1)) ** 3 - .9 * clamp((p - .6) / .34, 0, 1) ** 2.4
  if (d < .12 || p < .02) return
  const [x0, y0, x1, y1] = t.box, vx = d > 1 ? (x0 + x1) / 2 : mid, vy = d > 1 ? (y0 + y1) / 2 : H * .48, k = 1 / d, i = INKS.indexOf(ink)
  if (Math.abs(k - 1) < .002) { pen.save(); pen.setTransform(1, 0, 0, 1, 0, 0); pen.drawImage(t.plain[i], Math.round(t.x * sharp), Math.round(t.y * sharp)); pen.restore(); return } // at rest: point for point
  if (k > 1 && large.n !== n) { large.n = n; large.print = print(t, t.wide, sharp * 2) }
  const c = k > 1 ? large.print[i] : t.plain[i], f = k > 1 ? sharp * 2 : sharp; pen.drawImage(c, vx + (t.x - vx) * k, vy + (t.y - vy) * k, c.width / f * k, c.height / f * k)
}

function room() { return clamp(Math.floor(cam / D), 0, END) }
function draw() {
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0); aim()
  const n = room(), ink = INKS[(n + 1) % 2], ports = []
  ctx.fillStyle = INKS[n % 2]; ctx.fillRect(0, 0, W, H)
  for (let k = n + 1; k <= Math.min(n + 3, END); k++) { ports[k] = rim(k); hole(k); ctx.fillStyle = INKS[k % 2]; ctx.fill() }
  marks(texts[n], cam / D - n, n, ports); lay(n, ports)
  for (let k = Math.min(n + 2, END - 1); k >= n; k--) for (const t of far(k)) if (k * D + t[2] > cam) thing(t, k, INKS[(k + 1) % 2], ports[k])
}
/** The words, on their own canvas. Nothing is done when nothing has changed. */
let flying = false // while the title moves a picture of it does, as soon as it rests it is drawn point for point
function write() {
  const n = room(), now = `${cam.toFixed(4)} ${n === 0 && flying}`; if (now === written) return
  written = now; aim(); pen.setTransform(sharp, 0, 0, sharp, 0, 0); pen.clearRect(0, 0, W, H); if (n === END) return
  words(n, INKS[(n + 1) % 2]); const [x, y, r] = rim(n + 1), [x0, y0, x1, y1] = texts[n].box
  if (n === 0 && !opened()) { const t = texts[0], right = t.x + TITLE.wide * t.k; if (Math.hypot(Math.max(0, x - right), Math.max(0, y - t.y - 1000 * t.k)) > r * 1.02) return } // the title lies whole beside the hole
  if (r > 1 && x0 < x + r && x1 > x - r && y0 < y + r && y1 > y - r) { pen.save(); hole(n + 1, pen); pen.clip(); pen.clearRect(0, 0, W, H); words(n, INKS[n % 2]); pen.restore() } // in the other ink where the hole is
}
const far = (n) => CAST[n].things.toSorted((a, b) => b[2] - a[2])

/** Scroll to depth: a little quicker through the holes, a little slower where there is something to read. */
function target() {
  const y = scrollY + 1, beyond = clamp((y - finale()) / H / .6 + 1, 0, 1); if (beyond) return (END + .45 * (1 - (1 - beyond) ** 1.6)) * D // into the black room, and there it comes to rest
  let n = sections.findLastIndex((s) => s.offsetTop + story.offsetTop <= y); n = Math.max(n, 0)
  const s = sections[n], p = clamp((y - s.offsetTop - story.offsetTop) / s.offsetHeight, 0, 1), c = p * 2 - 1
  return (n + (n ? .5 + (.6 * c + .4 * c ** 3) / 2 : p + .2 * p * p * (p - 1))) * D
}

/** The scroll position where the story has come to rest and the film begins to open. */
const finale = () => story.offsetTop + story.offsetHeight - H

/** One step of a soft spring. It has weight: a turn of the wheel never makes it jump. */
function glide(at, v, go, dt) {
  const w = 2 / .42, x = w * dt, e = 1 / (1 + x + .48 * x * x + .235 * x ** 3), gap = at - go, pull = (v + w * gap) * dt
  return [go + (gap + pull) * e, (v - w * pull) * e]
}

/** The film opens like one more hole, in the middle of the black, with the red thread as its rim. */
const house = document.querySelector('.house'), ring = house.querySelector('.ring')
let iris = 0, irisSpeed = 0, seen = -1
function open() {
  if (iris === seen) return; seen = iris; const all = iris > .999, r = iris * Math.hypot(W, H) * .53, points = []
  if (!all) for (let i = 0; i < 90; i++) { const a = i / 90 * Math.PI * 2, k = r * rough(END, a); points.push([(W / 2 + Math.cos(a) * k).toFixed(1), (H / 2 + Math.sin(a) * k).toFixed(1)]) }
  house.style.clipPath = all ? 'none' : `polygon(${points.map((q) => `${q[0]}px ${q[1]}px`).join()})`; house.inert = iris < .5; ring.style.display = all ? 'none' : ''; ring.firstElementChild.setAttribute('points', points.join(' '))
}

let running = false, shown = -1, before = 0, touched = 0, drawn = 0, rest
const begin = document.querySelector('.start'), hint = document.querySelector('.scroll'), body = document.body.classList
function frame(t) {
  running = false; if (document.hidden) return
  const dt = clamp(t - before, 1, 50), went = t - before; before = t; now = t
  const past = scrollY > finale() + H * 1.6, aimed = past ? 1 : clamp((scrollY - finale()) / (H * .8), 0, 1)
  if (past) { iris = 1; irisSpeed = 0 } else { [iris, irisSpeed] = glide(iris, irisSpeed, aimed, dt / 1000); if (Math.abs(iris - aimed) < .0008) iris = aimed }
  open(); body.toggle('past', past || cam > (END + .12) * D)
  if (past) { cam = target(); speed = 0; body.add('off'); body.remove('titled'); return }
  if (Math.abs(speed) > 1 && went < 200) { slow = mix(slow, dt, .06); if (slow > 27 && ease > .7) grain(Math.max(.7, ease * .84)) }
  const go = target(); if (Math.abs(go - cam) > D * 2.5) cam = go - Math.sign(go - cam) * D * .5; // a long way is a cut, never a race through every chapter
  [cam, speed] = glide(cam, speed, go, dt / 1000); flow += dt * .0021
  const moving = Math.abs(speed) > .02 || Math.abs(iris - aimed) > 0, n = Math.min(room(), END - 1), o = opened()
  if (!moving && ease < 1) { grain(1); drawn = 0 }
  if (moving || t - drawn > 30) { drawn = t; draw() }
  flying = moving; write()
  begin.style.translate = `${-o * 110}vw`; hint.style.opacity = 1 - clamp(o * 14, 0, 1); body.toggle('off', o >= 1); body.toggle('titled', o < 1)
  if (n !== shown) { shown = n; for (const [i, a] of [...rail.children].entries()) i === n ? a.setAttribute('aria-current', 'step') : a.removeAttribute('aria-current'); for (let i = n; i < n + 3; i++) CAST[i]?.things.forEach((x) => picture(x[0])) }
  tone()
  // At rest only the marks drift by, at half the pictures a second. After a minute without a hand on it, all of it stops.
  if (moving) again(); else if (t - touched < 60000 && cam < (END + .4) * D) { clearTimeout(rest); rest = setTimeout(again, 20) }
}
function again() { clearTimeout(rest); if (!running) { running = true; requestAnimationFrame(frame) } }
const touch = () => { touched = performance.now(); again() }

const rail = document.querySelector('.rail')
rail.append(...sections.map((s) => { const a = document.createElement('a'); a.href = `#${s.id}`; const t = document.createElement('span'); t.textContent = s.dataset.name; a.append(t); return a }))

const bar = document.querySelector('.bar'), fixed = [document.querySelector('.bar .wordmark'), ...document.querySelectorAll('.bar nav > *'), ...rail.children], printed = [...document.querySelectorAll('#film, #proof, .cta, .duo')]
let places = []
function tone() { // each part of the menu takes the ink that can be read on whatever is behind it
  const flying = document.body.classList.contains('flying'), n = room(), [x, y, r] = flying && n < END ? rim(n + 1) : [0, 0, 0], tops = printed.map((e) => [e, e.getBoundingClientRect().top])
  if (!flying) document.body.classList.toggle('titled', document.querySelector('h1').getBoundingClientRect().bottom > 0)
  const under = tops.findLast((q) => q[1] < 40)?.[0]; bar.style.background = under ? getComputedStyle(under).getPropertyValue('--paper') : '' // the printed pages pass below the bar, not through it
  fixed.forEach((e, i) => {
    const [ex, ey] = places[i] || [0, 40], page = tops.findLast((q) => q[1] < ey)?.[0], css = page && getComputedStyle(page), k = (n + (Math.hypot(ex - x, ey - y) < r)) % 2
    const two = page ? ['--paper', '--ink'].map((v) => css.getPropertyValue(v)) : flying ? [INKS[k], INKS[1 - k]] : ['', '']
    if (e.dataset.on !== two.join()) { e.dataset.on = two.join(); e.style.setProperty('--paper', two[0]); e.style.setProperty('--ink', two[1]) }
  })
}
addEventListener('scroll', tone, { passive: true })
const menu = document.querySelector('.menu')
addEventListener('click', (e) => { if (!menu.contains(e.target) || e.target.closest('a')) menu.open = false }); addEventListener('keydown', (e) => e.key === 'Escape' && (menu.open = false))

/** Go to a chapter at once, to the place where its words can be read. Only the prompt on the first screen glides. */
function jump(id, slide) {
  if (id === 'film') { scrollTo({ top: finale() + H * .9, behavior: 'instant' }); iris = 1; irisSpeed = 0; cam = target(); speed = 0; touch(); return true }
  const s = sections.find((x) => x.id === id); if (!s) return false
  scrollTo({ top: story.offsetTop + s.offsetTop + (s === sections[0] ? 0 : s.offsetHeight * .5), behavior: 'instant' }); if (!slide) { cam = target(); speed = 0 }
  touch(); return true
}

const video = document.querySelector('#film video'), play = document.querySelector('.play')
play.hidden = false; video.controls = false // without this script the browser's own controls stay
play.addEventListener('click', () => { video.controls = true; video.play().catch(() => { play.hidden = false }); video.focus() })
for (const [e, away] of [['play', true], ['pause', false], ['ended', false]]) video.addEventListener(e, () => { play.hidden = away || video.seeking })
video.addEventListener('seeked', () => { play.hidden = !video.paused })

if (!matchMedia('(prefers-reduced-motion: reduce)').matches && ctx) {
  Promise.all([document.fonts.load("400 100px 'League Gothic Variable'"), document.fonts.load("500 20px 'Besley Variable'")]).catch(() => {}).then(() => {
    document.body.classList.add('flying'); measure(); cam = target(); touch()
    const all = CAST.flatMap((c) => c.things); let i = 0; const next = () => { if (i < all.length) { picture(all[i++][0]); setTimeout(next, 60) } }; setTimeout(next, 700) // a jump should land on a finished picture
    addEventListener('resize', () => { measure(); touch() }); for (const e of ['scroll', 'pointermove']) addEventListener(e, touch, { passive: true })
    document.addEventListener('visibilitychange', touch)
    addEventListener('click', (e) => { const a = e.target.closest('a[href^="#"]'); if (a && jump(a.hash.slice(1), a === hint)) { e.preventDefault(); history.pushState(null, '', a.hash) } })
    addEventListener('popstate', () => jump(location.hash.slice(1) || 'top')); if (location.hash && !jump(location.hash.slice(1))) document.querySelector(location.hash)?.scrollIntoView()
  })
} else tone()
window.__at = (z, t) => { cam = z; now = t; flow = t * .0021; speed = 0; draw(); write() } // for pictures of one exact moment
window.__cam = () => cam
