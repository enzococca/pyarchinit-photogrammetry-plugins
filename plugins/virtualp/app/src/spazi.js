// Dove si può stare in piedi dentro un modello. Senza browser: provato in test/spazi.test.js
// Le superfici diventano una griglia di cubetti; un pavimento è una faccia rivolta in su con spazio libero sopra.
// Dentro un blocco pieno non c'è pavimento: la sua base guarda in giù. Così un proxy chiuso non passa per una stanza.
const SUP = 1, SU = 2, LIBERO = 4
const LATI = [[1, 0], [-1, 0], [0, 1], [0, -1]]

export class Spazi {
  // min, max: ingombro del modello [x, y, z]; statura nella stessa unità
  constructor(min, max, statura) {
    this.statura = statura
    const lati = max.map((v, i) => v - min[i])
    this.c = Math.max(statura / 12, Math.max(...lati) / 150)
    this.min = min.map(v => v - this.c * 1.5)
    this.n = lati.map(v => Math.ceil(v / this.c) + 3)
    const tot = this.n[0] * this.n[1] * this.n[2]
    this.bit = new Uint8Array(tot); this.quota = new Float32Array(tot); this.chi = new Uint16Array(tot)
    this.altezza = Math.ceil((statura * 1.02) / this.c); this.gradino = Math.max(1, Math.round((statura * 0.27) / this.c))
  }

  #i(x, y, z) { return x + this.n[0] * (y + this.n[1] * z) }
  #cella(v, a) { return Math.min(this.n[a] - 1, Math.max(0, Math.floor((v - this.min[a]) / this.c))) }

