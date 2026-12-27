// La linea del tempo: eventi con data, testo e foto. Si indica un evento, o si va avanti uno alla volta.
import { crea } from './archivio.js'
import { posizioni } from './tabella.js'
export class ScenaTempo {
  scelta = null; versione = 0
  constructor(dati, contenitore, url) { this.dati = dati; this.el = contenitore; this.url = url; this.eventi = dati.eventi ?? [] }
  async pronta() {
    if (!this.eventi.length) throw new Error('Questa linea del tempo non ha ancora eventi: aggiungili nel costruttore.')
    const p = posizioni(this.eventi, this.dati.proporzione); this.striscia = crea('div', { className: `striscia${this.eventi.length > 9 || this.dati.proporzione ? ' fitta' : ''}`, })
    this.pieno = crea('i', { className: 'percorso' }); this.striscia.append(crea('i', { className: 'filo-tempo' }), this.pieno); this.striscia.style.setProperty('--n', this.eventi.length)
    this.punti = this.eventi.map((e, i) => { const b = crea('div', { className: 'evento' }, crea('span', { textContent: e.titolo }), crea('i'), crea('b', { textContent: e.data })); b.style.left = `${p[i] * 100}%`; b.dataset.hit = 'evento'; b.dataset.i = i; this.striscia.append(b); return b })
    this.posizione = p; this.carta = crea('div', { className: `schermata slide carta-tempo ${this.dati.posto === 'destra' ? 'a-destra' : this.dati.posto === 'centro' ? 'al-centro' : 'a-sinistra'}`, hidden: true }); this.el.append(this.carta, this.striscia)
    let fine = -Infinity; const larga = this.striscia.clientWidth; for (const i of [...p.keys()].sort((a, b) => p[a] - p[b])) { const b = this.punti[i].querySelector('b'), w = b.offsetWidth / 2, x = p[i] * larga; if (x - w < fine + 8) b.classList.add('coperta'); else fine = x + w } // le date che si accavallano compaiono quando si indicano
  }
  comandi = [['Evento prima', () => this.voce('voce', '-1')], ['Evento dopo', () => this.voce('voce', '+1')]]
  scegli(i) {
    if (i === this.scelta) return; this.scelta = i; this.versione++; this.punti.forEach((b, n) => b.classList.toggle('scelto', n === i)); this.carta.hidden = i === null; this.pieno.style.width = i === null ? 0 : `${this.posizione[i] * 100}%`; if (i === null) return
    const e = this.eventi[i]; this.carta.replaceChildren(crea('div', { className: 'quadro' }, ...(e.file ? [crea('img', { src: this.url(e.file), alt: e.titolo })] : []), crea('div', { className: 'racconto-tempo' }, crea('small', { textContent: e.data }), crea('h2', { textContent: e.titolo }), ...(e.testo ? [crea('p', { textContent: e.testo })] : []))))
  }
  indica(el, ms) { if (el.dataset.i !== undefined && ms > 250) this.scegli(+el.dataset.i) }
  premi(el) { if (el.dataset.i !== undefined) this.scegli(+el.dataset.i) }
  get datoScelto() { return this.scelta === null ? null : this.nomi.voci[this.scelta] }
  get situazione() { return `${this.versione}` }
  get nomi() { return { voci: this.eventi.map(e => ({ titolo: e.titolo || e.data, dati: { data: e.data, evento: e.titolo, testo: e.testo || undefined } })), tempo: true } }
  voce(nome, v) {
    if (nome === 'voce') { const n = typeof v === 'string' ? (this.scelta ?? (v === '+1' ? -1 : this.eventi.length)) + +v : v; if (n < 0) return 'Sei al primo evento'; if (n >= this.eventi.length) return 'Gli eventi sono finiti: per cambiare scena di\' "prossima slide"'; this.scegli(n) }
    else if (nome === 'azzera' || nome === 'chiudi' || nome === 'scheda') this.reset()
    else return 'Qui questo comando non vale'
  }
  avanti() { return this.voce('voce', '+1') === undefined }
  reset() { this.scegli(null) }
  aggiorna() {}
  chiudi() { this.el.replaceChildren() }
}
