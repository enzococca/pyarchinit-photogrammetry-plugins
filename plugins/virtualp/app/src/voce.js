// Riconoscimento vocale italiano sul computer (Vosk): l'audio non esce da qui.
import { CHIAVE, capisci, pulita } from './comandi-voce.js'
import { FERMA, fermaLettura } from './lettura.js'

const NODO = `registerProcessor('orecchio', class extends AudioWorkletProcessor {
  constructor() { super(); this.b = new Float32Array(2048); this.n = 0 }
  process([i]) { const c = i[0]; if (c) for (const v of c) { this.b[this.n++] = v; if (this.n === 2048) { this.port.postMessage(this.b); this.b = new Float32Array(2048); this.n = 0 } } return true }
})`

export async function ascolta({ modo, esegui, dillo, leggendo = () => false }) {
  const flusso = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
  const { createModel } = await import('vosk-browser')
  const modello = await createModel(new URL('models/voce-it.tar.gz', document.baseURI).href)
  modello.setLogLevel(-1)
  const audio = new AudioContext(), url = URL.createObjectURL(new Blob([NODO], { type: 'text/javascript' }))
  await audio.audioWorklet.addModule(url); URL.revokeObjectURL(url)
  const nodo = new AudioWorkletNode(audio, 'orecchio', { numberOfOutputs: 0 })
  audio.createMediaStreamSource(flusso).connect(nodo)
  const sveglia = () => audio.state === 'suspended' && audio.resume()
  sveglia(); addEventListener('pointerdown', sveglia); addEventListener('keydown', sveglia)

  let frasi = new Map(), orecchio = null, acceso = true, sospeso = false, parziale = ''
  let rumore = 0.004, zitto = 0, parlato = 0 // rumore di fondo stimato, ms di silenzio, ms di voce
  nodo.port.onmessage = e => {
    if (!acceso || sospeso || !orecchio) return
    const ms = (e.data.length / audio.sampleRate) * 1000
    let q = 0; for (const v of e.data) q += v * v
    const forza = Math.sqrt(q / e.data.length)
    if (forza > Math.max(0.006, rumore * 3)) { parlato += ms; zitto = 0 } else { zitto += ms }
    rumore += (forza - rumore) * (forza < rumore ? 0.2 : 0.004)
    orecchio.acceptWaveformFloat(e.data, audio.sampleRate)
    // si decide quando chi parla ha finito, non a metà frase; però senza la lunga attesa del motore
    if (zitto > 420 && parlato > 150) { parlato = 0; if (modo === 'diretto' || parziale.includes(CHIAVE)) orecchio.retrieveFinalResult() }
  }

  const finale = ({ text, result = [] }) => {
    parziale = ''
    if (sospeso) return
    // mentre legge, il microfono sente anche la lettura: valgono solo lo stop e i comandi con la parola chiave
    if (text && leggendo()) {
      if (fermaLettura(text)) { esegui(['leggi', false]); return dillo('Smetto di leggere', 1800) }
      if (!pulita(text).split(' ').includes(CHIAVE)) return
    }
    const c = text && capisci(text, frasi, modo); if (!c) return
    // sicurezza delle parole del comando: quelle dopo l'ultimo "computer"
    const da = result.map(p => p.word).lastIndexOf(CHIAVE), parole = result.slice(da + 1).filter(p => p.word !== '[unk]')
    const certa = parole.length ? parole.reduce((s, p) => s + p.conf, 0) / parole.length : 1
    if (import.meta.env.DEV) console.debug('voce', text, parole.map(p => p.conf.toFixed(2)).join(' '))
    if (!c.azione || certa < 0.65) { if (da >= 0 && result.length - da < 6) dillo(text === CHIAVE ? 'Dimmi' : 'Non ho capito', 1800); return }
    const esito = esegui(c.azione); dillo(typeof esito === 'string' ? esito : c.frase[0].toUpperCase() + c.frase.slice(1), 1800)
  }

  return {
    impara(nuove) { // a ogni scena cambiano le frasi possibili
      frasi = nuove; parziale = ''
      const lista = [CHIAVE, '[unk]', ...(frasi.has('smetti di leggere') ? FERMA : []), ...[...frasi.keys()].flatMap(f => (modo === 'diretto' ? [f, `${CHIAVE} ${f}`] : [`${CHIAVE} ${f}`]))]
      const vecchio = orecchio, nuovo = new modello.KaldiRecognizer(audio.sampleRate, JSON.stringify(lista))
      nuovo.setWords(true)
      nuovo.on('result', m => nuovo === orecchio && finale(m.result))
      nuovo.on('partialresult', m => { if (nuovo === orecchio) parziale = m.result.partial })
      orecchio = nuovo; vecchio?.remove()
    },
    sospendi(si) { sospeso = si; parziale = ''; zitto = parlato = 0; if (si) orecchio?.reset?.() }, // parla Jarvis: le frasi non valgono
    alterna() { acceso = !acceso; flusso.getTracks().forEach(t => { t.enabled = acceso }); return acceso },
  }
}
