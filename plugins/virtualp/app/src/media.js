// Foto, video e PDF allegati alle unità: miniature nella scheda e visore, in un riquadro piccolo o ingrandito.
import { crea } from './archivio.js'
import { Documento } from './documento.js'
import { Lettore, leggiPagina } from './lettura.js'

import { PDF, VIDEO } from './formati.js'
export { PDF, VIDEO }
export const genere = m => (m.codice ? 'codice' : VIDEO.test(m.file) ? 'video' : PDF.test(m.file) ? 'pdf' : 'foto')
const NOMI = { video: 'Video', pdf: 'Documento', codice: 'Codice', foto: 'Foto' }
const PICCOLO = 0.26, LEGGIBILE = 0.42, GRANDE = 0.72, limita = (v, a, b) => Math.min(b, Math.max(a, v))

// Python a colori: commenti, testi, parole chiave
const PEZZI = /(#.*$)|("""[\s\S]*?(?:"""|$)|'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")|\b(def|class|if|elif|else|for|in|return|import|from|try|except|with|as|not|and|or|None|True|False|while|raise|pass|self)\b/g
export function colora(t) {
  const esce = []; let da = 0
  for (const m of t.matchAll(PEZZI)) { if (m.index > da) esce.push(t.slice(da, m.index)); esce.push(crea('span', { className: m[1] ? 'nota' : m[2] ? 'testo' : 'chiave', textContent: m[0] })); da = m.index + m[0].length }
  return [...esce, t.slice(da) || ' ']
}

export function miniature(media, url, apri) {
  return crea('div', { className: 'miniature' }, ...media.slice(0, 4).map((m, i) => {
    const g = genere(m), b = crea('button', { className: g, ariaLabel: m.titolo || `${NOMI[g]} ${i + 1}`, onclick: () => { apri(i); b.blur() } },
      g === 'pdf' ? crea('b', { textContent: 'PDF' }) : crea(g === 'video' ? 'video' : 'img', { src: url(m.file), alt: '', draggable: false, muted: true, preload: 'metadata' }), i === 3 && media.length > 4 && crea('span', { textContent: `+${media.length - 3}` }))
    b.dataset.hit = 'comando'; return b
  }))
}

export class Visore {
  media = null; i = 0; larga = PICCOLO; posto = null // larga: parte dello schermo; posto: centro del riquadro, null = al suo posto solito
  #preso = null
  lettore = new Lettore()
  constructor(el, url, { sinistra = false, dillo = () => {} } = {}) {
    Object.assign(this, { el, url, sinistra, dillo })
    const tasto = (testo, fn, quando = () => true, ripeti) => { const b = crea('button', { onclick: () => { const t = fn(); if (t) this.dillo(t); b.blur() } }); b.testo = typeof testo === 'function' ? testo : () => testo; b.quando = quando; b.dataset.hit = 'comando'; if (ripeti) b.dataset.ripeti = 1; return b }
    const pdf = () => this.tipo === 'pdf', molti = () => this.media.length > 1
    this.titolo = crea('b'); this.conto = crea('small'); this.testa = crea('header', {}, this.titolo, this.conto)
    this.corpo = crea('div', { className: 'corpo' }); this.barra = crea('div', { className: 'barra-tempo', hidden: true }, crea('i')); this.barra.dataset.hit = 'barra'
    this.segni = crea('div', { className: 'segnalibri' })
    this.tasti = crea('div', { className: 'tasti' },
      tasto(() => (this.video?.paused ? 'Avvia' : 'Pausa'), () => this.pausa(), () => this.tipo === 'video'), tasto('Da capo', () => this.daCapo(), () => this.tipo === 'video'),
      tasto(() => (this.grande ? 'Pagina prima' : '‹ Pag.'), () => this.pagina('-1'), () => pdf() && this.doc?.pagine > 1, true), tasto(() => (this.grande ? 'Pagina dopo' : 'Pag. ›'), () => this.pagina('+1'), () => pdf() && this.doc?.pagine > 1, true),
      tasto(() => (this.lettore.attivo ? 'Basta leggere' : 'Leggi'), () => this.leggi(!this.lettore.attivo), () => pdf() && this.doc?.voci.length),
      tasto('Capoverso', () => this.capoverso('+1'), () => pdf() && this.doc?.voci.length, true), tasto(() => (this.grande ? 'Pagina intera' : 'Intera'), () => this.capoverso(null), () => pdf() && this.doc?.scelto),
      tasto(() => (this.grande ? 'Riduci' : 'Ingrandisci'), () => this.ingrandisci(!this.grande)), tasto(() => (this.grande ? 'Altro allegato' : 'Altro'), () => this.scorri(1), molti), tasto('Chiudi', () => this.chiudi()))
    el.replaceChildren(this.testa, this.corpo, this.barra, this.segni, this.tasti); el.dataset.hit = 'riquadro'
    this.misura = () => this.#metti(); addEventListener('resize', this.misura)
  }
  get aperto() { return !!this.media }
  get grande() { return this.aperto && this.larga >= 0.5 }
  get m() { return this.media?.[this.i] }
  get tipo() { return this.m && genere(this.m) }
  get stato() { return this.aperto ? `${this.tipo} ${this.doc?.pagine ?? 0}` : '' } // quando cambia, cambiano le frasi possibili

  apri(media, i, sigla) {
    if (!media?.length) return
    const eraCodice = this.tipo === 'codice', codice = genere(media[0]) === 'codice'
    if (!this.aperto || eraCodice !== codice) { this.larga = codice ? LEGGIBILE : PICCOLO; this.posto = null }
    Object.assign(this, { media, sigla }); return this.#mostra(limita(i, 0, media.length - 1))
  }
  scorri(d) { return this.#mostra((this.i + d + this.media.length) % this.media.length) }
  #svuota() { this.lettore.ferma(); if (this.video) { this.video.pause(); this.video.removeAttribute('src'); this.video.load() } this.doc?.chiudi(); this.video = this.doc = this.foto = this.testo = null; this.corpo.replaceChildren() }
  #mostra(i) {
    this.#svuota(); this.i = i; const m = this.m, src = this.url(m.file)
    this.el.classList.add('aperto'); this.barra.hidden = this.tipo !== 'video'; this.segni.replaceChildren()
    if (this.tipo === 'pdf') {
      const d = this.doc = new Documento(src); this.corpo.append(d.foglio, crea('p', { className: 'attesa', textContent: 'Apro il documento…' }))
      this.segni.append(...(m.segnalibri ?? []).slice(0, 6).map(s => { const b = crea('button', { textContent: s.titolo || `Pagina ${s.pagina}`, onclick: () => { this.segnalibro(s); b.blur() } }); b.dataset.hit = 'comando'; return b }))
      d.pronto.then(() => { if (this.doc === d) { this.corpo.querySelector('.attesa')?.remove(); this.#aggiorna() } }).catch(e => { console.error(e); const p = this.doc === d && this.corpo.querySelector('.attesa'); if (p) p.textContent = e.message })
      this.#aggiorna(); return d.pronto.catch(() => {})
    }
    if (this.tipo === 'codice') {
      this.testo = crea('div', { className: 'codice' }, m.codice.nota && crea('p', { textContent: m.codice.nota }), crea('pre', {}, ...m.codice.righe.map(([n, t, forte]) => crea('div', { className: forte ? 'forte' : '' }, crea('i', { textContent: n }), ...colora(t)))))
      this.colonne = Math.max(46, ...m.codice.righe.map(r => r[1].length + 6)); this.corpo.append(this.testo); return this.#aggiorna()
    }
    const f = this.tipo === 'video' ? (this.video = crea('video', { src, playsInline: true, preload: 'auto' })) : (this.foto = crea('img', { src, alt: m.titolo ?? '', draggable: false }))
    f.addEventListener(this.video ? 'loadedmetadata' : 'load', () => this.#aggiorna())
    f.addEventListener('error', () => { if (f.isConnected && f.getAttribute('src')) this.corpo.replaceChildren(crea('p', { className: 'attesa', textContent: 'Questo file non si apre.' })) })
    this.corpo.append(f); if (this.video) { f.addEventListener('timeupdate', () => { this.barra.firstChild.style.width = `${(f.currentTime / f.duration || 0) * 100}%` }); this.#suona() }
    this.#aggiorna()
  }
  #suona() { const v = this.video; v.play().catch(() => { if (v !== this.video) return; v.muted = true; v.play().catch(() => {}) }) } // senza un clic il browser fa partire solo i video muti

  // --- comandi: restituiscono un testo solo se c'è qualcosa da spiegare
  pausa(ferma) { const v = this.video; if (!v) return 'Apri prima un video'; if (ferma ?? !v.paused) v.pause(); else this.#suona() }
  daCapo() { if (!this.video) return 'Apri prima un video'; this.video.currentTime = 0; this.#suona() }
  ingrandisci(si) { if (!this.aperto) return; this.larga = si ? GRANDE : this.testo ? LEGGIBILE : PICCOLO; if (si) this.prima = this.posto; this.posto = si ? null : this.prima ?? null; this.#aggiorna() }
  async pagina(v) {
    const d = this.doc; if (!d) return 'Apri prima un documento'
    this.lettore.ferma(); await d.pronto; const n = typeof v === 'string' ? d.n + +v : v
    if (!(await d.vai(n))) return n < 1 ? 'È la prima pagina' : `Il documento ha ${d.pagine === 1 ? 'una pagina' : `${d.pagine} pagine`}`
    this.#aggiorna()
  }
  async capoverso(v) {
    const d = this.doc; if (!d) return 'Apri prima un documento'
    this.lettore.ferma(); await d.pronto; if (!d.voci.length && v !== null) return 'In questa pagina non c\'è testo da scegliere: forse è una scansione'
    let n = typeof v === 'string' ? (d.scelto ?? (+v > 0 ? 0 : d.voci.length + 1)) + +v : v
    if (typeof v === 'string' && n > d.voci.length && d.n < d.pagine) { await d.vai(d.n + 1); n = d.voci.length ? 1 : null }
    else if (typeof v === 'string' && n < 1 && d.n > 1) { await d.vai(d.n - 1); n = d.voci.length || null }
    if (n !== null && (n < 1 || n > d.voci.length)) return `In questa pagina ci sono ${d.voci.length} capoversi`
    d.scegli(n); this.#aggiorna()
  }
  async leggi(si) {
    const d = this.doc; if (!si) { this.lettore.ferma(); return this.#aggiorna() }
    if (!d) return 'Apri prima un documento'
    await d.pronto; if (this.doc !== d) return
    if (!d.voci.length) return 'In questa pagina non c\'è testo da leggere: forse è una scansione'
    if (!leggiPagina(this.lettore, d, () => this.#aggiorna())) return 'Su questo computer non c\'è una voce italiana per leggere'
    this.#aggiorna()
  }
  async segnalibro(s) { const d = this.doc; if (!d) return; this.lettore.ferma(); await d.pronto; if (!(await d.vai(s.pagina, s.capoverso || null))) return 'Quella pagina non c\'è'; this.#aggiorna() }

  // --- aspetto

  #aggiorna() {
    if (!this.aperto) return
    const m = this.m, d = this.doc
    this.titolo.textContent = [this.sigla, m.titolo].filter(Boolean).join(' · ')
    this.conto.textContent = d?.n ? `pag. ${d.n} di ${d.pagine}` : this.media.length > 1 ? `${this.i + 1} di ${this.media.length}` : ''
    for (const b of this.tasti.children) { b.hidden = !b.quando(); b.textContent = b.testo() }
    this.#metti()
  }
  #metti() {
    if (!this.aperto) return
    const W = innerWidth, H = innerHeight, f = this.video ?? this.foto, grande = this.grande
    let w = this.larga * W, h
    if (this.doc) h = Math.min(H * 0.7, w * (grande ? 1.35 : 0.62))
    else if (this.testo) { this.testo.style.fontSize = `${limita((w - 36) / this.colonne / 0.61, 9, 26)}px`; this.corpo.style.height = 'auto'; h = Math.min(H * (grande ? 0.72 : 0.5), this.testo.scrollHeight) }
    else { const a = (f?.videoWidth || f?.naturalWidth || 16) / (f?.videoHeight || f?.naturalHeight || 9); h = w / a; const max = H * (grande ? 0.72 : 0.34 + this.larga * 0.3); if (h > max) { h = max; w = Math.max(h * a, W * 0.2) } }
    this.el.style.width = `${w}px`; this.corpo.style.height = `${h}px`; this.el.classList.toggle('grande', grande)
    document.body.classList.toggle('con-riquadro', !grande && !this.posto)
    const tutto = this.el.offsetHeight, c = this.posto ?? (grande ? { x: 0.5, y: 0.49 } : { x: this.sinistra ? 0.03 + w / W / 2 : 0.97 - w / W / 2, y: 0.03 + tutto / H / 2 })
    this.el.style.left = `${limita(c.x * W - w / 2, 8, Math.max(8, W - w - 8))}px`; this.el.style.top = `${limita(c.y * H - tutto / 2, 8, Math.max(8, H - tutto - 8))}px`
    document.body.style.setProperty('--sotto-riquadro', `${(parseFloat(this.el.style.top) || 0) + tutto + 12}px`) // la scheda si sposta sotto
    if (this.doc?.n) this.#inquadra(w, h)
  }
  // la pagina si avvicina al capoverso scelto; se no si vede larga quanto il riquadro (intera, quando è ingrandito)
  #inquadra(w, h) {
    const d = this.doc, r = d.riquadro, chiave = `${d.n} ${d.scelto}`, base = this.grande ? Math.min(w, h * d.aspetto) : w
    if (chiave !== this.vista) { this.vista = chiave; this.scorre = 0 }
    const largo = r ? limita(Math.min((w * 0.9) / r.w, ((h * 0.86) / r.h) * d.aspetto), base, base * 3) : base, alto = largo / d.aspetto
    let x = largo > w ? limita(w / 2 - (r ? r.x + r.w / 2 : 0.5) * largo, w - largo, 0) : (w - largo) / 2, y = alto > h ? limita((r ? h / 2 - (r.y + r.h / 2) * alto : 0) + this.scorre, h - alto, 0) : (h - alto) / 2
    if (alto > h) this.scorre = y - (r ? h / 2 - (r.y + r.h / 2) * alto : 0)
    Object.assign(d.foglio.style, { width: `${largo}px`, height: `${alto}px`, transform: `translate(${x}px, ${y}px)` })
  }

  // --- mani e mouse: chi afferra il riquadro lo porta con sé; da ingrandito, sul documento si scorre la pagina

  contiene(x, y) { if (!this.aperto) return false; const r = this.el.getBoundingClientRect(); return x > r.left && x < r.right && y > r.top && y < r.bottom }
  // vero se questo puntatore è impegnato col visore
  tieni(p, premuto, el) {
    if (!this.aperto) { this.#preso = null; return false }
    const g = this.#preso
    if (g?.id === p.id) {
      if (!p.pizzico) { this.#preso = null; this.el.classList.remove('preso'); if (g.corsa < (p.mano ? 24 : 6) && g.cap) this.capoverso(g.cap === this.doc?.scelto ? null : g.cap); return true }
      g.corsa = Math.max(g.corsa, Math.hypot(p.x - g.x0, p.y - g.y0))
      if (g.barra) this.#salta(p.x)
      else if (g.corsa > (p.mano ? 24 : 6)) {
        if (g.scorre) this.scorre += p.y - g.y
        else { const r = this.el.getBoundingClientRect(); this.el.classList.add('preso'); this.posto = { x: (r.left + r.width / 2 + p.x - g.x) / innerWidth, y: (r.top + r.height / 2 + p.y - g.y) / innerHeight } }
        this.#metti()
      }
      g.x = p.x; g.y = p.y; return true
    }
    if (!premuto || !el || el.dataset.hit === 'comando' || !(el === this.el || this.el.contains(el))) return false
    this.#preso = { id: p.id, x: p.x, y: p.y, x0: p.x, y0: p.y, corsa: 0, cap: el.numero, barra: el === this.barra, scorre: this.grande && !!this.doc && this.corpo.getBoundingClientRect().top < p.y && this.corpo.getBoundingClientRect().bottom > p.y }
    if (this.#preso.barra) this.#salta(p.x)
    return true
  }
  lascia(attivi) { if (this.#preso && !attivi.has(this.#preso.id)) { this.#preso = null; this.el.classList.remove('preso') } }
  #salta(x) { const r = this.barra.getBoundingClientRect(), v = this.video; if (v?.duration) v.currentTime = limita((x - r.left) / r.width, 0, 0.999) * v.duration }
  indica(el, ms) { if (el.numero && ms > 700 && this.doc && this.doc.scelto !== el.numero) this.capoverso(el.numero) } // dito fermo su un capoverso
  scala(z) { this.larga = limita(z, 0.18, 0.82); if (!this.grande && this.eraGrande) this.posto = null; this.eraGrande = this.grande; this.#metti(); this.#aggiorna() }

  chiudi() { if (!this.media) return; this.#svuota(); this.media = null; this.#preso = null; this.el.classList.remove('aperto', 'grande', 'preso'); document.body.classList.remove('con-riquadro') }
  distruggi() { this.chiudi(); removeEventListener('resize', this.misura) }
}
