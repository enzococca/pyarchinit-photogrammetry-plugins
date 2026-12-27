// Traduzione dal vivo di chi presenta, per il pubblico straniero: sottotitoli e, se si vuole, voce.
import { api } from './archivio.js'
import { microfono } from './jarvis-comune.js'

const RIPOSO = 10 * 60000 // costa al minuto: se nessuno parla per dieci minuti si spegne
// taci(): true mentre parla Jarvis, che non va tradotto
export async function creaTraduzione({ lingua, conVoce, dove, taci, avviso, spenta }) {
  const audio = new AudioContext(), altoparlante = new Audio(), p = new RTCPeerConnection(), c = p.createDataChannel('oai-events'); audio.resume().catch(() => {})
  let righe = '', ultimo = performance.now(), finita = false, micro, orologio; altoparlante.autoplay = true; altoparlante.muted = !conVoce
  function chiudi(perche) {
    if (finita) return; finita = true; clearInterval(orologio); if (c.readyState === 'open') c.send(JSON.stringify({ type: 'session.close' }))
    micro?.getTracks().forEach(t => t.stop()); setTimeout(() => p.close(), 500); audio.close(); dove.replaceChildren(); dove.hidden = true; spenta(); if (perche) avviso(perche)
  }
  try {
    const m = await microfono(audio); micro = m.micro; m.uscita.getTracks().forEach(t => p.addTrack(t, m.uscita))
    p.ontrack = e => { altoparlante.srcObject = new MediaStream([e.track]); altoparlante.play().catch(() => {}) }
    c.onmessage = e => {
      const d = JSON.parse(e.data)
      if (d.type === 'error') console.error('Traduzione', d.error?.code, d.error?.message)
      if (d.type === 'session.output_transcript.delta' && d.delta) { if (performance.now() - ultimo > 5000) righe = ''; ultimo = performance.now(); righe += d.delta; scrivi() }
    }
    const cade = () => chiudi('La traduzione si è scollegata: richiedila.'); c.onclose = cade; p.onconnectionstatechange = () => { if (['failed', 'closed'].includes(p.connectionState)) cade() }
    await p.setLocalDescription(await p.createOffer())
    if (p.iceGatheringState !== 'complete') await new Promise(ok => { const t = setTimeout(ok, 3000); p.addEventListener('icegatheringstatechange', () => { if (p.iceGatheringState === 'complete') { clearTimeout(t); ok() } }) })
    const d = await api('POST', 'jarvis/traduci', { sdp: p.localDescription.sdp, lingua }); if (finita) return null
    await p.setRemoteDescription({ type: 'answer', sdp: d.sdp }); dove.hidden = false; dove.lang = lingua
  } catch (e) { chiudi(); throw e }
  function scrivi() { // le ultime due righe, come al cinema: si taglia a inizio frase o parola
    if (righe.length > 170) { const t = righe.slice(-150), f = t.search(/[.!?。？！]\s*\S/); righe = f >= 0 && f < 90 ? t.slice(f + 1).trimStart() : t.slice(t.indexOf(' ') + 1) }
    dove.replaceChildren(Object.assign(document.createElement('span'), { textContent: righe.trim(), dir: 'auto' }))
  }
  orologio = setInterval(() => {
    const zitto = taci(); micro.getTracks().forEach(t => { t.enabled = !zitto }); const fermo = performance.now() - ultimo
    if (fermo > 7000 && dove.firstChild) { righe = ''; dove.replaceChildren() }
    if (fermo > RIPOSO) chiudi('Traduzione spenta: nessuno parlava da dieci minuti.')
  }, 150)
  return { chiudi, lingua }
}
