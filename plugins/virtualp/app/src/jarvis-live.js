// Jarvis in conversazione continua, con GPT-Live: ascolta e parla insieme finché non lo si congeda. La voce conversa; quando
// serve agire, leggere o guardare passa il lavoro a un secondo modello, che usa gli stessi strumenti dell'altra voce.
// Si comanda come la classe Jarvis di jarvis.js. Senza browser: provato in test/jarvis-live.test.js
import { chiama, conRispondi, forzaDi, livello, microfono } from './jarvis-comune.js'
import { mossa, segui } from './racconto.js'

const CONGEDO = 'chiudi_conversazione', RIPOSO = 10 * 60_000 // si paga a tempo: se nessuno parla per dieci minuti si chiude
const nelBrowser = {
  pc: () => new RTCPeerConnection(), altoparlante: () => Object.assign(new Audio(), { autoplay: true }), ora: () => performance.now(),
  async suoni() { const audio = new AudioContext(); audio.resume().catch(() => {}); const m = await microfono(audio).catch(e => { audio.close(); throw e }); return { ...m, livello: f => { const a = livello(audio, f); return () => forzaDi(a) }, chiudi: () => audio.close() } },
  battito: fn => { const t = setInterval(fn, 200); return () => clearInterval(t) },
}

export class JarvisLive {
  #turno = 0; #pc = null; #canale = null; #suoni = null; #uscita = null; #forza = () => 0; #smetti = null
  #lavori = 0; #chiamate = new Map(); #ordini = new Set(); #fila = Promise.resolve()
  #situa = ''; #parlato = 0; #sentito = 0; #coda = ''; #detto = ''; #racconta = false; #mutoDa = 0; #fermata = false; #secondi = 0
  acceso = false; audioLui = null; come = 'sempre'; nome = 'fermo'

  constructor({ api, funzioni, esegui, stato, sente = () => {}, azioni = null, dopo, lingua = () => 'it', voce = () => 'vesper', contesto = async () => '', situazione = () => '', dove = 'presentazione', fermaVisita = () => {}, browser = nelBrowser }) {
    Object.assign(this, { api, funzioni, locale: esegui, avvisa: stato, sente, azioni, dopo, lingua, voce, contesto, situazione, dove, fermaVisita, b: browser })
  }

