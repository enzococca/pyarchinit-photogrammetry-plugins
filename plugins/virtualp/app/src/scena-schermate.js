import { lavagna } from './lavagna.js'
import { VIDEO } from './formati.js'
// Le schermate intorno a chi parla: si indicano per aprirle, si pizzicano per ingrandirle.
export const SLIDE = { destra: [67, 47, 60], sinistra: [33, 47, 60], centro: [50, 46, 74] } // x, y, larghezza in % dello schermo
export const giro = x => Math.round((50 - x) * 0.35) // le schermate ai lati guardano verso chi parla

export class ScenaSchermate {
  constructor(dati, contenitore, url) {
    this.el = contenitore
    this.slide = dati.tipo === 'slide' // una sola immagine grande, sempre aperta
    this.comandi = this.slide ? [] : [['Mostra tutte', () => this.tutte()], ['Chiudi tutte', () => this.reset()]]
    const [sx, sy, sl] = SLIDE[dati.posto] ?? SLIDE.destra
    const voci = this.slide ? (dati.file || dati.righe ? [{ ...dati, x: sx, y: sy, larghezza: sl }] : []) : dati.schermate ?? []
    if (this.slide && VIDEO.test(dati.file ?? '')) this.comandi = [[() => (this.filmato?.paused === false ? 'Pausa' : 'Avvia'), () => this.voce('video', this.filmato.paused ? 'avvia' : 'pausa')], ['Da capo', () => this.voce('video', 'capo')]]
    this.voci = voci.map(s => {
      const el = document.createElement('div')
      el.className = this.slide ? 'schermata slide' : 'schermata chiusa'
      el.dataset.hit = 'schermata'
      el.style.left = `${s.x}%`; el.style.top = `${s.y}%`; el.style.setProperty('--larghezza', s.larghezza)
      el.style.setProperty('--giro', this.slide ? '0deg' : `${giro(s.x)}deg`)
      const quadro = document.createElement('div'); quadro.className = 'quadro'
      if (VIDEO.test(s.file ?? '')) { const v = this.filmato = Object.assign(document.createElement('video'), { src: url(s.file), playsInline: true, preload: 'auto', loop: !!s.ripeti, muted: !!s.muto }); if (s.subito) v.autoplay = true; v.dataset.hit = 'filmato'; delete el.dataset.hit; quadro.append(v) } else if (s.file) { const img = document.createElement('img'); img.src = url(s.file); img.alt = s.titolo; quadro.append(img) } else quadro.append(lavagna(s))
      const testo = document.createElement('div'); testo.className = 'testo'
      const segnale = document.createElement('i'); segnale.className = 'segnale'
      testo.append(segnale, etichetta(s.titolo, s.testo))
      el.append(quadro)
      if (!this.slide && (s.titolo || s.testo)) el.append(testo)
      else if (!this.slide) { testo.classList.add('solo-segnale'); el.append(testo) }
      const punti = document.createElement('div')
      punti.style.cssText = 'position:absolute;inset:0;pointer-events:none'
      for (const p of s.punti ?? []) {
        const b = document.createElement('div'); b.className = 'punto'; b.dataset.hit = 'punto'
        b.style.left = `${p.x}%`; b.style.top = `${p.y}%`
        const nota = document.createElement('span'); nota.append(...etichetta(p.titolo, p.testo).childNodes)
        b.append(nota); punti.append(b)
      }
      // i punti stanno sopra il quadro ma fuori dal suo ritaglio, così le note non vengono tagliate
      const cornice = document.createElement('div'); cornice.style.position = 'relative'
      quadro.replaceWith(cornice); cornice.append(quadro, punti)
      contenitore.append(el)
      return el
    })
  }

  indica(el, ms) {
    if (el.classList.contains('schermata')) this.ultima = el
    if (el.classList.contains('chiusa') && ms > 220) el.classList.remove('chiusa')
  }

  premi(el) {
    if (el.dataset.hit === 'filmato') return void this.voce('video', el.paused ? 'avvia' : 'pausa')
    if (el.classList.contains('punto')) return
    const grande = !el.classList.contains('grande')
    this.voci.forEach(v => v.classList.remove('grande'))
    el.classList.remove('chiusa')
    el.classList.toggle('grande', grande)
  }

