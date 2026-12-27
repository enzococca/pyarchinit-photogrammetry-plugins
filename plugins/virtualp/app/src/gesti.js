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
export const CHIUSE = ['pugno', 'pizzico'] // da webcam si confondono: valgono uguale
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

// Per indicare in basso la mano uscirebbe dalla webcam: il polso sparisce prima che il dito arrivi ai pulsanti.
// Perciò nella metà bassa il cursore corre più del dito. Se chi presenta è piccolo o nascosto (largo = 1) non deve
// combaciare con la mano vera, e basta la parte centrale dell'inquadratura per arrivare dappertutto.
export const CORRE = 1.45
export const allarga = (p, s, largo, basso = true) => {
  const y = basso && p.y > s.h / 2 ? s.h / 2 + (p.y - s.h / 2) * CORRE : p.y
  return { x: p.x + (s.w / 2 + (p.x - s.w / 2) * CORRE - p.x) * largo, y: y + (s.h / 2 + (p.y - s.h * 0.4) * CORRE - y) * largo }
}
// oltre il bordo il cursore resta sul bordo, a portata dei pulsanti
export const dentroSchermo = (p, s) => ({ x: Math.min(s.w - 4, Math.max(4, p.x)), y: Math.min(s.h * 0.985, Math.max(4, p.y)) })

// Il viso, soprattutto la barba, a volte viene preso per un pugno. Una mano nata sul viso non conta finché resta lì ferma come un pugno:
// appena si muove, si apre, indica o se ne allontana è una mano vera, e lo resta anche ferma a pugno davanti al viso.
// salto: la mano seguita è sparita e al suo posto ne è comparsa un'altra; è come se nascesse adesso.
export const riquadroViso = punti => {
  const xs = punti.map(p => p.x), ys = punti.map(p => p.y), x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys)
  return { x0: x0 - (x1 - x0) * 0.12, x1: x1 + (x1 - x0) * 0.12, y0: y0 - (y1 - y0) * 0.1, y1: y1 + (y1 - y0) * 0.35 } // sotto, anche barba e collo
}
export function finta(m, c, viso, tipo, ora, salto = false) { // m: la mano seguita; c: centro del palmo, come viso in frazioni del video
  const sopra = !!viso && c.x > viso.x0 && c.x < viso.x1 && c.y > viso.y0 && c.y < viso.y1
  if (!sopra) { m.apertaDa = m.nata = null; m.finta ??= false; m.viaDa ??= ora; if (ora - m.viaDa > 120) m.finta = false; return m.finta }
  m.viaDa = null
  const largo = viso.x1 - viso.x0, qui = { x: (c.x - viso.x0) / largo, y: (c.y - viso.y0) / largo, ora }, lontano = da => Math.hypot(qui.x - da.x, qui.y - da.y) // rispetto al viso: la barba si muove con la testa
  if (m.finta === undefined || (salto && !m.finta)) { m.finta = true; m.nata = qui; m.apertaDa = null }
  if (m.finta) {
    m.nata ??= qui
    if (tipo === 'pugno' || tipo === 'riposo' || tipo === 'pizzico') m.apertaDa = null; else m.apertaDa ??= ora
    if (lontano(m.nata) > 0.22 || (m.apertaDa !== null && ora - m.apertaDa > 250)) m.finta = false
  }
  return m.finta
}
// una mano appoggiata in basso o fuori di lato non sta indicando niente
export const fuoriPortata = (p, s) => p.y > s.h * 1.06 || p.x < -s.w * 0.08 || p.x > s.w * 1.08

// I gesti a due mani. mani: [{x, y (centro del palmo), px, py (punta), palmo, tipo}] in pixel.
//   zoom:    due mani chiuse, a pugno o in pizzico; allontanare ingrandisce, avvicinare rimpicciolisce
//   esplodi: due indici; allontanare smonta, avvicinare rimonta
// Quando le mani si toccano MediaPipe spesso ne perde una: il gesto resta in attesa e riprende.
export class DueMani {
  modo = null; #da = {}; #visto = 0

