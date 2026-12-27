import test from 'node:test'
import assert from 'node:assert/strict'
import { Jarvis } from '../src/jarvis.js'

const attendi = () => new Promise(r => setTimeout(r, 0))
function mondo(opzioni = {}) {
  const inviati = [], stati = [], richieste = [], mandati = [], traccia = { enabled: true, fermata: false, stop() { this.fermata = true } }
  const canale = { readyState: 'open', send: t => inviati.push(JSON.parse(t)), close() {} }
  const peer = { addTrack() {}, createDataChannel: () => canale, createOffer: async () => ({ sdp: 'OFFERTA' }), setLocalDescription: async () => {}, setRemoteDescription: async d => { peer.risposta = d.sdp }, close() { peer.chiuso = true } }
  const orologio = { t: 0 }
  const api = async (metodo, percorso, corpo) => {
    richieste.push([metodo, percorso, corpo])
    if (percorso === 'jarvis') return { disponibile: true, strumenti: opzioni.strumenti ?? [{ type: 'function', name: 'markers', description: 'm', parameters: {} }] }
    if (percorso === 'jarvis/segreto') { if (opzioni.senzaChiave) throw new Error('Manca la chiave'); return { segreto: 'ek_1' } }
    return { marker: 3 }
  }
  const j = new Jarvis({
    api, modello: () => 'gpt-realtime-2.1', stato: s => stati.push(s),
    funzioni: [{ type: 'function', name: 'smonta', description: 's', parameters: {} }], esegui: async (nome, args) => { mandati.push([nome, args]); return { fatto: true } },
    pc: () => peer, microfono: opzioni.microfono ?? (async () => ({ getTracks: () => [traccia], getAudioTracks: () => [traccia] })),
    offri: opzioni.offri ?? (async (url, o) => { peer.chiamata = [url, o]; return { ok: true, text: async () => 'RISPOSTA' } }), audio: () => ({ }),
    silenzio: opzioni.silenzio, ora: () => orologio.t, azioni: opzioni.azioni,
  })
  const arriva = e => canale.onmessage({ data: JSON.stringify(e) })
  return { j, inviati, stati, richieste, mandati, traccia, canale, peer, arriva, orologio }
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
  m.inviati.length = 0; m.orologio.t = 900; m.j.lascia()
  assert.equal(m.traccia.enabled, false); assert.deepEqual(m.inviati.map(e => e.type), ['input_audio_buffer.commit', 'response.create'])
})

