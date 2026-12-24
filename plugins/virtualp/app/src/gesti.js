// Dai 21 punti della mano ai gesti. Funzioni pure, senza browser: provate in test/gesti.test.js

export class Filtro { // One Euro: fermo quando la mano è ferma, pronto quando si muove
  constructor(minCutoff = 1.0, beta = 0.014) { this.min = minCutoff; this.beta = beta; this.v = null; this.dv = 0; this.t = 0 }
  next(v, t) {
    if (this.v === null) { this.v = v; this.t = t; return v }
    const dt = Math.max(1e-3, (t - this.t) / 1000); this.t = t
    const alpha = c => 1 / (1 + 1 / (2 * Math.PI * c * dt))
    this.dv += alpha(1) * ((v - this.v) / dt - this.dv)
    this.v += alpha(this.min + this.beta * Math.abs(this.dv)) * (v - this.v)
    return this.v
  }
}

const POLSO = 0, POLLICE = 4, INDICE_BASE = 5, INDICE = 8, MIGNOLO_BASE = 17
export const PIZZICO_ON = 0.28, PIZZICO_OFF = 0.22, RILASCIO = 0.12
const POLLICE_CHIUSO = 0.55 // sulle foto: 0.30-0.51 accostato, 0.60-0.94 aperto
export const APERTE = ['palmo', 'dorso', 'piatta', 'quattro', 'aperta']

// p: i punti in metri (worldLandmarks). In 3D un dito puntato verso la webcam resta un dito teso.
// img: gli stessi punti nell'immagine, in proporzione. L'orientamento si legge qui: in 3D il dorso a volte passa per palmo.
// prima: {tipo, min} del fotogramma precedente. Restituisce {tipo, min}:
//   pizzico | indica (indice) | info (indice e medio) | pugno | riposo
//   palmo | dorso (mano aperta di fronte) | piatta (mano orizzontale) | quattro (orizzontale, pollice chiuso) | aperta (di taglio)
export function posa(p, prima = {}, { img = p, destra = true } = {}) {
  const d = (a, b) => Math.hypot(p[a].x - p[b].x, p[a].y - p[b].y, (p[a].z ?? 0) - (p[b].z ?? 0))
  const palmo = Math.max(d(POLSO, INDICE_BASE), d(INDICE_BASE, MIGNOLO_BASE)) || 1e-6
  const aperto = d(INDICE, POLLICE) / palmo
  const steso = (punta, soglia = 1.08) => d(punta, POLSO) > d(punta - 2, POLSO) * soglia
  const chiuso = punta => d(punta, POLSO) < d(punta - 2, POLSO)
  const nelPalmo = d(INDICE, POLSO) < d(INDICE_BASE, POLSO) * 1.02
  const larga = prima.tipo === 'quattro' ? 0.98 : 1.08 // girando, le dita si piegano un poco
  const tutte = [8, 12, 16, 20].every(f => steso(f, larga))

  if (!nelPalmo) {
    if (prima.tipo === 'pizzico') { // si lascia appena le dita si staccano
      const min = Math.min(prima.min ?? aperto, aperto)
      if (aperto < Math.max(PIZZICO_OFF, min + RILASCIO)) return { tipo: 'pizzico', min }
    } else if (aperto < (tutte ? 0.18 : PIZZICO_ON)) return { tipo: 'pizzico', min: aperto } // col pollice accostato alle dita tese non si afferra
  }
  if ([8, 12, 16].every(chiuso)) return { tipo: 'pugno' }
  if (tutte) return { tipo: orientamento(p, img, destra, d, palmo, prima.tipo) }
  const altre = [12, 16, 20].filter(f => steso(f)).length
  if (steso(INDICE, prima.tipo === 'indica' || prima.tipo === 'info' ? 1.0 : 1.06)) {
    if (steso(12) && !steso(16) && !steso(20)) return { tipo: 'info' }
    if (altre < 2) return { tipo: 'indica' }
    return { tipo: 'aperta' } // si sta solo gesticolando
  }
  return { tipo: 'riposo' }
}

