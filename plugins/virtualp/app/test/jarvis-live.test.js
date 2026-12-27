import test from 'node:test'
import assert from 'node:assert/strict'
import { JarvisLive } from '../src/jarvis-live.js'
import { chiama, conRispondi } from '../src/jarvis-comune.js'

const attendi = (ms = 0) => new Promise(r => setTimeout(r, ms))
function mondo(opzioni = {}) { // browser, OpenAI e orologio finti
  const inviati = [], stati = [], richieste = [], fatte = [], traccia = { fermata: false, stop() { this.fermata = true } }, orologio = { t: 1000 }, casse = { muted: false }, forza = { v: 0 }
  const canale = { readyState: 'open', send: t => inviati.push(JSON.parse(t)) }
  const peer = { iceGatheringState: 'complete', localDescription: { sdp: 'v=0 offerta' }, addTrack() {}, createDataChannel: () => canale, createOffer: async () => ({}), setLocalDescription: async () => {}, setRemoteDescription: async d => { peer.risposta = d.sdp; peer.ontrack({ streams: [{}] }) }, close() { peer.chiuso = true } }
  let batte = () => {}
  const j = new JarvisLive({
    api: async (metodo, percorso, corpo) => { richieste.push([percorso, corpo]); if (percorso === 'jarvis/live') { if (opzioni.senzaChiave) throw new Error('Manca la chiave'); return { sdp: 'v=0 risposta' } } return { us: 3 } },
    funzioni: [{ type: 'function', name: 'smonta', description: 's', parameters: { type: 'object', properties: {}, required: [] } }], esegui: async (n, a) => { fatte.push([n, a]); return opzioni.esito ?? { fatto: true } },
    stato: s => stati.push(s), situazione: () => 'Scena 1', contesto: async () => 'La torre', voce: () => 'lino', lingua: () => 'en', azioni: opzioni.azioni, fermaVisita: () => { fatte.push('ferma visita') },
    browser: { pc: () => peer, altoparlante: () => casse, ora: () => orologio.t, battito: fn => { batte = fn; return () => { batte = () => {} } }, suoni: async () => ({ micro: { getTracks: () => [traccia] }, uscita: { getTracks: () => [traccia] }, livello: () => () => forza.v, chiudi() {} }) },
  })
  const arriva = m => canale.onmessage({ data: JSON.stringify(m) }), lavoro = (id, ...eventi) => eventi.forEach(event => arriva({ type: 'response.event', delegation_id: id, event }))
  const chiede = (id, name, args) => lavoro(id, { type: 'response.created' }, { type: 'response.output_item.done', item: { type: 'function_call', call_id: `c${id}`, name, arguments: JSON.stringify(args) } }, { type: 'response.completed' })
  return { j, inviati, stati, richieste, fatte, traccia, canale, peer, casse, orologio, forza, arriva, lavoro, chiede, batti: () => batte(), tipi: () => inviati.map(m => m.type) }
}