  aggiorna(mani, ora, { apertura, zoom }) {
    const due = mani.length >= 2, [a, b] = mani
    if (due) this.#visto = ora
    const perse = ora - this.#visto
    const tutte = (...tipi) => due && tipi.includes(a.tipo) && tipi.includes(b.tipo)
    const chiuse = tutte('pizzico', 'pugno'), larghe = due ? Math.max(40, Math.hypot(a.x - b.x, a.y - b.y)) : null, mezzo = due ? { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 } : null
    const punte = due ? Math.max(40, Math.hypot(a.px - b.px, a.py - b.py)) : null
    const dura = (nome, vero, ms) => { if (!vero) { delete this.#da[nome]; return false } return ora - (this.#da[nome] ??= ora) >= ms }

    if (this.modo === 'zoom') {
      if (perse > 500 || dura('via', due && !chiuse, 140)) { const v = this.storia.find(q => q.ora >= (this.ultimo ?? ora) - 150); return this.#fine(v ? { zoom: v.zoom } : {}) } // aprendo le mani si muovono: vale com'era un attimo prima
      if (!chiuse) return { modo: 'zoom' }
      // finché le mani sono quasi ferme non cambia niente; poi si parte da lì, senza scatti
      if (!this.mosse) { const v = Math.log(larghe / this.p0); if (Math.abs(v) < 0.06 && Math.hypot(mezzo.x - this.m0.x, mezzo.y - this.m0.y) < a.palmo * 0.2) return { modo: 'zoom' }; this.mosse = true; this.p0 *= Math.exp(limita(v, -0.06, 0.06)); this.m0 = mezzo }
      const dx = mezzo.x - this.m0.x, dy = mezzo.y - this.m0.y; this.m0 = mezzo
      const nuovo = limita((this.z0 * larghe) / this.p0, 0.4, 3); this.ultimo = ora; this.storia = [...this.storia.filter(q => ora - q.ora < 400), { ora, zoom: nuovo }]
      return { modo: 'zoom', zoom: nuovo, dx, dy }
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
    if (dura('zoom', chiuse && larghe > a.palmo * 0.6, due && (a.tipo === 'pizzico' || b.tipo === 'pizzico') ? 120 : 250)) { Object.assign(this, { modo: 'zoom', storia: [], ultimo: null, p0: larghe, m0: mezzo, z0: zoom, mosse: false }); this.#da = {}; return { modo: 'zoom', zoom } }
    if (dura('indici', tutte('indica'), 150)) {
      const scala = (a.palmo + b.palmo) / 2
      Object.assign(this, { modo: 'esplodi', scala, d0: punte / scala, a0: apertura, ap: apertura }); this.#da = {}
      return { modo: 'esplodi', apertura }
    }
    return { modo: null }
  }

  #fine(esito) { this.modo = null; this.#da = {}; return { modo: null, fine: true, ...esito } }
}

// La mano che torce su se stessa, come per avvitare. Conta quanto si vede del palmo: tutto (0), di taglio (90°), dorso (180°).
// Vale il verso del primo giro; tornando indietro per riprendere la corsa il modello resta fermo, così si può torcere quante volte si vuole.
// Destra e sinistra girano al contrario, come le mani vere. aggiorna() -> radianti di questo fotogramma, o null se non si sta torcendo.
const TORCE = 0.95, RITORNO = 0.25, PAUSA = 700
// quanto la mano è piegata verso la webcam o lontano: da piegata sembra più corta, e non deve parere un giro
const piegata = m => { const a = m.mondo?.[POLSO], b = m.mondo?.[9]; return a ? Math.atan2(b.z - a.z, Math.hypot(b.x - a.x, b.y - a.y)) : 0 }
export class Torsione {
  attiva = false; larga = 0.68; prima = null; #th = null; #da = null
  lascia() { this.attiva = false; this.#th = this.#da = this.prima = null }
  misura(m, l, asse, n) { // -> [angolo, verso della mano]
    const lato = (m.destra ?? 1) > 0 ? 1 : -1, c = (-lato * (n[0] * asse[1] - n[1] * asse[0]) * Math.cos(piegata(m))) / (l * l) // sullo schermo, che è a specchio
    this.larga = Math.min(1, Math.max(0.5, Math.abs(c), this.larga + (0.68 - this.larga) * 0.01)) // ogni mano ha la sua larghezza
    return [Math.acos(limita(c / this.larga, -1, 1)), lato]
  }
  aggiorna(m, ora) {
    const p = m.punti, asse = [p[9].x - p[POLSO].x, p[9].y - p[POLSO].y], n = [p[MIGNOLO_BASE].x - p[INDICE_BASE].x, p[MIGNOLO_BASE].y - p[INDICE_BASE].y], l = Math.hypot(...asse)
    if (!(l > 8)) return this.attiva ? 0 : null
    const [grezzo, lato] = this.misura(m, l, asse, n), th = this.#th = this.#th === null ? grezzo : this.#th + (grezzo - this.#th) * (1 - Math.exp(-(ora - this.t) / 35)); this.t = ora
    const qui = { th, x: m.x, y: m.y, t: ora }, riparti = () => { this.#da = qui; this.cima = qui; this.dir = 0 }
    if (!this.#da) { riparti(); return null }
    let corsa = 0
    if (!this.dir) { if (Math.abs(th - this.#da.th) > 0.12) { this.dir = Math.sign(th - this.#da.th); corsa = Math.abs(th - this.#da.th); this.cima = qui } }
    else if ((th - this.cima.th) * this.dir > 0) { corsa = (th - this.cima.th) * this.dir; this.cima = qui }
    else if ((this.cima.th - th) * this.dir > RITORNO) { this.#da = this.cima; this.dir *= -1; corsa = Math.abs(th - this.#da.th); this.cima = qui }
    if (this.attiva) {
      if (ora - this.cima.t > PAUSA) { this.attiva = false; this.prima = { th: this.inizio, verso: this.verso }; riparti(); return null }
      return this.dir === this.verso ? corsa * this.verso * lato : 0
    }
    if (ora - this.cima.t > 500) { riparti(); return null }
    // raddrizzare il polso dopo una pausa è il ritorno, non un giro al contrario: per quello bisogna andare oltre il punto di partenza
    const torna = this.prima && this.dir && this.dir !== this.prima.verso, ampia = torna ? (this.cima.th - this.prima.th) * this.dir : Math.abs(this.cima.th - this.#da.th), ferma = Math.hypot(this.cima.x - this.#da.x, this.cima.y - this.#da.y) < l // chi gesticola sposta anche la mano
    if (this.dir && ampia > (torna ? 0.6 : TORCE) && this.cima.t - this.#da.t < 1100 && ferma) { this.attiva = true; this.verso = this.dir; this.inizio = this.#da.th; this.prima = null; return ampia * this.verso * lato }
    return null
  }
}

// Il pugno chiuso nel vuoto tiene il modello, che lo segue finché la mano non si apre: torcendo o spostando di lato gira,
// piegando il polso o alzando e abbassando si inclina. Aprendo la mano resta dov'è, e si può riprendere da capo.
const giraAngolo = a => Math.atan2(Math.sin(a), Math.cos(a))
export class Tenuta {
  lascia() { this.p = null; this.storia = [] }
  constructor() { this.lascia() }
  // aprendosi la mano si muove: l'ultimo attimo non conta
  apre() { const t = this.p?.t, e = { giro: 0, piega: 0 }; for (const q of this.storia) if (t - q.t < 170) { e.giro -= q.giro; e.piega -= q.piega } this.lascia(); return e }
  aggiorna(m, ora) { // -> {giro, piega} in radianti di questo fotogramma
    const w = m.mondo, qui = { x: m.x, y: m.y, t: ora, torto: null, su: null }
    if (w) { // lo schermo è a specchio: verso la webcam vuol dire verso chi guarda
      if (Math.hypot(w[17].x - w[5].x, w[17].z - w[5].z) > 0.015) qui.torto = Math.atan2(w[17].z - w[5].z, w[5].x - w[17].x)
      qui.su = Math.atan2(w[0].z - w[9].z, Math.hypot(w[9].x - w[0].x, w[9].y - w[0].y))
    }
    const p = this.p
    if (!p || ora - p.t > 300) { this.p = { ...qui, giro: 0, piega: 0, dato: { giro: 0, piega: 0 }, mosso: false }; return { giro: 0, piega: 0 } }
    const passo = (a, b, max) => { const d = a === null || b === null ? 0 : giraAngolo(a - b); return Math.abs(d) > max ? 0 : d } // un salto è una lettura sbagliata
    p.giro += passo(qui.torto, p.torto, 0.7) * 1.5 + ((qui.x - p.x) / m.palmo) * 0.45
    p.piega += passo(qui.su, p.su, 0.5) * 1.3 + ((qui.y - p.y) / m.palmo) * 0.35
    if (!p.mosso) { // il tremolio non muove niente; poi si parte da lì, senza scatti
      if (Math.hypot(p.giro, p.piega) < 0.12) { Object.assign(p, qui); return { giro: 0, piega: 0 } }
      p.mosso = true; p.dato = { giro: p.giro, piega: p.piega }
    }
    const k = 1 - Math.exp(-(ora - p.t) / 70), esce = { giro: (p.giro - p.dato.giro) * k, piega: (p.piega - p.dato.piega) * k }
    p.dato.giro += esce.giro; p.dato.piega += esce.piega; Object.assign(p, qui); this.storia = [...this.storia.filter(q => ora - q.t < 300), { t: ora, ...esce }]
    return esce
  }
}

// Mano che si chiude = prende, che si apre = lascia. Pizzico e pugno per la webcam si somigliano troppo per voler dire due cose diverse:
// valgono uguale. Il pugno prende se la mano stava indicando; se arriva già chiuso deve fermarsi un attimo, e allora vale solo per i pezzi (soloPezzi), mai per i pulsanti.
const LASCIA = { indica: 110, info: 110, riposo: 160 }, APRE = 100 // ms: un fotogramma letto male non fa cadere il pezzo
export class Presa {
  tiene = false; soloPezzi = false; #mirava = -1e9; #da = null; #via = null; #fermo = null
  aggiorna(tipo, ora, { x = 0, y = 0, palmo = 100 } = {}) {
    if (this.tiene) {
      if (tipo === 'pizzico' || tipo === 'pugno') this.#via = null
      else if (ora - (this.#via ??= ora) >= (LASCIA[tipo] ?? APRE)) { this.tiene = false; this.#via = this.#da = null }
      return this.tiene
    }
    if (tipo === 'indica' || tipo === 'info') this.#mirava = ora
    if (tipo === 'pugno' && ora - this.#mirava < 600) this.#da ??= ora; else if (tipo !== 'pugno') this.#da = null
    if (tipo !== 'pugno') this.#fermo = null; else if (!this.#fermo || Math.hypot(x - this.#fermo.x, y - this.#fermo.y) > palmo * 0.35) this.#fermo = { x, y, ora }
    const mirata = tipo === 'pizzico' || (this.#da !== null && ora - this.#da >= 80)
    if (mirata || (this.#fermo && ora - this.#fermo.ora >= 300)) { this.tiene = true; this.soloPezzi = !mirata; this.#via = this.#fermo = null }
    return this.tiene
  }
}

const FERMA = 220 // px/s: sotto, la mano è considerata ferma

// I gesti a una mano. mani: [{id, x, y, tipo, punti}] in pixel. Restituisce {modo, dx, dy, azione, attesa, id}:
//   mano aperta che torce -> modo 'torci', con angolo in radianti; pugno che tiene il modello -> modo 'tieni', con giro e piega
//   solo dentro il modello: palmo -> modo 'sposta', con dx/dy in pixel; dorso -> azione 'basso'; piatta -> azione 'alto'
export class UnaMano {
  #zero() { Object.assign(this, { id: null, tipo: null, modo: null, da: 0, fatto: false, p: null }) }
  muta = 0
  constructor() { this.torsione = new Torsione(); this.tenuta = new Tenuta(); this.#zero(); this.zitta = 0 }
  lascia() { this.#zero(); this.torsione.lascia(); this.tenuta.lascia() }

  // dentro: solo nel modello la mano aperta cammina e cambia piano. Fuori, a parte torcere, una mano aperta è a riposo
  // vuoto: la mano chiusa che non ha preso nessun pezzo, e quindi tiene il modello
  aggiorna(mani, ora, dentro = false, vuoto = null) {
    const pugno = vuoto && mani.find(q => q.id === vuoto)
    if (vuoto) {
      this.torsione.lascia(); this.#zero(); this.zitta = ora + 900; this.muta = ora + 900 // riaprendola il polso torna dritto: non è un altro giro
      if (!pugno || pugno.usata || !CHIUSE.includes(pugno.tipo) || mani.some(q => q !== pugno && CHIUSE.includes(q.tipo))) return { modo: 'tieni', ...this.tenuta.apre(), id: vuoto } // l'altra mano si è chiusa: sta per ingrandire
      return { modo: 'tieni', ...this.tenuta.aggiorna(pugno, ora), id: vuoto }
    }
    if (this.tenuta.p) return { modo: 'tieni', ...this.tenuta.apre(), id: null }
    const m = mani.find(q => q.id === this.id) ?? mani.find(q => APERTE.includes(q.tipo))
    if (!m) {
      // la mano che esce di scena trascinerebbe tutto con sé: si torna all'ultimo punto in cui era ferma
      const { modo, resto } = this, via = modo && this.veloce; this.lascia()
      return via ? { modo: null, era: modo, dx: -resto.x, dy: -resto.y } : { modo: null }
    }
    if (m.id !== this.id) { this.lascia(); this.id = m.id }
    if (m.tipo !== this.tipo) { this.tipo = m.tipo; this.da = ora; this.fatto = false; this.modo = null; this.p = null }

    // di taglio la posa si legge male per un attimo: si smette solo se la mano ha davvero cambiato gesto
    if (ora < this.muta) this.torsione.lascia()
    else if (APERTE.includes(m.tipo) || m.tipo === 'riposo' || (this.torsione.attiva && ora - this.da < 220)) {
      const era = this.torsione.attiva, angolo = this.torsione.aggiorna(m, ora)
      if (angolo !== null) { this.modo = 'torci'; this.veloce = false; return { modo: 'torci', angolo, id: m.id } }
      if (era) { this.modo = null; this.p = null; this.fatto = true; this.zitta = ora + 500 } // finito di torcere, la posa in cui resta la mano non è un comando
    } else this.torsione.lascia()
    if (!dentro) return { modo: null, id: m.id }

    const ms = ora - Math.max(this.da, this.zitta)
    if ((m.tipo === 'dorso' || m.tipo === 'piatta') && ms > 450 && !this.fatto) { this.fatto = true; return { modo: null, azione: m.tipo === 'dorso' ? 'basso' : 'alto', id: m.id } }
    if (m.tipo === 'palmo' && ms > 300) return this.#muove(m, ora)
    return { modo: null, id: m.id }
  }

  #muove(m, ora) {
    const guida = m, modo = 'sposta'
    if (this.modo !== modo) { this.modo = modo; this.fx = new Filtro(); this.fy = new Filtro(); this.resto = { x: 0, y: 0 }; this.v = 0; this.veloce = false; this.p = { x: this.fx.next(guida.x, ora), y: this.fy.next(guida.y, ora), t: ora } }
    const x = this.fx.next(guida.x, ora), y = this.fy.next(guida.y, ora), dx = x - this.p.x, dy = y - this.p.y
    const dt = Math.max(1, ora - this.p.t) / 1000
    this.v += (Math.hypot(dx, dy) / dt - this.v) * 0.4; this.p = { x, y, t: ora }
    this.veloce = this.v > FERMA; this.resto = this.veloce ? { x: this.resto.x + dx, y: this.resto.y + dy } : { x: 0, y: 0 }
    return { modo, dx, dy, id: m.id }
  }
}
