// Gli ambienti dietro a chi parla, disegnati su un canvas 2D. Restano scuri o tenui: il protagonista è davanti.
const caso = n => { const x = Math.sin(n * 127.1) * 43758.5453; return x - Math.floor(x) }
export const SEGNI = 'アイウエオカキクケコサシスセソタチツテト0123456789ⅠⅡⅢⅣⅤⅥⅦⅧⅨΑΒΓΔΘΛΞΠΣΦΨΩ+=<>*'

export class Sfondo {
  constructor(tela, tipo, immagine) {
    Object.assign(this, { tela, tipo, c: tela.getContext('2d'), ultimo: -1e9 })
    this.fermo = matchMedia('(prefers-reduced-motion: reduce)').matches
    if (tipo === 'immagine') { this.foto = new Image(); this.foto.onload = () => { this.w = 0 }; this.foto.src = immagine }
  }

  disegna(ora) {
    const w = this.tela.clientWidth, h = this.tela.clientHeight
    if (!w || this.tipo === 'webcam' || this.tipo === 'sfocato') return
    const nuovo = w !== this.w || h !== this.h
    const animato = !this.fermo && ['sala', 'codice', 'spazio'].includes(this.tipo)
    if (!nuovo && (!animato || ora - this.ultimo < (this.tipo === 'codice' ? 60 : 33))) return
    if (nuovo) { this.w = w; this.h = h; this.tela.width = w; this.tela.height = h; this.base = null }
    this.ultimo = ora
    this[this.tipo](this.c, w, h, ora / 1000)
  }

  bianco(c, w, h) { c.fillStyle = '#fbfaf7'; c.fillRect(0, 0, w, h) }
  nero(c, w, h) { c.fillStyle = '#050607'; c.fillRect(0, 0, w, h) }
  immagine(c, w, h) {
    this.nero(c, w, h); const f = this.foto; if (!f.naturalWidth) return
    const k = Math.max(w / f.naturalWidth, h / f.naturalHeight), a = f.naturalWidth * k, b = f.naturalHeight * k
    c.drawImage(f, (w - a) / 2, (h - b) / 2, a, b)
  }

