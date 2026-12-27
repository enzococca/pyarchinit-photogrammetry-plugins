// Ciò che le voci di Jarvis (a domanda e conversazione continua) e la traduzione hanno in comune: microfono, livelli, chiamate.
export async function microfono(audio) {
  const micro = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } }).catch(() => { throw new Error('Microfono non permesso: consentilo nel browser') })
  // un fruscio impercettibile sotto la voce: certi microfoni tagliano del tutto il silenzio, e senza suono OpenAI non capisce che la domanda è finita
  const uscita = audio.createMediaStreamDestination(), soffio = audio.createBufferSource(), b = soffio.buffer = audio.createBuffer(1, audio.sampleRate * 2, audio.sampleRate), onda = b.getChannelData(0)
  for (let i = 0; i < onda.length; i++) onda[i] = (Math.random() - 0.5) * 0.003
  soffio.loop = true; soffio.connect(uscita); soffio.start(); audio.createMediaStreamSource(micro).connect(uscita)
  return { micro, uscita: uscita.stream }
}
export const livello = (audio, flusso) => { const a = audio.createAnalyser(); a.fftSize = 256; audio.createMediaStreamSource(flusso).connect(a); return a }
const campioni = new Uint8Array(128)
export function forzaDi(a) { if (!a) return 0; a.getByteTimeDomainData(campioni); let q = 0; for (const v of campioni) q += ((v - 128) / 128) ** 2; return Math.min(1, Math.sqrt(q / campioni.length) * 4) }

// Una funzione chiesta dal modello: quelle della pagina qui, le azioni con la loro conferma, il resto sul server.
// Restituisce {esito, immagini, zitto}: zitto se era solo una cosa da fare ed è riuscita, così Jarvis non la commenta
export async function chiama({ funzioni, locale, azioni, api, dopo }, nome, testo) {
  try {
    const { rispondi, ...args } = testo ? JSON.parse(testo) : {}
    if (funzioni.some(f => f.name === nome)) {
      const { immagini, zitto, ...esito } = await locale(nome, args)
      return { esito, immagini: immagini ?? [], zitto: !esito.errore && (!!zitto || (rispondi === false && !esito.nota && !immagini)) }
    }
    if (azioni && /^(act_|salva_progetto$)/.test(nome)) return { esito: await azioni(nome, args), immagini: [], zitto: false }
    const esito = await api('POST', 'jarvis/strumento', { nome, argomenti: args })
    return { esito: { ...esito, ...dopo?.(nome, args, esito) }, immagini: [], zitto: false }
  } catch (e) { return { esito: { errore: e.message }, immagini: [], zitto: false } }
}

// nella conversazione continua ogni comando dice se era solo da fare o se c'era anche una domanda
const RISPONDI = { type: 'boolean', description: 'true se la richiesta contiene una domanda o chiede di spiegare: dopo rispondi a voce. false se era soltanto un ordine: dopo resti in silenzio.' }
export const conRispondi = f => ({ ...f, parameters: { ...f.parameters, properties: { ...f.parameters.properties, rispondi: RISPONDI }, required: [...(f.parameters.required ?? []), 'rispondi'] } })
