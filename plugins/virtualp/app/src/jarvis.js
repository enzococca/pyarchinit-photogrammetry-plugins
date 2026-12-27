// La conversazione con OpenAI Realtime (WebRTC). Il segreto breve lo dà il server locale; le funzioni della
// presentazione girano qui, quelle del progetto sul server. Senza browser: provata in test/jarvis.test.js
import { chiama } from './jarvis-comune.js'
const CHIAMATE = 'https://api.openai.com/v1/realtime/calls'

export class Jarvis {
  #turno = 0; #risponde = false; #inSospeso = false; #parlando = false; #premutoAlle = 0; #peer = null; #canale = null; #traccia = null; #flusso = null; #orologio = null; #strumenti = []; #racconto = null; #lavora = false
  acceso = false; audioLui = null

  constructor({ api, funzioni, esegui, modello, stato, pc = () => new RTCPeerConnection(), microfono = () => navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }),
    offri = (...a) => fetch(...a), audio = () => Object.assign(new Audio(), { autoplay: true }), silenzio = 5 * 60_000, sente = () => {}, ora = () => Date.now(), azioni = null, dopo, lingua = () => 'it', contesto = async () => '', dove }) {
    Object.assign(this, { api, funzioni, locale: esegui, modello, stato, pc, microfono, offri, audio, silenzio, sente, ora, azioni, dopo, lingua, contesto, dove })
  }

  async avvia(modo) {
    if (this.acceso) return
    const mio = ++this.#turno, mollato = () => mio !== this.#turno
    this.#risponde = this.#inSospeso = this.#parlando = false
    this.acceso = true; this.come = modo; this.stato('collego')
    try {
      const flusso = await this.microfono()
      if (mollato()) return void flusso.getTracks().forEach(t => t.stop())
      this.#flusso = flusso; this.#traccia = flusso.getAudioTracks()[0]; this.#traccia.enabled = modo === 'sempre'
      const progetto = await this.api('GET', 'jarvis')
      if (mollato()) return
      this.#strumenti = progetto.strumenti ?? []
      const { segreto } = await this.api('POST', 'jarvis/segreto', { modello: this.modello(), lingua: this.lingua(), dove: this.dove, contesto: await this.contesto() })
      if (mollato()) return
      const peer = this.#peer = this.pc(), casse = this.audio()
      peer.ontrack = e => { casse.srcObject = this.audioLui = e.streams[0]; this.sente(this.audioLui) }
      peer.onconnectionstatechange = () => { if (!mollato() && peer.connectionState === 'failed') this.#cade('Collegamento con OpenAI perso') }
      peer.addTrack(this.#traccia, flusso)
      const canale = this.#canale = peer.createDataChannel('oai-events')
      canale.onopen = () => { if (mollato()) return; this.#prepara(); this.stato('ascolto'); this.#vivo() }
      canale.onmessage = e => { if (!mollato()) this.#arriva(JSON.parse(e.data), mio) }
      canale.onclose = () => { if (!mollato()) this.#cade('La conversazione si è chiusa (OpenAI la chiude dopo un’ora)') }
      const offerta = await peer.createOffer(); await peer.setLocalDescription(offerta)
      const r = await this.offri(CHIAMATE, { method: 'POST', body: offerta.sdp, headers: { Authorization: `Bearer ${segreto}`, 'Content-Type': 'application/sdp' } })
      if (!r.ok) throw new Error(`OpenAI non apre la conversazione (${r.status})`)
      const sdp = await r.text()
      if (!mollato()) await peer.setRemoteDescription({ type: 'answer', sdp })
    } catch (e) {
      if (!mollato()) this.#cade(e.name === 'NotAllowedError' ? 'Microfono non permesso: consentilo nel browser' : e instanceof TypeError ? 'OpenAI non si raggiunge: controlla la rete' : e.message)
    }
  }

  ferma() {
    this.#turno++; clearTimeout(this.#orologio); this.#chiudiRacconto(false); this.#lavora = false
    this.#flusso?.getTracks().forEach(t => t.stop())
    this.#canale?.close(); this.#peer?.close()
    this.#flusso = this.#traccia = this.#canale = this.#peer = this.audioLui = null
    this.sente(null)
    if (this.acceso) { this.acceso = false; this.stato('fermo') }
  }

  modo(come) { this.come = come; if (this.#traccia) this.#traccia.enabled = come === 'sempre'; if (this.#canale?.readyState === 'open') this.#prepara() }
  premi() {
    if (this.come !== 'tasto' || !this.#traccia || this.#traccia.enabled || this.#canale?.readyState !== 'open') return
    if (this.#risponde) this.#manda({ type: 'response.cancel' }) // chi presenta parla sopra: Jarvis si ferma
    if (this.#parlando) this.#manda({ type: 'output_audio_buffer.clear' })
    this.#chiudiRacconto('interrotto'); this.#inSospeso = this.#parlando = false; this.#premutoAlle = this.ora()
    this.#manda({ type: 'input_audio_buffer.clear' }); this.#traccia.enabled = true; this.#vivo(); this.stato('ti ascolto')
  }
  lascia() {
    if (this.come !== 'tasto' || !this.#traccia?.enabled) return
    this.#traccia.enabled = false; this.#vivo()
    if (this.ora() - this.#premutoAlle < 250) { this.#manda({ type: 'input_audio_buffer.clear' }); return this.stato('ascolto') } // un tocco: nessuna domanda
    this.#manda({ type: 'input_audio_buffer.commit' }); this.stato('pensa'); this.#rispondi()
  }
  // una frase scritta da chi presenta (o dal programma), a cui rispondere a voce
  di(testo) { this.#manda({ type: 'conversation.item.create', item: { type: 'message', role: 'user', content: [{ type: 'input_text', text: testo }] } }); this.#rispondi() }

  // qualcosa che deve sapere, senza rispondere
  nota(testo) { this.#manda({ type: 'conversation.item.create', item: { type: 'message', role: 'system', content: [{ type: 'input_text', text: testo }] } }) }

  // visita guidata: una tappa alla volta, col microfono chiuso. true: detta tutta; 'interrotto': qualcuno ha premuto per parlare; false: caduta
  get libero() { return this.acceso && !this.#risponde && !this.#inSospeso && !this.#parlando && !this.#lavora && !(this.come === 'tasto' && this.#traccia?.enabled) }
  racconta(testo, lingua) {
    if (this.#canale?.readyState !== 'open') return Promise.resolve(false)
    this.#traccia.enabled = false; this.#risponde = true; this.stato('pensa'); this.#vivo()
    return new Promise(ok => { this.#racconto = ok; this.#manda({ type: 'response.create', response: { tool_choice: 'none', instructions: `Sei la guida di una visita dal vivo. Di' al pubblico questo testo, in ${lingua}, quasi parola per parola, con tono caldo e naturale, senza premesse, saluti o domande finali:\n\n${testo}` } }) })
  }
  zitto() { if (!this.#racconto) return; if (this.#risponde) this.#manda({ type: 'response.cancel' }); this.#manda({ type: 'output_audio_buffer.clear' }); this.#risponde = this.#parlando = false; this.#chiudiRacconto(false); this.stato('ascolto') }
  finito() { if (this.come === 'sempre' && this.#traccia) this.#traccia.enabled = true }
  #chiudiRacconto(v) { const r = this.#racconto; this.#racconto = null; r?.(v) }

  // OpenAI tiene una risposta per volta: se ce n'è una, la nuova parte quando quella è chiusa
  #rispondi() {
    if (this.come === 'tasto' && this.#traccia?.enabled) return // sta ancora parlando: ci pensa lascia()
    if (this.#risponde) { this.#inSospeso = true; return }
    this.#risponde = true; this.#manda({ type: 'response.create' })
  }
  #cade(perche) { this.stato({ errore: perche }); this.ferma() }
  #manda(e) { if (this.#canale?.readyState === 'open') this.#canale.send(JSON.stringify(e)) }
  #vivo() { clearTimeout(this.#orologio); this.#orologio = setTimeout(() => this.ferma(), this.silenzio); this.#orologio.unref?.() }
  #prepara() {
    this.#manda({ type: 'session.update', session: { type: 'realtime', tools: this.#dichiarate(), tool_choice: 'auto',
      audio: { input: { noise_reduction: { type: 'far_field' }, // soglia alta: un colpo o il brusio della sala non interrompono
        turn_detection: this.come === 'sempre' ? { type: 'server_vad', threshold: 0.85, prefix_padding_ms: 300, silence_duration_ms: 700, interrupt_response: true } : null } } } })
  }
  #dichiarate() { // un nome che OpenAI rifiuta farebbe cadere tutta la dichiarazione
    const nomi = new Set(this.funzioni.map(f => f.name))
    return [...this.funzioni, ...this.#strumenti.filter(f => /^[\w-]{1,64}$/.test(f.name) && !nomi.has(f.name) && nomi.add(f.name))]
  }
  async #arriva(e, mio) {
    if (e.type === 'error') {
      this.#risponde = this.#inSospeso = false; this.stato('ascolto'); if (!this.#parlando) this.#chiudiRacconto(false)
      return this.stato({ errore: `OpenAI: ${e.error?.message ?? 'errore'}` })
    }
    if (e.type === 'response.created') { this.#risponde = true; return }
    if (e.type === 'input_audio_buffer.speech_started') { this.#vivo(); return this.stato('ti ascolto') }
    if (e.type === 'output_audio_buffer.started') { this.#vivo(); this.#parlando = true; return this.stato('parla') }
    if (e.type === 'output_audio_buffer.stopped' || e.type === 'output_audio_buffer.cleared') { this.#vivo(); this.#parlando = false; this.stato('ascolto'); return this.#chiudiRacconto(true) }
    if (e.type !== 'response.done') return
    this.#vivo(); this.#risponde = false
    const interrotta = e.response?.status === 'cancelled' // interrotta: non si eseguono i suoi comandi
    const chiamate = interrotta ? [] : (e.response?.output ?? []).filter(o => o.type === 'function_call')
    if (this.#inSospeso) { this.#inSospeso = false; this.#rispondi() }
    if (!chiamate.length) {
      if (this.#racconto && !this.#parlando) { if (e.response?.status === 'completed') setTimeout(() => { if (!this.#parlando) this.#chiudiRacconto(true) }, 2500); else this.#chiudiRacconto(false) } // non ha parlato
      return
    }
    this.stato('pensa'); this.#lavora = true
    const esiti = []
    for (const c of chiamate) { // in ordine: "mostra" e poi "smonta" non si accavallano
      esiti.push([c.call_id, await chiama(this, c.name, c.arguments)])
      if (mio !== this.#turno) return
    }
    this.#lavora = false
    for (const [call_id, { esito }] of esiti) this.#manda({ type: 'conversation.item.create', item: { type: 'function_call_output', call_id, output: JSON.stringify(esito) } })
    for (const image_url of esiti.flatMap(([, r]) => r.immagini)) this.#manda({ type: 'conversation.item.create', item: { type: 'message', role: 'user', content: [{ type: 'input_image', image_url }] } })
    if (esiti.every(([, r]) => r.zitto)) return this.stato('ascolto') // era solo da fare
    this.#rispondi()
  }
}
