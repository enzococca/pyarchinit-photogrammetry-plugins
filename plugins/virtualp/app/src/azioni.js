// Le azioni di Jarvis sul progetto: quelle che modificano aspettano la conferma data sullo schermo, mai a voce.
// Senza browser: provate in test/azioni.test.js
const ATTESA = 'Ho mostrato sullo schermo la richiesta di conferma: chi presenta deve confermare a mano o con un tasto. L’esito arriverà in un messaggio.'
const OCCUPATO = { error: 'c’è già un’azione in attesa o in corso' }

export function riassunto(titolo, r) {
  const come = r.rifiutata ? 'non eseguita' : r.error ? r.error : r.stopped ? 'fermata' : r.declined ? 'annullata, niente è stato scritto' : r.ran ? 'fatto' : 'esito non riconosciuto'
  return `${titolo}: ${come}`
}
// ms da quando la scheda è aperta. Il dito preme dopo 900 ms di sosta: se era già lì quando è comparsa, non vale
export const puoConfermare = (ms, fidato) => ms > (fidato ? 800 : 1500)

export class Azioni {
  #richiesta = null; #occupato = false

  constructor({ api, scheda, esito, pausa = () => new Promise(r => setTimeout(r, 700)), conferme = () => true }) { Object.assign(this, { api, scheda, esito, pausa, conferme }) }

  get inAttesa() { return !!this.#richiesta }

  async chiedi(nome, argomenti = {}) {
    if (this.#occupato || this.#richiesta) return OCCUPATO
    this.#occupato = true
    let subito = false
    try {
      const r = await this.api('POST', 'jarvis/azione', { nome, argomenti })
      if (r.lavoro) return await this.#segui(r.lavoro)
      if (!r.conferma) return r
      this.#richiesta = { nome, argomenti, ...r.conferma }
      this.scheda(this.#richiesta)
      subito = !this.conferme() && !r.conferma.codice // il codice scritto dal modello si conferma sempre
      return subito ? { avviata: 'L’azione è partita. L’esito arriverà in un messaggio.' } : { in_attesa: ATTESA }
    } finally { this.#occupato = false; if (subito) this.conferma() }
  }

  async conferma() {
    const q = this.#richiesta
    if (!q || this.#occupato) return
    this.#richiesta = null; this.#occupato = true
    let fine
    try {
      this.scheda({ ...q, lavora: true })
      const r = await this.api('POST', 'jarvis/azione', { nome: q.nome, argomenti: q.argomenti, confermata: true, chunk: q.chunk })
      fine = r.lavoro ? await this.#segui(r.lavoro) : r.error ? r : { error: 'l’azione non è partita' }
    } catch (e) { fine = { error: e.message } } finally { this.#occupato = false }
    this.scheda(null); this.esito(q.titolo, fine)
  }

  annulla() {
    const q = this.#richiesta
    if (!q) return
    this.#richiesta = null; this.scheda(null); this.esito(q.titolo, { rifiutata: true })
  }

  ferma() { return this.api('POST', 'jarvis/azione/ferma', {}) }

  async #segui(lavoro) {
    let persi = 0
    for (;;) {
      try {
        const r = await this.api('POST', 'jarvis/azione/stato', { lavoro })
        if (r.error) return r
        if (r.fatto) return r.esito
        persi = 0
      } catch (e) { // una richiesta persa non vuol dire che l'azione è fallita
        if (++persi > 20) return { error: `non so com’è finita: ${e.message}` }
      }
      await this.pausa()
    }
  }
}