  // c'è una sola maniera di parlargli: niente tasto da tenere premuto
  modo() {} premi() {} lascia() {} finito() {}
  get libero() { return this.acceso && this.nome !== 'collego' && !this.#lavori }
  #metti(s) { if (s === this.nome) return; this.nome = s; this.avvisa(s) }
  #manda(m) { if (this.#canale?.readyState === 'open') this.#canale.send(JSON.stringify({ event_id: crypto.randomUUID(), ...m })) }

  async avvia() {
    if (this.acceso) return
    this.#stacca(); const mio = this.#turno; this.acceso = true; this.#secondi = 0; this.#metti('collego')
    try { await this.#collega(() => mio !== this.#turno) } catch (e) { if (mio === this.#turno) this.#fine({ errore: e.message }); return }
    if (mio !== this.#turno) return
    this.#parlato = this.#sentito = this.b.ora(); this.#metti('ascolto'); this.#smetti = this.b.battito(() => this.#batte())
  }
  async #collega(via) {
    const suoni = await this.b.suoni(); if (via()) { suoni.micro.getTracks().forEach(t => t.stop()); suoni.chiudi(); return }
    this.#suoni = suoni; const p = this.#pc = this.b.pc(), c = this.#canale = p.createDataChannel('oai-events'), casse = this.#uscita = this.b.altoparlante()
    suoni.uscita.getTracks().forEach(t => p.addTrack(t, suoni.uscita))
    p.ontrack = e => { if (via()) return; const f = e.streams?.[0] ?? new MediaStream([e.track]); this.#parola(); casse.srcObject = this.audioLui = f; casse.play?.()?.catch?.(() => this.avvisa({ errore: 'Il browser blocca l\'audio di Jarvis: fai un clic sulla pagina.' })); this.#forza = suoni.livello(f); this.sente(f) }
    c.onmessage = e => { if (!via()) this.#arriva(JSON.parse(e.data)) }
    const cade = () => { if (!via()) this.#fine({ errore: 'Il collegamento con Jarvis è caduto: richiamalo.' }) }
    c.onclose = cade; p.onconnectionstatechange = () => { if (['failed', 'closed'].includes(p.connectionState)) cade() }
    await p.setLocalDescription(await p.createOffer())
    if (p.iceGatheringState !== 'complete') await new Promise(ok => { const t = setTimeout(ok, 3000); p.addEventListener('icegatheringstatechange', () => { if (p.iceGatheringState === 'complete') { clearTimeout(t); ok() } }) })
    const { sdp } = await this.api('POST', 'jarvis/live', { sdp: p.localDescription.sdp, voce: this.voce(), lingua: this.lingua(), dove: this.dove, contesto: await this.contesto(), strumenti: this.funzioni.map(conRispondi) })
    if (via()) return
    await p.setRemoteDescription({ type: 'answer', sdp })
    await new Promise((ok, no) => { if (c.readyState === 'open') return ok(); const t = setTimeout(() => no(new Error('Jarvis non si collega: controlla la connessione.')), 12000); c.onopen = () => { clearTimeout(t); ok() } })
  }
  ferma() { // il microfono si spegne subito; OpenAI smette di contare quando riceve la chiusura
    if (!this.acceso) return
    this.#manda({ type: 'session.close' }); this.#fine()
  }
  #fine(perche) {
    const s = this.#secondi; this.#stacca(); this.acceso = false
    if (perche) this.avvisa(perche); else if (s) this.avvisa({ nota: `Conversazione chiusa: ${s < 60 ? `${Math.round(s)} secondi` : `${(s / 60).toFixed(1).replace('.', ',')} minuti`}` })
    this.#metti('fermo')
  }
  #stacca() {
    this.#turno++; this.#smetti?.(); const p = this.#pc, c = this.#canale; if (p) p.onconnectionstatechange = null; if (c) c.onclose = null
    this.#suoni?.micro.getTracks().forEach(t => t.stop()); this.#suoni?.chiudi(); if (this.#uscita) this.#uscita.srcObject = null
    if (p) setTimeout(() => p.close(), 300) // il messaggio di chiusura deve partire
    this.#pc = this.#canale = this.#suoni = this.#uscita = this.#smetti = this.audioLui = null; this.#forza = () => 0; this.sente(null)
    this.#chiamate.clear(); this.#ordini.clear(); this.#lavori = 0; this.#situa = ''; this.#racconta = false; this.#fila = Promise.resolve()
  }

  // una frase da dire (l'esito di un'azione): breve è la versione da leggere a voce
  di(testo, breve = testo) { this.#parola(); this.#manda({ type: 'session.commentary.append', delegation_id: null, content: breve }) }
  // qualcosa che deve sapere, senza rispondere
  nota(testo) { this.#manda({ type: 'session.instructions.append', delegation_id: null, content: testo }) }
  #dice() { const s = this.situazione(); if (s && s !== this.#situa) { this.#situa = s; this.#manda({ type: 'session.thinking.append', delegation_id: null, content: s }) } }
  #batte() {
    const ora = this.b.ora(); if (!this.#racconta || ora - this.#sentito < 5000) this.#dice() // mentre racconta non lo si distrae, a meno che qualcuno chieda
    if (!this.#mutoDa && this.#forza() > 0.03) this.#parlato = ora
    if (ora - Math.max(this.#parlato, this.#sentito) > RIPOSO && !this.#lavori) { this.#manda({ type: 'session.close' }); return this.#fine({ nota: 'Jarvis si è spento: nessuno parlava da dieci minuti.' }) }
    this.#metti(ora - this.#parlato < 700 ? 'parla' : this.#lavori > 0 ? 'pensa' : 'ascolto')
  }

  // visita guidata: il testo della tappa arriva alla voce, che lo dice. È finita quando l'ha detto tutto, non alla prima pausa; se si ferma prima, riprende da lì
  async racconta(testo) {
    if (!this.acceso || this.nome === 'collego') return false
    this.#dice(); this.#parola(); const mio = this.#turno, inizio = this.b.ora(), filo = segui(testo), di = content => this.#manda({ type: 'session.commentary.append', delegation_id: null, content })
    let chiesto = inizio, partita = false, domanda = false, prove = 0, riprese = 0; this.#detto = this.#coda = ''; this.#racconta = true; di(testo)
    try {
      for (;;) {
        await new Promise(ok => setTimeout(ok, 100)); if (mio !== this.#turno || !this.#racconta) return false
        const ora = this.b.ora(); if (this.#parlato > inizio + 150 && this.#detto) partita = true; if (this.#sentito > inizio + 300) domanda = true
        if (!partita) { if (ora - chiesto > 7000 && !this.#lavori) { if (++prove > 2) return false; chiesto = ora; di(testo) } continue }
        if (this.#lavori) { chiesto = ora; continue }
        filo.sente(this.#detto); const finito = filo.finito || (!domanda && filo.bastano(this.#detto))
        const m = mossa({ finito, muto: ora - Math.max(this.#parlato, this.#sentito, riprese ? chiesto : 0), domanda, riprese })
        if (m === 'fatto') return true
        if (m === 'riprendi') { riprese++; chiesto = ora; this.#parola(); di(`Riprendi il racconto da qui, senza ripetere ciò che hai già detto e senza premesse: ${filo.resto}`) }
      }
    } finally { this.#racconta = false }
  }
  zitto() { if (this.#racconta) { this.#racconta = false; this.#silenzio(); this.#fermata = true } }

  // mentre lavora non si sente ("certo, ora controllo"): l'audio si riapre con la risposta. Dopo un ordine resta chiuso fino alla prossima frase di chi presenta
  #silenzio() { this.#mutoDa = this.b.ora(); if (this.#uscita) this.#uscita.muted = true }
  #parola() { this.#mutoDa = 0; this.#fermata = false; if (this.#uscita) this.#uscita.muted = false }
  #arriva(m) {
    if (m.type === 'error') return this.avvisa({ errore: `OpenAI: ${m.error?.message ?? 'errore'}` })
    if (m.type === 'session.closed') { this.#secondi = m.usage?.seconds ?? this.#secondi; return this.#fine() }
    if (m.type === 'session.usage.updated') this.#secondi = m.usage?.seconds ?? this.#secondi
    else if (m.type === 'session.input_transcript.delta') this.#sente(m.delta ?? '')
    else if (m.type === 'session.output_transcript.delta') { if (this.#racconta) this.#detto += m.delta ?? '' }
    else if (m.type === 'session.delegation.created') { if (!this.#racconta || this.b.ora() - this.#sentito < 5000) this.#silenzio() }
    else if (m.type === 'response.event') this.#lavoro(m.delegation_id, m.event)
  }
  #sente(testo) {
    if (!testo.trim()) return
    const ora = this.b.ora(), pausa = ora - this.#sentito; this.#sentito = ora; this.#coda = (this.#coda + testo).slice(-60)
    if (this.#racconta && /\b(basta|fermati|ferma la visita|stop)\b/i.test(this.#coda)) this.fermaVisita()
    if (this.#mutoDa && ora - this.#mutoDa > 700 && (!this.#fermata || pausa > 1500)) this.#parola()
  }
  #lavoro(id, e) {
    if (e.type === 'response.created') { this.#lavori++; this.#chiamate.set(id, []) }
    else if (e.type === 'response.output_item.done' && e.item?.type === 'function_call') this.#chiamate.get(id)?.push({ ...e.item, delega: id })
    else if (['response.completed', 'response.incomplete', 'response.failed', 'response.cancelled'].includes(e.type)) {
      const mie = this.#chiamate.get(id) ?? []; this.#chiamate.set(id, [])
      if (e.type === 'response.failed') this.avvisa({ errore: 'Jarvis non è riuscito a finire il lavoro: riprova.' })
      if (!mie.length || e.type !== 'response.completed') { this.#lavori = Math.max(0, this.#lavori - 1); if (!this.#ordini.delete(id) && !this.#fermata) this.#parola(); return }
      const mio = this.#turno; this.#fila = this.#fila.then(() => this.#svolgi(mie, mio)).catch(x => console.error(x))
    }
  }
  async #svolgi(mie, mio) {
    let congedo = false
    for (const c of mie) {
      if (mio !== this.#turno) return
      const { esito, immagini, zitto } = c.name === CONGEDO ? (congedo = true, { esito: { ok: true }, immagini: [], zitto: true }) : await chiama(this, c.name, c.arguments)
      if (mio !== this.#turno) return
      if (zitto) this.#ordini.add(c.delega); else this.#ordini.delete(c.delega)
      this.#manda({ type: 'response.item.create', item: { type: 'function_call_output', call_id: c.call_id, output: JSON.stringify(zitto ? { ...esito, nota: 'Era solo da fare ed è fatto: non dire niente' } : esito) } })
      for (const image_url of immagini) this.#manda({ type: 'response.item.create', item: { type: 'message', role: 'user', content: [{ type: 'input_image', image_url, detail: 'high' }] } })
    }
    this.#lavori = Math.max(0, this.#lavori - 1)
    if (congedo) return void setTimeout(() => { if (mio === this.#turno) this.ferma() }, 1500)
    this.#manda({ type: 'response.create' })
  }
}