function orientamento(p, img, destra, d, palmo, prima) {
  const v = (a, b) => [img[b].x - img[a].x, img[b].y - img[a].y]
  const dir = v(POLSO, 9), lungo = Math.hypot(...dir) || 1e-6, [fx, fy] = dir.map(c => c / lungo)
  const nocche = v(INDICE_BASE, MIGNOLO_BASE), traverso = Math.abs(nocche[0] * fy - nocche[1] * fx) / lungo
  // orizzontale come un piano: punta verso la webcam (accorciata) oppure di lato, vista di taglio
  const piu = prima === 'piatta' ? 0.85 : 1
  const verso = Math.hypot(...nocche) / lungo > 1.05 * piu && Math.abs(nocche[0]) > Math.abs(nocche[1]) * 1.5
  const diLato = Math.abs(fx) > 0.75 * (prima === 'quattro' ? 0.85 : 1), piatta = verso || (diLato && traverso < 0.28 / piu)
  const pollice = Math.min(...[5, 9, 13, 17].map(k => d(POLLICE, k))) / palmo
  if ((piatta || diLato) && pollice < POLLICE_CHIUSO + (prima === 'quattro' ? 0.08 : 0)) return 'quattro'
  if (piatta) return 'piatta'
  if (traverso < 0.28) return 'aperta'
  const a = v(POLSO, INDICE_BASE), b = v(POLSO, MIGNOLO_BASE), giro = a[0] * b[1] - a[1] * b[0]
  return (destra ? giro < 0 : giro > 0) ? 'palmo' : 'dorso'
}

// Il punto che guida il cursore: la punta dell'indice, o il mezzo fra indice e pollice nel pizzico
export function punta(p, tipo) {
  return tipo === 'pizzico' ? { x: (p[INDICE].x + p[POLLICE].x) / 2, y: (p[INDICE].y + p[POLLICE].y) / 2 } : p[INDICE]
}

// Coordinate del video -> schermo, con video a specchio e "object-fit: cover"
export function suSchermo({ x, y }, video, schermo) {
  const s = Math.max(schermo.w / video.w, schermo.h / video.h)
  return { x: schermo.w / 2 + (0.5 - x) * video.w * s, y: schermo.h / 2 + (y - 0.5) * video.h * s }
}

// MediaPipe a volte vede due volte la stessa mano: la seconda copia si scarta
export function doppia(mani, i, aspect) {
  const p = mani[i], palmo = Math.hypot((p[POLSO].x - p[INDICE_BASE].x) * aspect, p[POLSO].y - p[INDICE_BASE].y)
  return mani.slice(0, i).some(q => [POLSO, INDICE_BASE, MIGNOLO_BASE].every(k => Math.hypot((p[k].x - q[k].x) * aspect, p[k].y - q[k].y) < palmo * 0.5))
}

const CORSA = 3.5 // quanto allontanare gli indici per smontare tutto, in palmi
const limita = (v, a, b) => Math.min(b, Math.max(a, v))

// I gesti a due mani. mani: [{x, y (centro del palmo), px, py (punta), palmo, tipo}] in pixel.
//   zoom:    due pizzichi; allontanare ingrandisce, avvicinare rimpicciolisce
//   esplodi: due indici; allontanare smonta, avvicinare rimonta
// Quando le mani si toccano MediaPipe spesso ne perde una: il gesto resta in attesa e riprende.
export class DueMani {
  modo = null; #da = {}; #visto = 0

