import test from 'node:test'
import assert from 'node:assert/strict'
import { cerca, materiale, panoramica, voceScena } from '../src/jarvis-progetto.js'
import { capisci, frasario } from '../src/comandi-voce.js'
import { esegui, indica } from '../src/jarvis-funzioni.js'

test('conosce tutta la presentazione, non solo la scena aperta', () => {
  const em = { graph: { name: 'Torre', nodes: [{ id: 'a', node_type: 'US', name: 'a', description: 'Conci e laterizi caduti', data: { us: '9', d_stratigrafica: 'Strato di crollo' } }, { id: 'b', node_type: 'US', name: 'b', data: { us: '10', d_stratigrafica: 'Argilla' } }], edges: [{ source: 'a', target: 'b', edge_type: 'overlies' }] } }
  const p = [voceScena({ tipo: 'slide', titolo: 'Lo scavo', punti: [{ titolo: 'Saggio nord', testo: 'Aperto nel 2019' }] }), voceScena({ tipo: 'modello', titolo: 'La torre', media: { a: [{ titolo: 'Relazione', file: 'x.pdf' }] } }, em)]
  assert.match(panoramica(p), /Slide 2, La torre.*US 9, Strato di crollo/); assert.match(materiale(p, 1), /^## Slide 2: La torre \(modello, aperta adesso\)/)
  const r = cerca(p, 'che cosa copre il crollo?').trovati[0]; assert.equal(r.slide, 2); assert.deepEqual(r.dati.rapporti, { Copre: ['US 10'] }); assert.deepEqual(r.dati.allegati, ['Relazione'])
  assert.equal(cerca(p, 'saggi').trovati[0].dati.testo, 'Aperto nel 2019'); assert.ok(cerca(p, 'anfore').errore)
})
test('"Jarvis" vale come "computer", e da solo lo chiama', () => {
  const frasi = frasario(['Lo scavo'], { tipo: 'modello', nomi: { unita: [], fasi: [], piani: [] } })
  assert.deepEqual(capisci('jarvis smonta', frasi, 'parola').azione, ['smonta', 1]); assert.deepEqual(capisci('jarvis', frasi, 'parola'), { chiamato: true })
  assert.deepEqual(capisci('computer traduci in inglese', frasi, 'parola').azione, ['traduci', 'en']); assert.deepEqual(capisci('computer ferma la visita', frasi, 'parola').azione, ['visita', false])
})
test('la visita porta davanti l’elemento di cui parla, comunque sia fatta la scena', async () => {
  const con = nomi => { const detti = []; return { detti, scena: () => ({ nomi }), comando: c => { detti.push(c) } } }
  for (const [nomi, titolo, atteso] of [[{ unita: [{ sigla: 'US 9', definizione: 'Crollo' }] }, 'US 9, Crollo', ['scheda', 0]], [{ voci: [{ titolo: 'Bronzo' }] }, 'bronzo', ['voce', 0]], [{ punti: [{ titolo: 'Qui', dove: [0, 1] }] }, 'Qui', ['punto', [0, 1]]], [{ immagini: ['a', 'Il muro'] }, 'Il muro', ['apri', 1]], [{ tappe: ['Toscana', 'Siena'], segni: [] }, 'Siena', ['tappa', 1]]]) {
    const c = con(nomi); assert.equal(await indica(c, titolo), true); assert.deepEqual(c.detti, [atteso])
  }
  assert.equal(await indica(con({}), 'niente'), false)
})
test('le funzioni nuove arrivano alla presentazione con i loro argomenti', async () => {
  const viste = [], c = new Proxy({}, { get: (_, k) => async a => { viste.push([k, a]); return { ok: 1 } } })
  for (const [nome, a, atteso] of [['cerca_nel_progetto', { domanda: 'muro' }, ['cerca', 'muro']], ['cerca_web', { domanda: 'x', dove: 'web' }, ['cercaWeb', { domanda: 'x', dove: 'web' }]], ['mappa', { azione: 'chiudi' }, ['mappa', { azione: 'chiudi' }]], ['visita', { azione: 'ferma' }, ['visita', { azione: 'ferma' }]]]) { viste.length = 0; await esegui(c, nome, a); assert.deepEqual(viste, [atteso]) }
})
