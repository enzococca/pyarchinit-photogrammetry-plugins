import test from 'node:test'
import assert from 'node:assert/strict'
import { Azioni, puoConfermare, riassunto } from '../src/azioni.js'

const attendi = () => new Promise(r => setTimeout(r, 5))
function mondo(risposte) {
  const mandate = [], schede = [], esiti = [], stati = []
  const api = async (metodo, percorso, corpo) => {
    mandate.push([percorso, corpo])
    if (percorso === 'jarvis/azione') return typeof risposte.azione === 'function' ? risposte.azione(corpo) : risposte.azione
    if (percorso === 'jarvis/azione/stato') return stati.shift() ?? { fatto: true, esito: { ran: true } }
    return { ok: true }
  }
  const a = new Azioni({ api, scheda: s => schede.push(s), esito: (t, e) => esiti.push([t, e]), pausa: async () => {} })
  return { a, mandate, schede, esiti, stati }
}
const conferma = { conferma: { titolo: 'Ricostruisci', dettagli: 'product: dem', chunk: 'k1', chunk_nome: 'rilievo', codice: false } }
const chiede = c => c.confermata ? { lavoro: 'j1' } : conferma

test('ciò che si esegue subito torna con il suo esito', async () => {
  const m = mondo({ azione: { lavoro: 'j1' } })
  assert.deepEqual(await m.a.chiedi('act_show', { what: 'dem' }), { ran: true })
  assert.deepEqual(m.schede, []); assert.deepEqual(m.esiti, [])
})

test('il resto apre la scheda, dice di attendere, e l’esito arriva dopo la conferma', async () => {
  const m = mondo({ azione: chiede }); m.stati.push({ fatto: false })
  const r = await m.a.chiedi('act_build', { product: 'dem' })
  assert.match(r.in_attesa, /conferm/); assert.equal(m.schede.at(-1).titolo, 'Ricostruisci')
  assert.match((await m.a.chiedi('act_stones', {})).error, /già/)
  assert.equal(m.mandate.length, 1)
  await m.a.conferma()
  assert.deepEqual(m.mandate[1][1], { nome: 'act_build', argomenti: { product: 'dem' }, confermata: true, chunk: 'k1' })
  assert.ok(m.schede.some(s => s?.lavora)); assert.equal(m.schede.at(-1), null)
  assert.deepEqual(m.esiti, [['Ricostruisci', { ran: true }]])
})

test('il modello non può confermare da sé', async () => {
  const m = mondo({ azione: chiede })
  await m.a.chiedi('act_build', { product: 'dem', confermata: true })
  assert.deepEqual(m.mandate[0][1], { nome: 'act_build', argomenti: { product: 'dem', confermata: true } })
  assert.ok(!m.esiti.length)
})

test('rifiuto, errore del server e fallimento si riferiscono per quello che sono', async () => {
  const m = mondo({ azione: chiede }); await m.a.chiedi('act_build', {}); m.a.annulla()
  assert.deepEqual(m.esiti, [['Ricostruisci', { rifiutata: true }]]); assert.equal(m.schede.at(-1), null)
  const n = mondo({ azione: c => c.confermata ? { error: 'chunk cambiato' } : conferma }); await n.a.chiedi('act_build', {}); await n.a.conferma()
  assert.deepEqual(n.esiti, [['Ricostruisci', { error: 'chunk cambiato' }]])
  await n.a.conferma(); n.a.annulla(); assert.equal(n.esiti.length, 1) // niente in attesa: niente da fare
})

test('mentre lavora non se ne apre un’altra e si può fermare', async () => {
  let vai
  const m = mondo({ azione: chiede }); await m.a.chiedi('act_build', {})
  m.a.pausa = () => new Promise(r => { vai = r }); m.stati.push({ fatto: false })
  const p = m.a.conferma(); await attendi()
  assert.match((await m.a.chiedi('act_show', {})).error, /già/)
  await m.a.ferma(); assert.equal(m.mandate.at(-1)[0], 'jarvis/azione/ferma')
  m.a.pausa = async () => {}; vai(); await p
  assert.equal(m.esiti.length, 1)
})

test('l’avviso dice com’è andata davvero', () => {
  assert.equal(riassunto('Esporta', { ran: true }), 'Esporta: fatto')
  assert.equal(riassunto('Esporta', { declined: true }), 'Esporta: annullata, niente è stato scritto')
  assert.equal(riassunto('Pietre', { error: 'manca' }), 'Pietre: manca')
  assert.equal(riassunto('Pietre', { stopped: true }), 'Pietre: fermata')
  assert.equal(riassunto('Pietre', { rifiutata: true }), 'Pietre: non eseguita')
  assert.equal(riassunto('Pietre', {}), 'Pietre: esito non riconosciuto')
})

test('un tasto già in corsa, o un dito già fermo lì, non confermano', () => {
  assert.equal(puoConfermare(500, true), false); assert.equal(puoConfermare(900, true), true)
  assert.equal(puoConfermare(950, false), false); assert.equal(puoConfermare(1600, false), true)
})

test('senza conferme parte subito, ma il codice del modello si conferma sempre', async () => {
  const m = mondo({ azione: chiede }); m.a.conferme = () => false
  const r = await m.a.chiedi('act_build', { product: 'dem' }); await attendi()
  assert.match(r.avviata, /partita/); assert.equal(m.mandate[1][1].confermata, true)
  assert.deepEqual(m.esiti, [['Ricostruisci', { ran: true }]])
  const n = mondo({ azione: c => c.confermata ? { lavoro: 'j' } : { conferma: { ...conferma.conferma, titolo: 'Script', codice: true } } }); n.a.conferme = () => false
  assert.match((await n.a.chiedi('act_run_script', { source: 'x' })).in_attesa, /conferm/); assert.equal(n.mandate.length, 1)
})