test('sempre in ascolto: il turno lo decide il modello; si può cambiare a conversazione aperta', async () => {
  const m = mondo(); await m.j.avvia('sempre'); m.canale.onopen()
  assert.equal(m.inviati[0].session.audio.input.turn_detection.type, 'server_vad'); assert.equal(m.traccia.enabled, true)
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

const tipi = m => m.inviati.map(e => e.type)

test('parlare sopra Jarvis: lo interrompe, e la risposta nuova parte quando quella vecchia è chiusa', async () => {
  const m = mondo(); await m.j.avvia('tasto'); m.canale.onopen()
  m.arriva({ type: 'response.created' }); m.arriva({ type: 'output_audio_buffer.started' }); m.inviati.length = 0
  m.j.premi()
  assert.deepEqual(tipi(m), ['response.cancel', 'output_audio_buffer.clear', 'input_audio_buffer.clear'])
  m.inviati.length = 0; m.orologio.t = 900; m.j.lascia()
  assert.deepEqual(tipi(m), ['input_audio_buffer.commit'])
  m.arriva({ type: 'response.done', response: { status: 'cancelled', output: [chiamata('x', 'smonta', '{}')] } }); await attendi()
  assert.deepEqual(tipi(m), ['input_audio_buffer.commit', 'response.create']); assert.deepEqual(m.mandati, [])
})

test('l’esito di una funzione non si perde se intanto è partita un’altra risposta', async () => {
  const m = mondo(); await m.j.avvia('sempre'); m.canale.onopen(); m.inviati.length = 0
  m.arriva({ type: 'response.done', response: { output: [chiamata('a', 'smonta', '{}')] } })
  m.arriva({ type: 'response.created' }); await attendi(); await attendi()
  assert.deepEqual(tipi(m), ['conversation.item.create'])
  m.arriva({ type: 'response.done', response: { output: [] } })
  assert.deepEqual(tipi(m), ['conversation.item.create', 'response.create'])
})

test('un tocco breve sul tasto non manda una domanda vuota', async () => {
  const m = mondo(); await m.j.avvia('tasto'); m.canale.onopen(); m.inviati.length = 0
  m.j.premi(); m.orologio.t = 80; m.j.lascia()
  assert.deepEqual(tipi(m), ['input_audio_buffer.clear', 'input_audio_buffer.clear']); assert.equal(m.stati.at(-1), 'ascolto')
})

test('uno strumento con un nome che OpenAI non accetta, o già usato, non entra nella dichiarazione', async () => {
  const brutti = ['smonta', 'con spazio', 'a'.repeat(65), 'punto.it', 'markers'].map(name => ({ type: 'function', name, description: 'x', parameters: {} }))
  const m = mondo({ strumenti: [{ type: 'function', name: 'markers', description: 'm', parameters: {} }, ...brutti] })
  await m.j.avvia('tasto'); m.canale.onopen()
  assert.deepEqual(m.inviati[0].session.tools.map(t => t.name), ['smonta', 'markers'])
})

test('rete assente nell’aprire la chiamata: lo dice in italiano; dopo un errore torna in ascolto', async () => {
  const m = mondo({ offri: async () => { throw new TypeError('Failed to fetch') } }); await m.j.avvia('tasto')
  assert.match(m.stati.find(s => s.errore).errore, /non si raggiunge/)
  const n = mondo(); await n.j.avvia('sempre'); n.canale.onopen()
  n.arriva({ type: 'error', error: { message: 'x' } })
  assert.equal(n.stati.at(-2), 'ascolto'); assert.equal(n.stati.at(-1).errore, 'OpenAI: x')
})

test('una funzione che finisce mentre tieni premuto non fa partire la risposta', async () => {
  const m = mondo(); await m.j.avvia('tasto'); m.canale.onopen(); m.inviati.length = 0
  m.arriva({ type: 'response.done', response: { output: [chiamata('a', 'smonta', '{}')] } }); m.j.premi(); await attendi(); await attendi()
  assert.ok(!tipi(m).includes('response.create'))
  m.orologio.t = 900; m.j.lascia(); assert.equal(tipi(m).filter(t => t === 'response.create').length, 1)
})

test('le azioni passano da Azioni, non dagli strumenti di lettura', async () => {
  const fatte = []
  const m = mondo({ azioni: async (n, a) => { fatte.push([n, a]); return { in_attesa: 'x' } } })
  await m.j.avvia('sempre'); m.canale.onopen()
  m.arriva({ type: 'response.done', response: { output: [chiamata('a', 'act_build', '{"product":"dem"}'), chiamata('b', 'salva_progetto', '')] } }); await attendi(); await attendi()
  assert.deepEqual(fatte, [['act_build', { product: 'dem' }], ['salva_progetto', {}]])
  assert.ok(!m.richieste.some(r => r[1] === 'jarvis/strumento'))
})

test('il rumore non interrompe: riduzione del rumore e soglia alta; la lingua scelta va al server', async () => {
  const m = mondo(); m.j.lingua = () => 'en'; await m.j.avvia('sempre'); m.canale.onopen()
  const input = m.inviati[0].session.audio.input
  assert.deepEqual(input.noise_reduction, { type: 'far_field' })
  assert.equal(input.turn_detection.type, 'server_vad'); assert.ok(input.turn_detection.threshold >= 0.8)
  assert.deepEqual(m.richieste.find(r => r[1] === 'jarvis/segreto')[2], { modello: 'gpt-realtime-2.1', lingua: 'en', dove: undefined, contesto: '' })
})

test('la visita: una tappa col microfono chiuso, finita quando si è sentita tutta', async () => {
  const m = mondo(); await m.j.avvia('sempre'); m.canale.onopen(); m.inviati.length = 0; assert.ok(m.j.libero)
  const p = m.j.racconta('La torre.', 'inglese'); assert.equal(m.traccia.enabled, false); assert.match(m.inviati[0].response.instructions, /in inglese[\s\S]*La torre\./); assert.equal(m.j.libero, false)
  m.arriva({ type: 'response.created' }); m.arriva({ type: 'output_audio_buffer.started' }); m.arriva({ type: 'response.done', response: { status: 'completed', output: [{ type: 'message' }] } }); m.arriva({ type: 'output_audio_buffer.stopped' })
  assert.equal(await p, true); m.j.finito(); assert.equal(m.traccia.enabled, true)
  const q = m.j.racconta('Altro.', 'inglese'); m.j.zitto(); assert.equal(await q, false); const r = m.j.racconta('Ancora.', 'inglese'); m.j.ferma(); assert.equal(await r, false)
})
test('chi preme per parlare interrompe il racconto', async () => {
  const m = mondo(); await m.j.avvia('tasto'); m.canale.onopen(); const p = m.j.racconta('La torre.', 'italiano'); m.arriva({ type: 'response.created' }); m.j.premi(); assert.equal(await p, 'interrotto'); assert.equal(m.j.libero, false)
})
