// Screenshot e registrazione della presentazione. Il browser cattura solo dopo un clic o un tasto: chiesto a voce,
// resta in attesa di "Avvia". Senza browser: provato in test/registra.test.js
const due = n => String(n).padStart(2, '0')
const SERVE_CLIC = e => e.name === 'InvalidStateError' || /user (gesture|activation)/i.test(e.message ?? '')

async function unFotogramma(flusso) {
  const v = Object.assign(document.createElement('video'), { muted: true, srcObject: flusso })
  await v.play(); await new Promise(r => v.requestVideoFrameCallback ? v.requestVideoFrameCallback(r) : setTimeout(r, 200))
  const tela = Object.assign(document.createElement('canvas'), { width: v.videoWidth, height: v.videoHeight })
  tela.getContext('2d').drawImage(v, 0, 0)
  return new Promise(r => tela.toBlob(r, 'image/png'))
}
function mescola() {
  const audio = new AudioContext(), uscita = audio.createMediaStreamDestination()
  return { collega: f => audio.createMediaStreamSource(f).connect(uscita), flusso: uscita.stream, chiudi: () => audio.close() }
}

export class Registra {
  #attesa = null; #rec = null; #mix = null; #lui = null

  constructor({ salva, stato = () => {}, cattura = o => navigator.mediaDevices.getDisplayMedia(o), microfono = () => navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true } }),
    Registratore = globalThis.MediaRecorder, mixer = mescola, unisci = t => new MediaStream(t), fotogramma = unFotogramma, ora = () => new Date() }) {
    Object.assign(this, { salva, stato, cattura, microfono, Registratore, mixer, unisci, fotogramma, ora })
  }

  get attivo() { return !!this.#rec }
  sente(flusso) { this.#lui = flusso; if (flusso) this.#mix?.collega(flusso) } // la voce di Jarvis

  #nome(tipo) { const d = this.ora(); return `jarvis-${d.getFullYear()}${due(d.getMonth() + 1)}${due(d.getDate())}-${due(d.getHours())}${due(d.getMinutes())}${due(d.getSeconds())}.${tipo}` }
  #schermo() { return this.cattura({ video: { frameRate: 30 }, audio: false, preferCurrentTab: true }) }
  async #conClic(fare) {
    try { return await fare() } catch (e) {
      if (SERVE_CLIC(e)) { this.#attesa = fare; this.stato('attesa'); return { nota: 'Serve un clic: chi presenta deve premere «Avvia» sullo schermo.' } }
      return { errore: e.name === 'NotAllowedError' ? 'La cattura dello schermo è stata rifiutata' : `Cattura non riuscita: ${e.message}` }
    }
  }
  conferma() { const fare = this.#attesa; this.#attesa = null; this.stato(this.#rec ? 'registro' : 'fermo'); return fare ? this.#conClic(fare) : { errore: 'Niente da avviare' } }

  foto() {
    return this.#conClic(async () => {
      const f = await this.#schermo()
      try { const { file } = await this.salva(this.#nome('png'), await this.fotogramma(f)); return { salvata: file } } finally { f.getTracks().forEach(t => t.stop()) }
    })
  }

  async registra(si) {
    if (!si) return this.#ferma()
    if (this.#rec) return { nota: 'Sto già registrando' }
    return this.#conClic(async () => {
      const schermo = await this.#schermo()
      let voce = null
      try { voce = await this.microfono() } catch (e) { console.error(e) } // senza microfono resta il video
      const mix = this.#mix = this.mixer()
      if (voce) mix.collega(voce)
      if (this.#lui) mix.collega(this.#lui)
      const pezzi = [], rec = this.#rec = new this.Registratore(this.unisci([...schermo.getVideoTracks(), ...mix.flusso.getAudioTracks()]), { mimeType: 'video/webm', videoBitsPerSecond: 2_500_000 })
      let fatto
      rec.esito = new Promise(r => { fatto = r })
      rec.ondataavailable = e => { if (e.data.size) pezzi.push(e.data) }
      rec.onstop = async () => {
        this.#rec = null; this.#mix = null
        for (const f of [schermo, voce]) f?.getTracks().forEach(t => t.stop())
        mix.chiudi(); this.stato('fermo')
        const nome = this.#nome('webm'), tutto = new Blob(pezzi, { type: 'video/webm' })
        try { fatto({ salvata: (await this.salva(nome, tutto)).file }) } catch (e) { fatto({ errore: `Registrazione non salvata: ${e.message}`, nome, tutto }) }
      }
      schermo.getVideoTracks()[0].addEventListener('ended', () => { if (rec.state === 'recording') rec.stop() }) // "Interrompi condivisione" del browser
      rec.start(1000); this.stato('registro')
      return { registrazione: 'avviata' }
    })
  }
  #ferma() {
    this.#attesa = null
    const rec = this.#rec
    if (!rec) { this.stato('fermo'); return { errore: 'Non sto registrando' } }
    if (rec.state === 'recording') rec.stop()
    return rec.esito
  }
}
