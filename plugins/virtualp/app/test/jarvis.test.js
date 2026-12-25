import test from 'node:test'
import assert from 'node:assert/strict'
import { Jarvis } from '../src/jarvis.js'

const attendi = () => new Promise(r => setTimeout(r, 0))
function mondo(opzioni = {}) {
  const inviati = [], stati = [], richieste = [], mandati = [], traccia = { enabled: true, fermata: false, stop() { this.fermata = true } }
  const canale = { readyState: 'open', send: t => inviati.push(JSON.parse(t)), close() {} }
  const peer = { addTrack() {}, createDataChannel: () => canale, createOffer: async () => ({ sdp: 'OFFERTA' }), setLocalDescription: async () => {}, setRemoteDescription: async d => { peer.risposta = d.sdp }, close() { peer.chiuso = true } }
  const api = async (metodo, percorso, corpo) => {
    richieste.push([metodo, percorso, corpo])
    if (percorso === 'jarvis') return { disponibile: true, strumenti: [{ type: 'function', name: 'markers', description: 'm', parameters: {} }] }
    if (percorso === 'jarvis/segreto') { if (opzioni.senzaChiave) throw new Error('Manca la chiave'); return { segreto: 'ek_1' } }
    return { marker: 3 }
  }
  const j = new Jarvis({
    api, modello: () => 'gpt-realtime-2.1', stato: s => stati.push(s),
    funzioni: [{ type: 'function', name: 'smonta', description: 's', parameters: {} }], esegui: async (nome, args) => { mandati.push([nome, args]); return { fatto: true } },
    pc: () => peer, microfono: opzioni.microfono ?? (async () => ({ getTracks: () => [traccia], getAudioTracks: () => [traccia] })),
    offri: async (url, o) => { peer.chiamata = [url, o]; return { ok: true, text: async () => 'RISPOSTA' } }, audio: () => ({ }),
    silenzio: opzioni.silenzio,
  })
  const arriva = e => canale.onmessage({ data: JSON.stringify(e) })
  return { j, inviati, stati, richieste, mandati, traccia, canale, peer, arriva }
}
const chiamata = (call_id, name, args) => ({ type: 'function_call', call_id, name, arguments: args })

test('si collega con il segreto, dichiara le funzioni, tasto: microfono chiuso finché non premi', async () => {
  const m = mondo(); await m.j.avvia('tasto'); m.canale.onopen()
  assert.equal(m.peer.chiamata[0], 'https://api.openai.com/v1/realtime/calls')
  assert.deepEqual(m.peer.chiamata[1].headers, { Authorization: 'Bearer ek_1', 'Content-Type': 'application/sdp' })
  assert.equal(m.peer.risposta, 'RISPOSTA')
  const s = m.inviati[0]
  assert.equal(s.type, 'session.update'); assert.equal(s.session.type, 'realtime')
  assert.deepEqual(s.session.tools.map(t => t.name), ['smonta', 'markers'])
  assert.equal(s.session.audio.input.turn_detection, null); assert.equal(m.traccia.enabled, false)
  m.inviati.length = 0; m.j.premi()
  assert.equal(m.traccia.enabled, true); assert.deepEqual(m.inviati.map(e => e.type), ['input_audio_buffer.clear'])
  m.inviati.length = 0; m.j.lascia()
  assert.equal(m.traccia.enabled, false); assert.deepEqual(m.inviati.map(e => e.type), ['input_audio_buffer.commit', 'response.create'])
})

test('sempre in ascolto: il turno lo decide il modello; si può cambiare a conversazione aperta', async () => {
  const m = mondo(); await m.j.avvia('sempre'); m.canale.onopen()
  assert.equal(m.inviati[0].session.audio.input.turn_detection.type, 'semantic_vad'); assert.equal(m.traccia.enabled, true)
  m.inviati.length = 0; m.j.modo('tasto')
  assert.equal(m.inviati[0].session.audio.input.turn_detection, null); assert.equal(m.traccia.enabled, false)
})

test('le chiamate: quelle della presentazione qui, quelle del progetto al server, poi una sola risposta', async () => {
  const m = mondo(); await m.j.avvia('sempre'); m.canale.onopen(); m.inviati.length = 0
  m.arriva({ type: 'response.done', response: { output: [chiamata('a', 'smonta', '{"aperto":true}'), chiamata('b', 'markers', ''), chiamata('c', 'smonta', '{rotto')] } })
  await attendi(); await attendi()
  assert.deepEqual(m.mandati, [['smonta', { aperto: true }]])
  assert.deepEqual(m.richieste.find(r => r[1] === 'jarvis/strumento')[2], { nome: 'markers', argomenti: {} })
  const fatti = m.inviati.filter(e => e.type === 'conversation.item.create')
  assert.deepEqual(fatti.map(e => e.item.call_id), ['a', 'b', 'c'])
  assert.equal(fatti[0].item.type, 'function_call_output'); assert.match(fatti[2].item.output, /errore/)
  assert.equal(m.inviati.filter(e => e.type === 'response.create').length, 1); assert.equal(m.inviati.at(-1).type, 'response.create')
})

test('fermato mentre si collega o mentre una funzione lavora: microfono lasciato e niente più inviato', async () => {
  let dai
  const m = mondo({ microfono: () => new Promise(r => { dai = r }) })
  const p = m.j.avvia('tasto'); await attendi(); m.j.ferma()
  dai({ getTracks: () => [m.traccia], getAudioTracks: () => [m.traccia] }); await p
  assert.ok(m.traccia.fermata); assert.equal(m.peer.chiamata, undefined); assert.equal(m.stati.at(-1), 'fermo')

  const n = mondo(); await n.j.avvia('sempre'); n.canale.onopen(); n.inviati.length = 0
  n.arriva({ type: 'response.done', response: { output: [chiamata('a', 'smonta', '{}')] } }); n.j.ferma(); await attendi(); await attendi()
  assert.deepEqual(n.inviati, []); assert.ok(n.traccia.fermata); assert.ok(n.peer.chiuso)
})

test('senza chiave lo dice e si ferma; dopo il silenzio si chiude da solo', async () => {
  const m = mondo({ senzaChiave: true }); await m.j.avvia('tasto')
  assert.deepEqual(m.stati.find(s => s.errore), { errore: 'Manca la chiave' }); assert.equal(m.stati.at(-1), 'fermo'); assert.ok(m.traccia.fermata)
  const n = mondo({ silenzio: 5 }); await n.j.avvia('sempre'); n.canale.onopen(); await new Promise(r => setTimeout(r, 30))
  assert.ok(n.traccia.fermata); assert.equal(n.j.acceso, false)
})

test('un errore di OpenAI si mostra e la conversazione resta', async () => {
  const m = mondo(); await m.j.avvia('sempre'); m.canale.onopen()
  m.arriva({ type: 'error', error: { message: 'limite' } })
  assert.deepEqual(m.stati.at(-1), { errore: 'OpenAI: limite' }); assert.equal(m.j.acceso, true)
})
