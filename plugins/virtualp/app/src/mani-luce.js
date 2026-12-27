// Le mani "potenziate" degli stili futuristici: scheletro luminoso, mirini, energia fra le due mani.
const OSSA = [[0, 1, 2, 3, 4], [0, 5, 6, 7, 8], [5, 9, 10, 11, 12], [9, 13, 14, 15, 16], [13, 17, 18, 19, 20], [0, 17]]
const TINTA = { ologramma: '125 230 255', codice: '70 255 140', spazio: '190 200 255' }

export function disegnaMani(tela, stile, viste, gesto, ora, chiaro, sempre) { // sempre: chi presenta non si vede per intero, le mani si disegnano in ogni stile
  const c = tela.getContext('2d'), w = innerWidth, h = innerHeight
  if (tela.width !== w || tela.height !== h) { tela.width = w; tela.height = h }
  c.clearRect(0, 0, w, h)
  const tinta = TINTA[stile] ?? (sempre && '255 205 140'); if (!tinta || !viste.length) return
  const col = a => `rgb(${chiaro ? '10 90 130' : tinta} / ${a})`, t = ora / 1000
  c.lineCap = c.lineJoin = 'round'
  for (const m of viste) {
    if (!m.punti) continue
    const attiva = m.tipo !== 'aperta' && m.tipo !== 'dorso' && m.tipo !== 'riposo', forza = attiva ? 1 : 0.35
    for (const [spessore, a] of [[7, 0.12], [1.6, 0.75]]) { // alone e linea
      c.lineWidth = spessore; c.strokeStyle = col(a * forza); c.beginPath()
      for (const o of OSSA) o.forEach((k, i) => (i ? c.lineTo(m.punti[k].x, m.punti[k].y) : c.moveTo(m.punti[k].x, m.punti[k].y)))
      c.stroke()
    }
    c.fillStyle = col(0.9 * forza); for (const k of [4, 8, 12, 16, 20]) { c.beginPath(); c.arc(m.punti[k].x, m.punti[k].y, 3, 0, 7); c.fill() }
    if (m.tipo === 'indica' || m.tipo === 'info' || m.tipo === 'pizzico') for (const [r, v, n] of [[24, 1.4, 3], [32, -0.9, 2]]) { // mirino a archi
      c.strokeStyle = col(0.85); c.lineWidth = 2
      for (let i = 0; i < n; i++) { const a = t * v + (i * Math.PI * 2) / n, q = m.tipo === 'pizzico' ? r * 0.72 : r; c.beginPath(); c.arc(m.px, m.py, q, a, a + 1.1); c.stroke() }
    }
  }
  if (gesto.modo && viste.length > 1) { // energia fra le mani: più fitta per l'esplosione
    const [a, b] = viste, da = [a.px, a.py, b.px, b.py], d = Math.hypot(da[2] - da[0], da[3] - da[1]) || 1
    const nx = -(da[3] - da[1]) / d, ny = (da[2] - da[0]) / d
    for (let k = 0; k < (gesto.modo === 'zoom' ? 1 : 4); k++) {
      c.strokeStyle = col(gesto.modo === 'zoom' ? 0.7 : 0.55); c.lineWidth = k ? 1.2 : 2; c.beginPath()
      for (let i = 0; i <= 24; i++) {
        const s = i / 24, o = gesto.modo === 'zoom' ? 0 : Math.sin(s * Math.PI) * (Math.sin(s * 23 + t * 17 + k * 9) + Math.sin(s * 41 - t * 29 + k * 4)) * 11
        c.lineTo(da[0] + (da[2] - da[0]) * s + nx * o, da[1] + (da[3] - da[1]) * s + ny * o)
      }
      c.stroke()
    }
  }
}

// Il testo che si "decifra" quando compare una scheda
export function decifra(el, segni) {
  const testo = el.textContent, inizio = performance.now()
  if (!testo || matchMedia('(prefers-reduced-motion: reduce)').matches) return
  const passo = () => {
    if (!el.isConnected) return
    const n = Math.floor(((performance.now() - inizio) / 450) * testo.length)
    el.textContent = n >= testo.length ? testo : testo.slice(0, n) + [...testo.slice(n)].map(c => (c === ' ' ? c : segni[Math.floor(Math.random() * segni.length)])).join('')
    if (n < testo.length) requestAnimationFrame(passo)
  }
  passo()
}
