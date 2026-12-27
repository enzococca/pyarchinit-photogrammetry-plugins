// Il metro: prende le misure sul modello e le disegna sopra la scena.
// I punti si ricordano nel pezzo a cui appartengono: se il modello si smonta il disegno li segue, ma il numero resta quello del modello montato.
import * as THREE from 'three'
import { contorno, cubi, impronta, improntaPianta, metri, quadri, rettangolo, tondo, tratto, volume } from './misure.js'

const FERMO = 1100, TREMA = 20, LONTANO = 55 // ms di dito fermo per segnare un punto, e quanto deve spostarsi prima del successivo
const v3 = (a = [0, 0, 0]) => new THREE.Vector3().fromArray(a), svg = n => document.createElementNS('http://www.w3.org/2000/svg', n)

export class Metro {
  modo = null; punti = []; chiuso = false; pezzo = null; qui = null; attesa = null; versione = 0
  constructor(scena, dove) {
    Object.assign(this, { s: scena, dove, k: +scena.dati.metri || 1 }); this.tela = svg('svg'); dove.replaceChildren(this.tela); this.scritte = []; this.linee = []
  }
  get perche() { // vuoto se si può misurare
    const p = this.s.parti
    if (this.s.codice) return 'Qui le dimensioni sono simboliche: non ci sono misure vere da prendere'
    return p.length && p.every(q => q.unita.immagine) ? 'Questa pianta è un\'immagine senza scala: non si può misurare' : ''
  }
  get attivo() { return !!(this.modo || this.pezzo) }
  via() { Object.assign(this, { modo: null, punti: [], chiuso: false, pezzo: null, qui: null, attesa: null }); this.versione++ }
  chiudi() { this.via(); this.dove.replaceChildren() }