  aggiorna(mani, ora, { apertura, zoom }) {
    const due = mani.length >= 2, [a, b] = mani
    if (due) this.#visto = ora
    const perse = ora - this.#visto
    const tutte = (...tipi) => due && tipi.includes(a.tipo) && tipi.includes(b.tipo)
    const punte = due ? Math.max(40, Math.hypot(a.px - b.px, a.py - b.py)) : null
    const dura = (nome, vero, ms) => { if (!vero) { delete this.#da[nome]; return false } return ora - (this.#da[nome] ??= ora) >= ms }

    if (this.modo === 'zoom') {
      if (perse > 500 || dura('via', due && !tutte('pizzico'), 100)) return this.#fine({})
      return { modo: 'zoom', ...(tutte('pizzico') && { zoom: limita((this.z0 * punte) / this.p0, 0.4, 3) }) }
    }
    if (this.modo === 'esplodi') {
      if (tutte('indica', 'info')) {
        const grezza = this.a0 + (punte / this.scala - this.d0) / CORSA
        this.ap = limita(grezza, 0, 1)
        if (grezza !== this.ap) this.d0 = punte / this.scala - (this.ap - this.a0) * CORSA // oltre il limite si riparte da qui
      }
      // abbassando le mani il movimento iniziato si completa da solo
      if (perse > 400 || dura('via', due && !tutte('indica', 'info'), 120)) {
        const fatta = this.ap - this.a0
        return this.#fine(fatta ? { apertura: Math.abs(fatta) < 0.12 ? Math.round(this.a0) : +(fatta > 0) } : {})
      }
      return { modo: 'esplodi', apertura: this.ap }
    }
    if (dura('zoom', tutte('pizzico'), 100)) { Object.assign(this, { modo: 'zoom', p0: punte, z0: zoom }); this.#da = {}; return { modo: 'zoom', zoom } }
    if (dura('indici', tutte('indica'), 150)) {
      const scala = (a.palmo + b.palmo) / 2
      Object.assign(this, { modo: 'esplodi', scala, d0: punte / scala, a0: apertura, ap: apertura }); this.#da = {}
      return { modo: 'esplodi', apertura }
    }
    return { modo: null }
  }

  #fine(esito) { this.modo = null; this.#da = {}; return { modo: null, fine: true, ...esito } }
}

export const TIENI = 900 // ms di pugno chiuso per ricostruire
const FERMA = 220 // px/s: sotto, la mano è considerata ferma

// I gesti a una mano. mani: [{id, x, y, tipo, punti}] in pixel. Restituisce {modo, dx, dy, azione, attesa, id}:
//   palmo -> modo 'sposta', quattro -> modo 'gira', con dx/dy in pixel
//   pugno tenuto -> azione 'costruisci'; pugno che si apre prima -> azione 'esplodi'
//   dorso -> azione 'basso'; piatta -> azione 'alto'
export class UnaMano {
  #zero() { Object.assign(this, { id: null, tipo: null, modo: null, pugno: null, da: 0, fatto: false, p: null }) }
  constructor() { this.#zero(); this.zitta = 0 }
  lascia() { this.#zero() }

  aggiorna(mani, ora) {
    const m = mani.find(q => q.id === this.id) ?? mani.find(q => q.tipo === 'pugno' || APERTE.includes(q.tipo))
    if (!m) {
      // la mano che esce di scena trascinerebbe tutto con sé: si torna all'ultimo punto in cui era ferma
      const { modo, resto } = this, via = modo && this.veloce; this.#zero()
      return via ? { modo: null, era: modo, dx: -resto.x, dy: -resto.y } : { modo: null }
    }
    if (m.id !== this.id) { this.#zero(); this.id = m.id }
    if (m.tipo !== this.tipo) { this.tipo = m.tipo; this.da = ora; this.fatto = false; this.modo = null; this.p = null }

    if (m.tipo === 'pugno') {
      this.pugno ??= { da: ora, fatto: false }; this.pugno.ultimo = ora
      const ms = ora - this.pugno.da
      if (this.pugno.fatto || ms < 150) return { modo: null, id: m.id }
      if (ms >= TIENI) { this.pugno.fatto = true; return { modo: null, azione: 'costruisci', id: m.id } }
      return { modo: 'pugno', attesa: ms / TIENI, id: m.id }
    }
    if (this.pugno) {
      const { da, ultimo, fatto } = this.pugno
      if (APERTE.includes(m.tipo)) { // la mano appena aperta non deve anche spostare il modello
        this.pugno = null; this.zitta = ora + 900
        if (!fatto && ultimo - da >= 120 && ora - ultimo < 500) return { modo: null, azione: 'esplodi', id: m.id }
      } else if (ora - ultimo >= 500) this.pugno = null
    }
    const ms = ora - Math.max(this.da, this.zitta)
    if ((m.tipo === 'dorso' || m.tipo === 'piatta') && ms > 450 && !this.fatto) { this.fatto = true; return { modo: null, azione: m.tipo === 'dorso' ? 'basso' : 'alto', id: m.id } }
    if ((m.tipo === 'palmo' && ms > 300) || (m.tipo === 'quattro' && ms > 150)) return this.#muove(m, ora)
    return { modo: null, id: m.id }
  }

  #muove(m, ora) {
    // le quattro dita girano anche a polso fermo: contano le punte
    const guida = m.tipo === 'palmo' ? m : [8, 12, 16, 20].reduce((s, k) => ({ x: s.x + m.punti[k].x / 4, y: s.y + m.punti[k].y / 4 }), { x: 0, y: 0 })
    const modo = m.tipo === 'palmo' ? 'sposta' : 'gira'
    if (this.modo !== modo) { this.modo = modo; this.fx = new Filtro(); this.fy = new Filtro(); this.resto = { x: 0, y: 0 }; this.v = 0; this.veloce = false; this.p = { x: this.fx.next(guida.x, ora), y: this.fy.next(guida.y, ora), t: ora } }
    const x = this.fx.next(guida.x, ora), y = this.fy.next(guida.y, ora), dx = x - this.p.x, dy = y - this.p.y
    const dt = Math.max(1, ora - this.p.t) / 1000
    this.v += (Math.hypot(dx, dy) / dt - this.v) * 0.4; this.p = { x, y, t: ora }
    this.veloce = this.v > FERMA; this.resto = this.veloce ? { x: this.resto.x + dx, y: this.resto.y + dy } : { x: 0, y: 0 }
    return { modo, dx, dy, id: m.id }
  }
}