  // due indici che si allontanano = mostra tutte, che si avvicinano = chiudi tutte; due pizzichi = ingrandisci l'ultima indicata
  get gesto() { return { apertura: +(!this.slide && this.voci.filter(v => !v.classList.contains('chiusa')).length > this.voci.length / 2), zoom: 1 } }
  dueMani(g) {
    if (g.fine && g.apertura !== undefined && g.apertura !== this.gesto.apertura) g.apertura ? this.tutte() : this.reset()
    if (g.zoom > 1.35 && !this.occupata && this.ultima) this.premi(this.ultima)
    if (g.zoom < 0.7 && this.occupata) this.voci.forEach(v => v.classList.remove('grande'))
  }

  avanti() { // tastiera/telecomando: una schermata alla volta
    const v = this.voci.find(v => v.classList.contains('chiusa'))
    v?.classList.remove('chiusa')
    return !!v
  }

  // --- voce
  get nomi() {
    return { ...(this.filmato && { filmato: true }), immagini: this.slide ? [] : this.voci.map(v => v.querySelector('.testo b')?.textContent ?? ''),
      punti: this.voci.flatMap((v, i) => [...v.querySelectorAll('.punto')].map((p, k) => ({ titolo: p.querySelector('b').textContent, testo: p.querySelector('small').textContent, dove: [i, k] }))) }
  }
  #questa() { return this.voci.find(v => v.classList.contains('grande')) ?? this.ultima ?? (this.slide ? this.voci[0] : this.voci.findLast(v => !v.classList.contains('chiusa'))) }
  #grande(el) { if (!el.classList.contains('grande')) this.premi(el) }
  #punto(el, k) {
    const punti = el ? [...el.querySelectorAll('.punto')] : []
    this.el.querySelectorAll('.detta').forEach(p => p.classList.remove('detta'))
    if (k === null) return
    if (!punti[k]) return punti.length ? 'Non ci sono altre note' : 'Apri prima un\'immagine con le note'
    if (!this.slide) this.#grande(el)
    this.ultima = el; punti[k].classList.add('detta')
  }
  voce(nome, v) {
    const el = this.#questa()
    if (nome === 'video') { const f = this.filmato; if (!f) return 'Qui non c\'è un video'; if (v === 'pausa') return void f.pause(); if (v === 'capo') f.currentTime = 0; f.play().catch(() => { f.muted = true; return f.play() }).catch(() => {}); return }
    if (nome === 'tutte') v ? this.tutte() : this.reset()
    else if (nome === 'azzera') { this.#punto(null, null); this.reset() }
    else if (nome === 'apri') { const q = v === null ? el : this.voci[v]; if (!q) return 'Indica prima un\'immagine'; q.classList.remove('chiusa'); this.ultima = q }
    else if (nome === 'chiudi') { this.#punto(null, null); if (!el) return; if (el.classList.contains('grande')) el.classList.remove('grande'); else if (!this.slide) el.classList.add('chiusa') }
    else if (nome === 'grandezza') { if (!el) return 'Indica prima un\'immagine'; v > 0 ? this.#grande(el) : el.classList.remove('grande') }
    else if (nome === 'punto') {
      if (Array.isArray(v)) return this.#punto(this.voci[v[0]], v[1])
      const ora = el ? [...el.querySelectorAll('.punto')].findIndex(p => p.classList.contains('detta')) : -1
      return this.#punto(el, typeof v === 'string' ? (v === '+1' ? ora + 1 : ora - 1) : v)
    }
  }

  get occupata() { return this.voci.some(v => v.classList.contains('grande')) }
  tutte() { if (!this.slide) this.voci.forEach(v => v.classList.remove('chiusa', 'grande')) }
  reset() { this.voci.forEach(v => { v.classList.remove('grande'); if (!this.slide) v.classList.add('chiusa') }) }
  async pronta() {}
  aggiorna() {}
  chiudi() { this.filmato?.pause(); this.el.replaceChildren() }
}

function etichetta(titolo, testo) {
  const d = document.createElement('div'), b = document.createElement('b'), s = document.createElement('small')
  b.textContent = titolo; s.textContent = testo ?? ''
  d.append(b, s)
  return d
}