test('si collega dal server del plugin, con contesto, lingua, voce e funzioni', async () => {
  const m = mondo(); await m.j.avvia()
  const [percorso, corpo] = m.richieste[0]; assert.equal(percorso, 'jarvis/live'); assert.equal(m.peer.risposta, 'v=0 risposta')
  assert.deepEqual([corpo.sdp, corpo.voce, corpo.lingua, corpo.contesto, corpo.dove], ['v=0 offerta', 'lino', 'en', 'La torre', 'presentazione'])
  assert.deepEqual(corpo.strumenti[0].parameters.required, ['rispondi']); assert.deepEqual(m.stati, ['collego', 'ascolto']); assert.ok(m.j.acceso && m.j.libero)
})
test('senza chiave lo dice, lascia il microfono e resta spento', async () => {
  const m = mondo({ senzaChiave: true }); await m.j.avvia(); assert.deepEqual(m.stati.at(-2), { errore: 'Manca la chiave' }); assert.equal(m.stati.at(-1), 'fermo'); assert.ok(m.traccia.fermata); assert.equal(m.j.acceso, false)
})
test('un ordine si esegue in silenzio; una domanda riapre la voce', async () => {
  const m = mondo(); await m.j.avvia(); m.arriva({ type: 'session.delegation.created' }); assert.equal(m.casse.muted, true)
  m.chiede('a', 'smonta', { rispondi: false }); await attendi(5)
  assert.deepEqual(m.fatte, [['smonta', {}]]); assert.match(m.inviati.find(e => e.item?.type === 'function_call_output').item.output, /non dire niente/); assert.equal(m.tipi().at(-1), 'response.create')
  m.lavoro('a', { type: 'response.created' }, { type: 'response.completed' }); assert.equal(m.casse.muted, true)
  m.arriva({ type: 'session.delegation.created' }); m.chiede('b', 'interroga_scavo', { scheda: 'us' }); await attendi(5); assert.deepEqual(m.richieste.at(-1), ['jarvis/strumento', { nome: 'interroga_scavo', argomenti: { scheda: 'us' } }])
  m.lavoro('b', { type: 'response.created' }, { type: 'response.completed' }); assert.equal(m.casse.muted, false); assert.ok(m.j.libero)
})
test('le azioni sul progetto passano dalla loro conferma', async () => {
  const chieste = [], m = mondo({ azioni: async (n, a) => { chieste.push([n, a]); return { in_attesa: 'conferma' } } }); await m.j.avvia(); m.chiede('a', 'act_build', { product: 'dem' }); await attendi(5)
  assert.deepEqual(chieste, [['act_build', { product: 'dem' }]]); assert.ok(!m.richieste.some(r => r[0] === 'jarvis/strumento')); assert.match(m.inviati.find(e => e.item).item.output, /in_attesa/)
})
test('fermato mentre lavora: chiude, spegne il microfono e non manda più niente', async () => {
  const m = mondo(); await m.j.avvia(); m.chiede('a', 'smonta', {}); m.j.ferma(); assert.equal(m.tipi().at(-1), 'session.close'); const n = m.inviati.length; await attendi(5)
  assert.equal(m.inviati.length, n); assert.ok(m.traccia.fermata); assert.equal(m.stati.at(-1), 'fermo'); assert.equal(m.j.acceso, false)
})
test('dopo dieci minuti senza voci si chiude da solo', async () => {
  const m = mondo(); await m.j.avvia(); m.orologio.t += 9 * 60000; m.batti(); assert.ok(m.j.acceso); m.forza.v = 0.5; m.batti(); m.forza.v = 0; m.orologio.t += 9 * 60000; m.batti(); assert.ok(m.j.acceso)
  m.orologio.t += 2 * 60000; m.batti(); assert.equal(m.j.acceso, false); assert.ok(m.tipi().includes('session.close'))
})
test('una tappa è raccontata quando è detta tutta; "ferma la visita" la interrompe', async () => {
  const m = mondo(); await m.j.avvia(); const testo = 'La torre poggia sulla roccia viva', fine = m.j.racconta(testo); assert.equal(m.inviati.at(-1).content, testo)
  m.orologio.t += 500; m.forza.v = 0.5; m.batti(); m.arriva({ type: 'session.output_transcript.delta', delta: testo }); m.forza.v = 0; m.orologio.t += 1500; assert.equal(await fine, true)
  const due = m.j.racconta(testo); m.arriva({ type: 'session.input_transcript.delta', delta: ' ferma la visita' }); assert.equal(m.fatte.at(-1), 'ferma visita'); m.j.zitto(); assert.equal(await due, false); assert.equal(m.casse.muted, true)
})
test('chiama: immagini e silenzio non finiscono nel testo, un errore si dice sempre', async () => {
  const con = r => ({ funzioni: [{ name: 'f' }], locale: async () => r })
  assert.deepEqual(await chiama(con({ a: 1, immagini: ['x'], zitto: true }), 'f', '{}'), { esito: { a: 1 }, immagini: ['x'], zitto: true })
  assert.equal((await chiama(con({ errore: 'no' }), 'f', '{"rispondi":false}')).zitto, false); assert.equal((await chiama(con({ fatto: true }), 'f', '{"rispondi":true}')).zitto, false); assert.match((await chiama(con({}), 'f', '{rotto')).esito.errore, /JSON/)
  assert.deepEqual(conRispondi({ name: 'x', parameters: { type: 'object', properties: { a: {} }, required: ['a'] } }).parameters.required, ['a', 'rispondi'])
})
