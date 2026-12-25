// La conversazione con OpenAI Realtime (WebRTC). Il segreto breve lo dà il server locale; le funzioni della
// presentazione girano qui, quelle del progetto sul server. Senza browser: provata in test/jarvis.test.js
const CHIAMATE = 'https://api.openai.com/v1/realtime/calls'

export class Jarvis {
  #turno = 0; #peer = null; #canale = null; #traccia = null; #flusso = null; #orologio = null; #strumenti = []
  acceso = false; audioLui = null

  constructor({ api, funzioni, esegui, modello, stato, pc = () => new RTCPeerConnection(), microfono = () => navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }),
    offri = (...a) => fetch(...a), audio = () => Object.assign(new Audio(), { autoplay: true }), silenzio = 5 * 60_000, sente = () => {} }) {
    Object.assign(this, { api, funzioni, locale: esegui, modello, stato, pc, microfono, offri, audio, silenzio, sente })
  }

  async avvia(modo) {
    if (this.acceso) return
    const mio = ++this.#turno, mollato = () => mio !== this.#turno
    this.acceso = true; this.come = modo; this.stato('collego')
    try {
      const flusso = await this.microfono()
      if (mollato()) return void flusso.getTracks().forEach(t => t.stop())
      this.#flusso = flusso; this.#traccia = flusso.getAudioTracks()[0]; this.#traccia.enabled = modo === 'sempre'
      const progetto = await this.api('GET', 'jarvis')
      if (mollato()) return
      this.#strumenti = progetto.strumenti ?? []
      const { segreto } = await this.api('POST', 'jarvis/segreto', { modello: this.modello() })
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
      if (!mollato()) this.#cade(e.name === 'NotAllowedError' ? 'Microfono non permesso: consentilo nel browser' : e.message)
    }
  }

  ferma() {
    this.#turno++; clearTimeout(this.#orologio)
    this.#flusso?.getTracks().forEach(t => t.stop())
    this.#canale?.close(); this.#peer?.close()
    this.#flusso = this.#traccia = this.#canale = this.#peer = this.audioLui = null
    this.sente(null)
    if (this.acceso) { this.acceso = false; this.stato('fermo') }
  }

  modo(come) { this.come = come; if (this.#traccia) this.#traccia.enabled = come === 'sempre'; if (this.#canale?.readyState === 'open') this.#prepara() }
  premi() {
    if (this.come !== 'tasto' || !this.#traccia || this.#traccia.enabled || this.#canale?.readyState !== 'open') return
    this.#manda({ type: 'input_audio_buffer.clear' }); this.#traccia.enabled = true; this.#vivo(); this.stato('ti ascolto')
  }
  lascia() {
    if (this.come !== 'tasto' || !this.#traccia?.enabled) return
    this.#traccia.enabled = false; this.#manda({ type: 'input_audio_buffer.commit' }); this.#manda({ type: 'response.create' }); this.#vivo(); this.stato('pensa')
  }
  // una frase scritta da chi presenta (o dal programma), a cui rispondere a voce
  di(testo) { this.#manda({ type: 'conversation.item.create', item: { type: 'message', role: 'user', content: [{ type: 'input_text', text: testo }] } }); this.#manda({ type: 'response.create' }) }

  #cade(perche) { this.stato({ errore: perche }); this.ferma() }
  #manda(e) { if (this.#canale?.readyState === 'open') this.#canale.send(JSON.stringify(e)) }
  #vivo() { clearTimeout(this.#orologio); this.#orologio = setTimeout(() => this.ferma(), this.silenzio); this.#orologio.unref?.() }
  #prepara() {
    this.#manda({ type: 'session.update', session: { type: 'realtime', tools: [...this.funzioni, ...this.#strumenti], tool_choice: 'auto',
      audio: { input: { turn_detection: this.come === 'sempre' ? { type: 'semantic_vad', interrupt_response: true } : null } } } })
  }
  async #arriva(e, mio) {
    if (e.type === 'error') return this.stato({ errore: `OpenAI: ${e.error?.message ?? 'errore'}` })
    if (e.type === 'input_audio_buffer.speech_started') { this.#vivo(); return this.stato('ti ascolto') }
    if (e.type === 'output_audio_buffer.started') { this.#vivo(); return this.stato('parla') }
    if (e.type === 'output_audio_buffer.stopped') { this.#vivo(); return this.stato('ascolto') }
    if (e.type !== 'response.done') return
    this.#vivo()
    const chiamate = (e.response?.output ?? []).filter(o => o.type === 'function_call')
    if (!chiamate.length) return
    this.stato('pensa')
    const esiti = []
    for (const c of chiamate) { // in ordine: "mostra" e poi "smonta" non si accavallano
      esiti.push([c.call_id, await this.#chiama(c)])
      if (mio !== this.#turno) return
    }
    for (const [call_id, esito] of esiti) this.#manda({ type: 'conversation.item.create', item: { type: 'function_call_output', call_id, output: JSON.stringify(esito) } })
    this.#manda({ type: 'response.create' })
  }
  async #chiama({ name, arguments: testo }) {
    try {
      const args = testo ? JSON.parse(testo) : {}
      if (this.funzioni.some(f => f.name === name)) return await this.locale(name, args)
      return await this.api('POST', 'jarvis/strumento', { nome: name, argomenti: args })
    } catch (e) { return { errore: e.message } }
  }
}