  #fissa(w, h, fn) { // la parte immobile si disegna una volta sola
    if (!this.base) { this.base = Object.assign(document.createElement('canvas'), { width: w, height: h }); fn(this.base.getContext('2d')) }
    this.c.drawImage(this.base, 0, 0)
  }

  spazio(c, w, h, t) {
    this.#fissa(w, h, b => {
      b.fillStyle = '#04060f'; b.fillRect(0, 0, w, h)
      for (const [x, y, r, col] of [[0.2, 0.25, 0.5, '60 50 130'], [0.75, 0.15, 0.45, '20 70 110'], [0.55, 0.6, 0.4, '90 40 80']]) {
        const g = b.createRadialGradient(x * w, y * h, 0, x * w, y * h, r * w); g.addColorStop(0, `rgb(${col} / .34)`); g.addColorStop(1, `rgb(${col} / 0)`); b.fillStyle = g; b.fillRect(0, 0, w, h)
      }
      for (let i = 0; i < 700; i++) { b.fillStyle = `rgb(225 232 255 / ${0.15 + caso(i + 9) * 0.55})`; const r = 0.4 + caso(i + 5) ** 6 * 1.6; b.beginPath(); b.arc(caso(i) * w, caso(i + 0.5) * h, r, 0, 7); b.fill() }
      const R = w * 1.1, x = w * 0.72, y = h + R * 0.86 // il bordo di un pianeta
      const alone = b.createRadialGradient(x, y, R * 0.985, x, y, R * 1.07); alone.addColorStop(0, 'rgb(120 190 255 / .85)'); alone.addColorStop(0.25, 'rgb(80 140 255 / .25)'); alone.addColorStop(1, 'rgb(60 100 255 / 0)')
      b.fillStyle = alone; b.fillRect(0, 0, w, h)
      const g = b.createRadialGradient(x - R * 0.3, y - R * 0.5, 0, x, y, R); g.addColorStop(0, '#16324f'); g.addColorStop(1, '#050b18'); b.fillStyle = g; b.beginPath(); b.arc(x, y, R, 0, 7); b.fill()
    })
    for (let i = 0; i < 90; i++) { // stelle vicine che scorrono piano
      const x = (caso(i + 40) * w + t * (4 + caso(i) * 9)) % w, y = caso(i + 80) * h * 0.8
      c.fillStyle = `rgb(255 255 255 / ${0.35 + 0.45 * Math.sin(t * (0.6 + caso(i)) + i) ** 2})`; c.beginPath(); c.arc(x, y, 0.7 + caso(i + 3) * 1.1, 0, 7); c.fill()
    }
  }

  codice(c, w, h, t) {
    const p = Math.max(15, Math.round(w / 80)), colonne = Math.ceil(w / p), righe = Math.ceil(h / p)
    c.fillStyle = '#020805'; c.fillRect(0, 0, w, h); c.font = `600 ${p * 0.92}px Menlo, monospace`; c.textBaseline = 'top'
    for (let x = 0; x < colonne; x++) {
      const v = 4 + caso(x) * 9, lung = 9 + caso(x + 0.3) * 20, giro = righe + lung + caso(x + 0.7) * 24
      const testa = Math.floor((t * v + caso(x + 0.1) * giro * 9) % giro)
      for (let k = 0; k < lung; k++) {
        const y = testa - k; if (y < 0 || y >= righe) continue
        const s = SEGNI[Math.floor(caso(x * 31 + y * 7 + Math.floor(t * (k ? 0.5 : 9) + caso(y + x))) * SEGNI.length)]
        c.fillStyle = k === 0 ? 'rgb(205 255 222 / .85)' : `rgb(40 215 110 / ${0.5 * (1 - k / lung) ** 1.4})`; c.fillText(s, x * p, y * p)
      }
    }
  }

  sala(c, w, h, t) {
    const oriz = h * 0.6
    const g = c.createLinearGradient(0, 0, 0, h); g.addColorStop(0, '#03080f'); g.addColorStop(0.58, '#0a2a40'); g.addColorStop(0.6, '#1b5b7c'); g.addColorStop(0.63, '#08202f'); g.addColorStop(1, '#030a10')
    c.fillStyle = g; c.fillRect(0, 0, w, h); c.lineWidth = 1
    for (let i = -24; i <= 24; i++) { c.strokeStyle = 'rgb(110 215 255 / .2)'; c.beginPath(); c.moveTo(w / 2 + i * w * 0.035, oriz); c.lineTo(w / 2 + i * w * 0.28, h); c.stroke() }
    for (let i = 0; i < 13; i++) { const z = (i + (t * 0.25) % 1) / 13, y = oriz + (h - oriz) * z ** 2.4; c.strokeStyle = `rgb(110 215 255 / ${0.05 + z * 0.3})`; c.beginPath(); c.moveTo(0, y); c.lineTo(w, y); c.stroke() }
    for (let i = 0; i < 11; i++) { // pannelli luminosi alle pareti
      const x = ((i + 0.5) / 11) * w, a = 0.08 + 0.07 * Math.sin(t * (0.4 + caso(i)) + i * 2)
      const l = c.createLinearGradient(0, h * 0.08, 0, oriz); l.addColorStop(0, 'rgb(120 220 255 / 0)'); l.addColorStop(1, `rgb(120 220 255 / ${a})`); c.fillStyle = l; c.fillRect(x - w * 0.028, h * 0.08, w * 0.056, oriz - h * 0.08)
    }
  }

  curve(c, w, h) { // una carta archeologica: isoipse di un terreno inventato
    c.fillStyle = '#f3ecdc'; c.fillRect(0, 0, w, h)
    const q = (x, y) => Math.sin(x * 2.1 + 1) * 1.2 + Math.cos(y * 2.7 - x) * 1.1 + Math.sin((x + y) * 3.3) * 0.45 + Math.cos(x * 5.1 - y * 2.2) * 0.22
    const p = 9, f = 3.2 / w, nx = Math.ceil(w / p), ny = Math.ceil(h / p), v = []
    for (let j = 0; j <= ny; j++) for (let i = 0; i <= nx; i++) v.push(q(i * p * f, j * p * f))
    for (let n = -16; n <= 16; n++) {
      const l = n * 0.18; c.strokeStyle = n % 5 ? 'rgb(150 98 52 / .24)' : 'rgb(150 98 52 / .5)'; c.lineWidth = n % 5 ? 1 : 1.6; c.beginPath()
      for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) {
        const a = v[j * (nx + 1) + i], b = v[j * (nx + 1) + i + 1], d = v[(j + 1) * (nx + 1) + i], e = v[(j + 1) * (nx + 1) + i + 1], t = []
        const taglia = (s, r, x0, y0, x1, y1) => { if (s < l !== r < l) { const k = (l - s) / (r - s); t.push([(i + x0 + (x1 - x0) * k) * p, (j + y0 + (y1 - y0) * k) * p]) } }
        taglia(a, b, 0, 0, 1, 0); taglia(b, e, 1, 0, 1, 1); taglia(d, e, 0, 1, 1, 1); taglia(a, d, 0, 0, 0, 1)
        for (let k = 0; k + 1 < t.length; k += 2) { c.moveTo(...t[k]); c.lineTo(...t[k + 1]) }
      }
      c.stroke()
    }
  }
}