  // --- pezzi interi
  #calcola(parti) {
    const k = this.k, t = parti.flatMap(p => (p.unita.poligoni ? [] : [this.s.triangoli(p)])), pianta = this.s.pianta
    let uno = t[0] ?? new Float64Array(); if (t.length > 1) { uno = new Float64Array(t.reduce((s, a) => s + a.length, 0)); let n = 0; for (const a of t) { uno.set(a, n); n += a.length } }
    const i = pianta ? improntaPianta(parti.flatMap(p => p.unita.poligoni ?? [])) : impronta(uno), r = rettangolo(i.contorni), b = parti.reduce((b, p) => b.union(p.scatola), new THREE.Box3())
    const dichiarato = parti.length === 1 ? parti[0].unita.volume : null, v = pianta ? null : dichiarato ?? (t.length === 1 ? volume(uno) : null)
    return { contorni: i.contorni, rett: r, basso: b.min.y, alto: b.max.y, area: i.area * k * k, conInterno: i.contorni.some(c => !c.fuori) ? i.conInterno * k * k : null, perimetro: i.perimetro * k, lati: r?.lati.map(x => x * k) ?? [0, 0], altezza: pianta ? null : (b.max.y - b.min.y) * k, volume: v === null || v === undefined ? null : dichiarato != null ? +v : v * k ** 3 }
  }
  misura(parte, cosa = 'tutto') { // parte null: tutto ciò che si vede
    const no = this.perche; if (no) return no
    const parti = parte ? [parte] : this.s.parti.filter(p => p.presenzaA > 0.5); if (!parti.length) return 'Non c\'è niente da misurare'
    if (parte?.unita.immagine) return 'Questa è un\'immagine senza scala'
    const d = parte ? (parte.misure ??= this.#calcola(parti)) : this.#calcola(parti)
    if (cosa === 'altezza' && d.altezza === null) return 'Una pianta non ha altezza'
    if (cosa === 'volume' && d.volume === null) return parte ? 'Il volume non si può calcolare: la superficie di questo pezzo non è chiusa' : 'Il volume si misura su un pezzo alla volta'
    this.via(); this.pezzo = { parte, cosa, d }
  }
  // --- punti segnati col dito
  comincia(modo) { const no = this.perche; if (no) return no; this.via(); this.modo = modo }
  get finito() { return this.modo === 'distanza' ? this.punti.length === 2 : this.chiuso }
  segna(t = this.qui) {
    if (!this.modo) return 'Prima di\' "misura la distanza" oppure "traccia un\'area"'
    if (!t) return 'Indica il punto sul modello'
    if (this.finito) { this.punti = []; this.chiuso = false }
    if (this.modo === 'traccia' && this.punti.length > 2 && t.sulPrimo) return this.chiudiArea()
    this.punti.push({ parte: t.parte, locale: t.locale }); this.versione++
  }
  chiudiArea() { if (this.modo !== 'traccia') return 'Non stai tracciando un\'area'; if (this.punti.length < 3) return 'Servono almeno tre punti'; this.chiuso = true; this.versione++ }
  annulla() { if (!this.punti.length) return 'Non ci sono punti da togliere'; if (this.chiuso) this.chiuso = false; else this.punti.pop(); this.versione++ }

  // t: {parte, punto (mondo), faccia} sotto il puntatore, oppure null. Vicino a uno spigolo ci si aggancia.
  passa(p, t, ora) {
    if (!t) { this.qui = null; this.attesa = null; return }
    const g = t.parte.gruppo; let locale = g.worldToLocal(t.punto.clone()), min = p.mano ? 20 : 11, preso = false
    for (const v of t.faccia ?? []) { const q = this.#schermo(t.parte, v), d = q && Math.hypot(q[0] - p.x, q[1] - p.y); if (q && d < min) { min = d; locale = v.clone(); preso = true } }
    const primo = this.modo === 'traccia' && !this.chiuso && this.punti.length > 2 && this.#schermo(this.punti[0].parte, this.punti[0].locale), sulPrimo = !!primo && Math.hypot(primo[0] - p.x, primo[1] - p.y) < (p.mano ? 30 : 14)
    this.qui = { parte: t.parte, locale, preso, sulPrimo }
    if (!p.mano) { this.attesa = null; return }
    const a = this.attesa
    if (!a || Math.hypot(p.x - a.x, p.y - a.y) > (a.fatto ? LONTANO : TREMA)) this.attesa = { x: p.x, y: p.y, da: ora, fatto: false }
    else if (!a.fatto && ora - a.da > FERMO) { a.fatto = true; this.segna() }
  }

  // --- numeri
  #metri(p) { return p.locale.toArray().map(x => x * this.k) }
  get dati() { // ciò che si legge sullo schermo, per Jarvis
    if (this.pezzo) {
      const { parte, d } = this.pezzo
      return { di: parte ? `${parte.unita.sigla} ${parte.unita.definizione ?? ''}`.trim() : 'tutto ciò che è visibile', larghezza_m: tondo(Math.max(...d.lati)), profondita_m: tondo(Math.min(...d.lati)), altezza_m: d.altezza === null ? undefined : tondo(d.altezza), perimetro_in_pianta_m: tondo(d.perimetro, 1), area_in_pianta_m2: tondo(d.area, 1), area_compreso_l_interno_m2: d.conInterno ? tondo(d.conInterno, 1) : undefined, volume_m3: d.volume === null ? undefined : tondo(d.volume, 1), nota: this.s.pianta ? 'Misure prese sulla pianta' : 'Misure prese sul modello 3D, quindi precise quanto il modello' }
    }
    const p = this.punti.map(q => this.#metri(q)), piano = this.s.pianta
    if (this.modo === 'distanza' && p.length === 2) { const t = tratto(...p, piano); return { distanza_tra_i_due_punti_m: tondo(t.distanza), ...(!piano && { in_orizzontale_m: tondo(t.piano), dislivello_m: tondo(t.dislivello) }) } }
    if (this.modo === 'traccia' && this.chiuso) { const c = contorno(p, piano); return { area_tracciata_m2: tondo(c.area), perimetro_tracciato_m: tondo(c.perimetro) } }
    return null
  }
  get stato() { return this.modo ? `chi presenta sta segnando i punti per ${this.modo === 'distanza' ? 'una distanza' : 'un\'area'}: ${this.punti.length} finora` : '' }

  // --- disegno
  #schermo(parte, v) {
    const p = (parte ? parte.gruppo : this.s.corpo).localToWorld(v.clone()).project(this.s.camera)
    return p.z > 1 || p.z < -1 ? null : [((p.x + 1) / 2) * innerWidth, ((1 - p.y) / 2) * innerHeight]
  }
  aggiorna(ora) {
    const L = [], T = [], linea = (punti, classe = '') => { if (punti.length > 1 && punti.every(Boolean)) L.push([`M${punti.map(p => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join('L')}${/pieno|anello/.test(classe) ? 'Z' : ''}`, classe]) }
    const segno = (p, r = 5, classe = 'segno') => { if (p) L.push([`M${p[0] - r} ${p[1]}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0`, classe]) }
    const scritta = (p, testo, sotto = '') => { if (p) T.push([p[0], p[1], testo, sotto]) }, mezzo = (a, b) => a && b && [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
    const quota = (parte, a, b, testo) => { const p = this.#schermo(parte, a), q = this.#schermo(parte, b); if (!p || !q) return; linea([p, q], 'quota'); const l = Math.hypot(q[0] - p[0], q[1] - p[1]) || 1, n = [(-(q[1] - p[1]) / l) * 7, ((q[0] - p[0]) / l) * 7]; for (const e of [p, q]) linea([[e[0] - n[0], e[1] - n[1]], [e[0] + n[0], e[1] + n[1]]], 'quota'); const m = mezzo(p, q), c = this.centro, d = c ? Math.hypot(m[0] - c[0], m[1] - c[1]) || 1 : 1; scritta(c ? [m[0] + ((m[0] - c[0]) / d) * 52, m[1] + ((m[1] - c[1]) / d) * 30] : m, testo) } // il numero sta fuori dal pezzo
    if (this.attivo) this.s.scena.updateMatrixWorld()
    if (this.pezzo && (!this.pezzo.parte || this.pezzo.parte.presenza > 0.5)) this.#pezzo({ L, scritta, quota: (...x) => quota(...x, true) })
    if (this.modo) {
      const p = this.punti.map(q => this.#schermo(q.parte, q.locale)), qui = this.qui && this.#schermo(this.qui.parte, this.qui.locale), m = this.punti.map(q => this.#metri(q)), piano = this.s.pianta, aperto = !this.finito
      if (this.modo === 'traccia' && p.length > 2 && p.every(Boolean)) { linea(p, 'pieno'); const c = contorno(m, piano); scritta(p.reduce((s, q) => [s[0] + q[0] / p.length, s[1] + q[1] / p.length], [0, 0]), quadri(c.area), `perimetro ${metri(c.perimetro)}`) }
      linea(this.chiuso ? [...p, p[0]] : p, 'viva'); p.forEach(q => segno(q))
      if (this.modo === 'distanza' && p.length === 2) { const t = tratto(...m, piano); scritta(mezzo(...p), metri(t.distanza), !piano && t.piano > t.distanza * 0.1 && t.dislivello > t.distanza * 0.1 ? `in piano ${metri(t.piano)}, dislivello ${metri(t.dislivello)}` : '') }
      if (qui) {
        if (aperto && p.length && p.at(-1)) { linea([p.at(-1), qui], 'incerta'); if (!this.qui.sulPrimo && Math.hypot(p.at(-1)[0] - qui[0], p.at(-1)[1] - qui[1]) > 24) scritta([qui[0], qui[1] - 26], metri(tratto(m.at(-1), this.#metri(this.qui), piano).distanza)) }
        segno(qui, this.qui.preso || this.qui.sulPrimo ? 9 : 6, 'mira')
        const a = this.attesa, f = a && !a.fatto ? Math.min(0.999, (ora - a.da) / FERMO) : 0
        if (f > 0.12) { const g = f * Math.PI * 2, r = 17; L.push([`M${qui[0]} ${qui[1] - r}A${r} ${r} 0 ${f > 0.5 ? 1 : 0} 1 ${qui[0] + r * Math.sin(g)} ${qui[1] - r * Math.cos(g)}`, 'viva']) }
      }
    }
    this.#mostra(L, T)
  }
  #pezzo({ L, scritta, quota }) {
    const { parte, cosa, d } = this.pezzo, ha = x => cosa === 'tutto' || cosa === x, y = this.s.pianta ? d.alto : d.basso, b = parte?.scatola ?? new THREE.Box3().setFromPoints(d.rett ? d.rett.angoli.flatMap(p => [v3([p[0], d.basso, p[1]]), v3([p[0], d.alto, p[1]])]) : [v3()]), S = (x, z, h = y) => this.#schermo(parte, v3([x, h, z]))
    this.centro = this.#schermo(parte, b.getCenter(v3())); if (!this.centro) return
    if (ha('perimetro') || ha('area')) { const giri = d.contorni.map(c => c.punti.map(p => S(...p))); if (giri.every(g => g.every(Boolean))) L.push([giri.map(g => `M${g.map(p => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join('L')}Z`).join(''), ha('area') ? 'pieno' : 'anello']) }
    if (d.rett && ha('altezza') || cosa === 'tutto' && d.rett) {
      const a = d.rett.angoli, q = a.map(p => S(...p)); if (!q.every(Boolean)) return
      if (cosa === 'tutto') { const v = q.reduce((m, p, i) => (p[1] > q[m][1] ? i : m), 0); for (const w of [(v + 1) % 4, (v + 3) % 4]) quota(parte, v3([a[v][0], y, a[v][1]]), v3([a[w][0], y, a[w][1]]), metri(Math.hypot(a[v][0] - a[w][0], a[v][1] - a[w][1]) * this.k)) }
      if (d.altezza !== null) { const s = q.reduce((m, p, i) => (p[0] < q[m][0] ? i : m), 0); quota(parte, v3([a[s][0], d.basso, a[s][1]]), v3([a[s][0], d.alto, a[s][1]]), metri(d.altezza)) }
    }
    const righe = [ha('perimetro') && `perimetro ${metri(d.perimetro, this.s.pianta ? 2 : 1)}`, ha('area') && `area ${quadri(d.area)}${d.conInterno ? ` (con l'interno ${quadri(d.conInterno)})` : ''}`, ha('volume') && d.volume !== null && `volume ${cubi(d.volume)}`].filter(Boolean); if (!righe.length) return
    scritta(this.centro, righe[0], righe.slice(1).join(', '))
  }
  #mostra(L, T) {
    while (this.linee.length < L.length) { const p = svg('path'); this.tela.append(p); this.linee.push(p) }
    this.linee.forEach((p, i) => { const l = L[i]; p.style.display = l ? '' : 'none'; if (l) { p.setAttribute('fill-rule', 'evenodd'); p.setAttribute('d', l[0]); p.setAttribute('class', l[1]) } })
    while (this.scritte.length < T.length) { const e = document.createElement('div'); e.append(document.createElement('b'), document.createElement('small')); this.dove.append(e); this.scritte.push(e) }
    const poste = []
    this.scritte.forEach((e, i) => {
      const t = T[i]; e.hidden = !t; if (!t) return
      const [b, s] = e.children; if (b.textContent !== t[2]) b.textContent = t[2]; if (s.textContent !== t[3]) s.textContent = t[3]; s.hidden = !t[3]
      const w = e.offsetWidth, h = e.offsetHeight, x = Math.min(innerWidth - w / 2 - 8, Math.max(w / 2 + 8, t[0])); let y = Math.min(innerHeight - h / 2 - 8, Math.max(h / 2 + 8, t[1]))
      const libero = v => v > h / 2 && v < innerHeight - h / 2 && !poste.some(q => Math.abs(q.x - x) < (q.w + w) / 2 + 4 && Math.abs(q.y - v) < (q.h + h) / 2 + 4); y = [0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 6, -6].map(n => y + n * 18).find(libero) ?? y // due scritte non si coprono
      poste.push({ x, y, w, h }); e.style.transform = `translate(${x}px, ${y}px) translate(-50%, -50%)`
    })
  }
}
