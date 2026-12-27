// Due immagini sovrapposte, prima e dopo: si pizzica o si trascina il cursore per scoprire l'una o l'altra.
import { crea } from './archivio.js'
import { SLIDE } from './scena-schermate.js'
export class ScenaConfronto {
  taglio = 50; meta = 50; versione = 0; presa = null
  constructor(dati, contenitore, url) {
    this.dati = dati; this.el = contenitore; this.url = url; this.calmo = matchMedia('(prefers-reduced-motion: reduce)').matches; this.titoli = [dati.prima?.titolo || 'Prima', dati.dopo?.titolo || 'Dopo']
    this.comandi = [[this.titoli[0], () => this.vai(100)], ['Metà e metà', () => this.vai(50)], [this.titoli[1], () => this.vai(0)]]
  }
  async pronta() {
    const { prima, dopo } = this.dati; if (!prima?.file || !dopo?.file) throw new Error('Il confronto ha bisogno di due immagini: aggiungile nel costruttore.')
    const [x, y, l] = SLIDE[this.dati.posto] ?? SLIDE.destra, sotto = crea('img', { src: this.url(dopo.file), alt: this.titoli[1] }), sopra = crea('img', { src: this.url(prima.file), alt: this.titoli[0], className: 'sopra' })
    await Promise.all([sotto, sopra].map(i => i.decode().catch(() => { throw new Error('Una delle due immagini non si carica.') })))
    this.quadro = crea('div', { className: 'quadro' }, sotto, sopra, crea('b', { className: 'nome-prima', textContent: this.titoli[0] }), crea('b', { className: 'nome-dopo', textContent: this.titoli[1] }), crea('i', { className: 'taglio' }))
    const c = crea('div', { className: 'schermata slide confronto' }, this.quadro); Object.assign(c.style, { left: `${x}%`, top: `${y}%` }); c.style.setProperty('--larghezza', l); this.el.append(c); this.#metti()
  }
  vai(t) { this.meta = t; if (this.calmo) this.taglio = t; this.versione++ }
  #metti() { this.quadro?.style.setProperty('--taglio', `${this.taglio}%`); this.quadro?.classList.toggle('solo-dopo', this.taglio < 12); this.quadro?.classList.toggle('solo-prima', this.taglio > 88) }
  // la mano o il mouse che stringe sull'immagine porta con sé il cursore
  puntatori(lista) {
    const p = lista.find(q => q.pizzico && !q.soloPezzi); if (!p || !this.quadro) { this.presa = null; return }
    const r = this.quadro.getBoundingClientRect(); if (this.presa !== p.id && (p.x < r.left - 30 || p.x > r.right + 30 || p.y < r.top || p.y > r.bottom)) return
    this.presa = p.id; this.meta = this.taglio = Math.min(100, Math.max(0, ((p.x - r.left) / r.width) * 100)); this.#metti()
  }
  get situazione() { return `${this.versione}` }
  get nomi() { return { voci: [this.dati.prima, this.dati.dopo].map((v, i) => ({ titolo: this.titoli[i], dati: { immagine: this.titoli[i], testo: v?.testo || undefined } })), confronto: true } }
  voce(nome, v) { if (nome === 'voce') this.vai(v === 0 ? 100 : v === 1 ? 0 : v === '+1' ? 0 : 100); else if (nome === 'taglio') this.vai(v); else if (nome === 'azzera') this.reset(); else return 'Qui questo comando non vale' }
  avanti() { if (this.meta > 50) { this.vai(50); return true } if (this.meta > 0) { this.vai(0); return true } return false }
  reset() { this.vai(50) }
  aggiorna(ora, dt) { if (this.presa || Math.abs(this.meta - this.taglio) < 0.05) return; this.taglio += (this.meta - this.taglio) * Math.min(1, dt * 5); this.#metti() }
  chiudi() { this.el.replaceChildren() }
}