  // a, b, c: vertici di un triangolo; chi: indice della parte a cui appartiene
  triangolo(a, b, c, chi) {
    const u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], v = [c[0] - a[0], c[1] - a[1], c[2] - a[2]]
    const nx = u[1] * v[2] - u[2] * v[1], ny = u[2] * v[0] - u[0] * v[2], nz = u[0] * v[1] - u[1] * v[0], l = Math.hypot(nx, ny, nz)
    if (!l) return
    const su = ny / l > 0.6, n = Math.max(1, Math.ceil(Math.max(Math.hypot(...u), Math.hypot(...v), Math.hypot(c[0] - b[0], c[1] - b[1], c[2] - b[2])) / (this.c * 0.6)))
    for (let i = 0; i <= n; i++) for (let j = 0; j <= n - i; j++) {
      const s = i / n, t = j / n, y = a[1] + u[1] * s + v[1] * t
      const k = this.#i(this.#cella(a[0] + u[0] * s + v[0] * t, 0), this.#cella(y, 1), this.#cella(a[2] + u[2] * s + v[2] * t, 2))
      if (su && (!(this.bit[k] & SU) || y > this.quota[k])) { this.quota[k] = y; this.chi[k] = chi; this.bit[k] |= SU }
      this.bit[k] |= SUP
    }
  }

  // Trova i piani. tipo: 'interno' (stanze), 'aperto' (si cammina sul terreno), 'sezione' (blocco pieno: si sta davanti al taglio)
  calcola() {
    const { n, bit, altezza } = this, [X, Y, Z] = n, vuoto = (x, z, y0, y1) => { for (let y = y0; y <= y1 && y < Y; y++) if (bit[this.#i(x, y, z)] & SUP) return false; return true }
    for (let z = 1; z < Z - 1; z++) for (let y = 0; y < Y; y++) for (let x = 1; x < X - 1; x++) {
      const k = this.#i(x, y, z)
      if (bit[k] & SU && vuoto(x, z, y + 1, y + altezza) && LATI.every(([a, b]) => vuoto(x + a, z + b, y + Math.ceil(altezza * 0.4), y + altezza))) bit[k] |= LIBERO
    }
    const visto = new Uint8Array(bit.length), regioni = []
    for (let k0 = 0; k0 < bit.length; k0++) {
      if (!(bit[k0] & LIBERO) || visto[k0]) continue
      const nodi = [k0]; visto[k0] = 1
      for (let q = 0; q < nodi.length; q++) {
        const [x, y, z] = this.#xyz(nodi[q])
        for (const [a, b] of LATI) { const k = this.#vicino(x + a, y, z + b); if (k >= 0 && !visto[k]) { visto[k] = 1; nodi.push(k) } }
      }
      const area = nodi.length * this.c ** 2
      if (area < 0.55 * this.statura ** 2) continue
      regioni.push({ nodi, area, y: nodi.reduce((s, k) => s + this.quota[k], 0) / nodi.length, interna: this.#interna(nodi) })
    }
    const interne = regioni.filter(r => r.interna), alto = (Y - 3) * this.c
    this.tipo = interne.length ? 'interno' : regioni.length && alto < this.statura * 2.2 ? 'aperto' : 'sezione'
    this.piani = []
    if (this.tipo === 'sezione') {
      const x = this.min[0] + (X * this.c) / 2, z = this.min[2] + (Z * this.c) / 2, base = this.min[1] + this.c * 1.5
      for (let y = base; !this.piani.length || y < base + alto - this.statura * 0.8; y += this.statura * 1.5) this.piani.push({ y, centro: { x, y, z, chi: -1 } })
      return this
    }
    for (const r of (interne.length ? interne : regioni).sort((a, b) => a.y - b.y)) { // stanze alla stessa quota = stesso piano
      const p = this.piani.at(-1)
      if (p && r.y - p.y < this.statura * 0.6) { p.nodi.push(...r.nodi); if (r.area > p.area) Object.assign(p, { area: r.area, y: r.y }) } else this.piani.push({ y: r.y, area: r.area, nodi: [...r.nodi] })
    }
    return this
  }

  #xyz(k) { const [X, Y] = this.n; return [k % X, Math.floor(k / X) % Y, Math.floor(k / (X * Y))] }
  #vicino(x, y, z) { // il pavimento raggiungibile in quella colonna, con un gradino al massimo
    if (x < 0 || z < 0 || x >= this.n[0] || z >= this.n[2]) return -1
    for (let d = 0; d <= this.gradino; d++) for (const s of d ? [d, -d] : [0]) { const v = y + s; if (v >= 0 && v < this.n[1] && this.bit[this.#i(x, v, z)] & LIBERO) return this.#i(x, v, z) }
    return -1
  }

  #interna(nodi) { // ha muri quasi tutto intorno, oppure un soffitto e qualche muro
    const passo = Math.max(1, Math.floor(nodi.length / 150)); let coperti = 0, muri = 0, tot = 0
    for (let q = 0; q < nodi.length; q += passo) {
      const [x, y, z] = this.#xyz(nodi[q]); tot++
      for (let v = y + 2; v < this.n[1]; v++) if (this.bit[this.#i(x, v, z)] & SUP) { coperti++; break }
      const petto = Math.min(this.n[1] - 1, y + Math.round(this.altezza * 0.6))
      for (const [a, b] of [...LATI, [1, 1], [1, -1], [-1, 1], [-1, -1]]) for (let i = x + a, j = z + b; i >= 0 && j >= 0 && i < this.n[0] && j < this.n[2]; i += a, j += b) if (this.bit[this.#i(i, petto, j)] & SUP) { muri++; break }
    }
    return muri / tot / 8 > 0.8 || (coperti / tot > 0.5 && muri / tot / 8 >= 0.5)
  }

  #posto(k) { const [x, , z] = this.#xyz(k); return { x: this.min[0] + (x + 0.5) * this.c, y: this.quota[k], z: this.min[2] + (z + 0.5) * this.c, chi: this.chi[k] } }

  // il punto libero di quel piano più vicino a (x, z); senza coordinate, il più centrale
  entra(i, dove) {
    const p = this.piani[i]
    if (!p.nodi) return dove ? { ...p.centro, x: dove.x, z: dove.z } : { ...p.centro }
    const solidi = p.nodi.filter(k => { const [x, y, z] = this.#xyz(k); return LATI.every(([a, b]) => { const v = this.#vicino(x + a * 2, y, z + b * 2); return v >= 0 && Math.abs(this.quota[v] - this.quota[k]) < this.statura * 0.03 }) }) // non sull'orlo di una botola
    const posti = (solidi.length > p.nodi.length * 0.1 ? solidi : p.nodi).map(k => this.#posto(k))
    const c = dove ?? { x: posti.reduce((s, q) => s + q.x, 0) / posti.length, z: posti.reduce((s, q) => s + q.z, 0) / posti.length }
    let meglio = null, min = Infinity
    for (const q of posti) { const d = Math.hypot(q.x - c.x, q.z - c.z); if (d < min) { min = d; meglio = q } }
    return meglio
  }

  // un passo da p: contro un muro si scivola lungo il muro
  cammina(p, dx, dz) {
    if (this.tipo === 'sezione') {
      const lim = (v, a) => Math.min(this.min[a] + this.n[a] * this.c, Math.max(this.min[a], v))
      return { ...p, x: lim(p.x + dx, 0), z: lim(p.z + dz, 2) }
    }
    const n = Math.max(1, Math.ceil(Math.hypot(dx, dz) / (this.c * 0.8))); let q = p
    for (let i = 0; i < n; i++) {
      let fatto = false
      for (const [a, b] of [[dx, dz], [dx, 0], [0, dz]]) {
        if (!a && !b) continue
        const x = q.x + a / n, z = q.z + b / n, k = this.#vicino(this.#cella(x, 0), this.#cella(q.y, 1), this.#cella(z, 2))
        if (k >= 0) { q = { x, z, y: this.quota[k], chi: this.chi[k] }; fatto = true; break }
      }
      if (!fatto) break
    }
    return q
  }
}

const NOMI = ['Piano terra', 'Primo piano', 'Secondo piano', 'Terzo piano', 'Quarto piano', 'Quinto piano', 'Sesto piano', 'Settimo piano', 'Ottavo piano', 'Nono piano']
export const nomePiano = i => NOMI[i] ?? `Piano ${i}`
