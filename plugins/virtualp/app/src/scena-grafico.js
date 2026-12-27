// Numeri da una tabella: colonne, barre, linee o numeri grandi. Si indica un dato per leggerne il valore.
import { crea } from './archivio.js'
import { COLORI, disegna } from './grafico.js'
import { SLIDE } from './scena-schermate.js'
import { leggiTabella, scrivi } from './tabella.js'
export class ScenaGrafico {
  scelta = null; conTabella = false; versione = 0
  constructor(dati, contenitore) { this.dati = dati; this.el = contenitore; this.tab = leggiTabella(dati.tabella) }
  async pronta() {
    const { tab, dati } = this; if (tab.errore) throw new Error(`Il grafico non si disegna. ${tab.errore}.`)
    const [x, y, l] = SLIDE[dati.posto] ?? SLIDE.destra, dentro = crea('div', { className: 'carta-grafico' }), cornice = crea('div', { className: 'schermata slide dati' }, crea('div', { className: 'quadro' }, dentro)); Object.assign(cornice.style, { left: `${x}%`, top: `${y}%` }); cornice.style.setProperty('--larghezza', l)
    if (dati.forma === 'numeri') this.gruppi = tab.etichette.slice(0, 9).map((nome, i) => { const c = crea('div', { className: 'numero' }, crea('small', { textContent: nome }), crea('b', { textContent: scrivi(tab.serie[0].valori[i], dati.unita) }), ...tab.serie.slice(1, 3).map(s => crea('span', { textContent: `${s.nome}: ${scrivi(s.valori[i])}` }))); c.dataset.hit = 'dato'; c.dataset.i = i; return c })
    else { const g = disegna(tab, dati); this.gruppi = g.gruppi; this.fasce = g.fasce; this.svg = g.svg }
    this.valore = crea('div', { className: 'valore-dato', hidden: true })
    this.tavola = crea('table', { hidden: true }, crea('thead', {}, crea('tr', {}, crea('th', { textContent: tab.intestazione }), ...tab.serie.map(s => crea('th', { textContent: s.nome })))), crea('tbody', {}, ...tab.etichette.map((e, i) => crea('tr', {}, crea('th', { textContent: e }), ...tab.serie.map(s => crea('td', { textContent: scrivi(s.valori[i], dati.unita) }))))))
    if (tab.etichette.length > 12) this.tavola.classList.add('fitta')
    this.disegno = dati.forma === 'numeri' ? crea('div', { className: 'numeri' }, ...this.gruppi) : crea('div', { className: 'disegno' }, this.svg, this.valore)
    if (dati.forma !== 'numeri' && tab.serie.length > 1) dentro.append(crea('div', { className: 'legenda' }, ...tab.serie.map((s, i) => { const q = crea('i'); q.style.background = COLORI[i]; return crea('span', {}, q, s.nome) })))
    dentro.append(this.disegno, this.tavola); if (dati.fonte) dentro.append(crea('small', { className: 'fonte', textContent: dati.fonte }))
    this.el.append(cornice)
  }
  get comandi() { return [[() => (this.conTabella ? 'Grafico' : 'Tabella'), () => this.voce('tabella', !this.conTabella)]] }
  scegli(i) {
    if (i === this.scelta) return; this.scelta = i; this.versione++
    this.disegno.classList.toggle('con-scelta', i !== null); this.gruppi.forEach((g, n) => g.classList.toggle('scelto', n === i)); this.tavola.querySelectorAll('tbody tr').forEach((r, n) => r.classList.toggle('scelto', n === i))
    this.valore.hidden = i === null || !this.fasce; if (i === null || !this.fasce) return
    const [x, y] = this.fasce[i].centro; this.valore.replaceChildren(crea('b', { textContent: this.tab.etichette[i] }), ...this.tab.serie.map((s, j) => { const q = crea('i'); q.style.background = COLORI[j]; return crea('span', {}, ...(this.tab.serie.length > 1 ? [q, `${s.nome} `] : []), crea('strong', { textContent: scrivi(s.valori[i], this.dati.unita) })) }))
    Object.assign(this.valore.style, x > 0.55 ? { left: '', right: `${(1 - x) * 100 + 3}%` } : { right: '', left: `${x * 100 + 3}%` }); this.valore.style.top = `${Math.min(0.68, Math.max(0.02, y - 0.05)) * 100}%`
  }
  indica(el, ms) { if (el.dataset.i !== undefined && ms > 120) this.scegli(+el.dataset.i) }
  premi(el) { if (el.dataset.i !== undefined) this.scegli(+el.dataset.i) }
  get datoScelto() { return this.scelta === null ? null : this.nomi.voci[this.scelta] }
  get situazione() { return `${this.versione}` }
  get nomi() { return { voci: (this.tab.etichette ?? []).map((e, i) => ({ titolo: e, dati: { voce: e, ...Object.fromEntries(this.tab.serie.map(s => [s.nome, scrivi(s.valori[i], this.dati.unita)])) } })), dati: { tabella: this.conTabella } } }
  voce(nome, v) {
    if (nome === 'tabella') { this.conTabella = v; this.tavola.hidden = !v; this.disegno.hidden = v; this.versione++ }
    else if (nome === 'voce') { const n = typeof v === 'string' ? (this.scelta ?? (v === '+1' ? -1 : this.tab.etichette.length)) + +v : v; if (n < 0 || n >= this.tab.etichette.length) return 'Non ci sono altri dati'; this.scegli(n) }
    else if (nome === 'azzera' || nome === 'chiudi' || nome === 'scheda') this.reset()
    else return 'Qui questo comando non vale'
  }
  avanti() { return false }
  reset() { this.scegli(null); this.voce('tabella', false) }
  aggiorna() {}
  chiudi() { this.el.replaceChildren() }
}
