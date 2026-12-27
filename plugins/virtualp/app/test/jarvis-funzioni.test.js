import test from 'node:test'
import assert from 'node:assert/strict'
import { funzioni, esegui } from '../src/jarvis-funzioni.js'

const pdf = { titolo: 'Relazione', file: 'r.pdf', segnalibri: [{ titolo: 'Il focolare', pagina: 3 }] }
const unita = [
  { sigla: 'USM 7', nome: 'USM007', tipo: 'USM', definizione: 'Muro della torre', descrizione: 'In pietra', fase: { nome: 'Fase 1' }, volume: 3.2, ipotesi: false, rapporti: { copre: ['US 2'] }, media: [{ titolo: 'Vista', file: 'a.jpg' }, pdf] },
  { sigla: 'US 2', nome: 'US002', tipo: 'US', definizione: 'Focolare', descrizione: '', fase: { nome: 'Fase 2' }, volume: null, ipotesi: false, rapporti: {}, media: [] },
]
const finto = (risposta, extra = {}) => {
  const detti = [], nomi = { unita, fasi: ['Fase 1', 'Fase 2'], entra: true, media: true, visore: null, segnalibri: [{ titolo: 'Il focolare', dove: [0, 1, pdf.segnalibri[0]] }], dentro: false, piani: [], ...extra.nomi }
  const scena = { nomi, attiva: null, info: null, visore: extra.visore ?? { aperto: false } }
  return { detti, titoli: () => ['Intro', 'La torre'], indice: () => 1, tipo: () => extra.tipo ?? 'modello', scena: () => scena,
    comando: c => { detti.push(c); return typeof risposta === 'function' ? risposta(c) : risposta } }
}

test('cosa vedi: scena, unità con fase, allegato e pagina aperti', async () => {
  const c = finto(undefined, { visore: { aperto: true, tipo: 'pdf', m: pdf, doc: { n: 3, pagine: 12, voci: [] } } })
  const v = await esegui(c, 'cosa_vedi', {})
  assert.equal(v.scena, 'La torre'); assert.equal(v.numero, 2); assert.deepEqual(v.fasi, ['Fase 1', 'Fase 2'])
  assert.deepEqual(v.unita[0], { sigla: 'USM 7', definizione: 'Muro della torre', fase: 'Fase 1' })
  assert.deepEqual(v.allegato, { tipo: 'pdf', titolo: 'Relazione', pagina: 3, pagine: 12 })
})

test('una unità si trova per sigla, per numero attaccato o per definizione; se non c’è lo dice', async () => {
  for (const nome of ['USM 7', 'usm7', 'muro della torre', 'USM007']) {
    const c = finto(), r = await esegui(c, 'mostra_unita', { nome })
    assert.deepEqual(c.detti, [['scheda', 0]]); assert.equal(r.unita.sigla, 'USM 7'); assert.equal(r.unita.rapporti.copre[0], 'US 2')
    assert.deepEqual(r.unita.allegati, ['Vista', 'Relazione'])
  }
  const c = finto(), r = await esegui(c, 'mostra_unita', { nome: 'US 99' })
  assert.match(r.errore, /US 99.*USM 7, US 2/); assert.deepEqual(c.detti, [])
})

test('le funzioni diventano gli stessi comandi della voce', async () => {
  const casi = [
    ['smonta', { aperto: true }, ['smonta', 1]], ['smonta', { aperto: false }, ['smonta', 0]], ['fase', { numero: 2 }, ['fase', 1]], ['fase', {}, ['fase', null]],
    ['vista', { da: 'alto' }, ['vista', 'alto']], ['gira', { verso: 'stop' }, ['ruota', 0]], ['grandezza', { piu: false }, ['grandezza', -1]],
    ['cambia_scena', { numero: 1 }, ['scena', 0]], ['cambia_scena', { passo: 'avanti' }, ['scena', '+1']], ['ricostruisci', {}, ['costruisci']],
    ['pagina', { numero: 4 }, ['pagina', 4]], ['capoverso', { numero: 2 }, ['capoverso', 2]], ['video', { azione: 'pausa' }, ['video', 'pausa']],
    ['entra', { dentro: true }, ['entra', true]], ['cammina', { verso: 'sinistra' }, ['cammina', [-1, 0]]], ['chiudi_allegato', {}, ['media', null]],
    ['ripristina', {}, ['azzera']], ['mostra_tutto', {}, ['mostra']], ['isola', { nome: 'US 2' }, ['isola']], ['segnalibro', { titolo: 'il focolare' }, ['segnalibro', [0, 1, pdf.segnalibri[0]]]],
  ]
  for (const [nome, args, atteso] of casi) {
    const c = finto(); await esegui(c, nome, args)
    assert.deepEqual(c.detti.at(-1), atteso, nome)
  }
})

test('apri allegato: indica prima il pezzo, poi apre quello chiesto', async () => {
  const c = finto()
  await esegui(c, 'apri_allegato', { nome: 'USM 7', tipo: 'pdf' })
  assert.deepEqual(c.detti, [['scheda', 0], ['media', 'pdf']])
  const d = finto()
  assert.match((await esegui(d, 'apri_allegato', { nome: 'US 2' })).errore, /non ha allegati/); assert.deepEqual(d.detti, [])
})

test('nelle scene di immagini: apri, chiudi e nota', async () => {
  const c = finto(undefined, { tipo: 'immagini', nomi: { unita: undefined, immagini: ['Pianta generale'], punti: [{ titolo: 'Il pozzo', dove: [0, 0] }] } })
  await esegui(c, 'apri_immagine', { titolo: 'pianta generale' }); await esegui(c, 'punto', { titolo: 'il pozzo' }); await esegui(c, 'chiudi_immagine', {})
  assert.deepEqual(c.detti, [['apri', 0], ['punto', [0, 0]], ['chiudi']])
  assert.match((await esegui(c, 'mostra_unita', { nome: 'US 2' })).errore, /non ha unità/)
})

test('testo della pagina, spiegazioni della scena, nomi sconosciuti', async () => {
  const c = finto(undefined, { visore: { aperto: true, tipo: 'pdf', m: pdf, doc: { n: 2, pagine: 5, pronto: Promise.resolve(), voci: [{ testo: 'Primo.' }, { testo: 'Secondo.' }] } } })
  assert.deepEqual(await esegui(c, 'testo_pagina', {}), { pagina: 2, testo: 'Primo.\n\nSecondo.' })
  assert.deepEqual(await esegui(finto(Promise.resolve('È la prima pagina')), 'pagina', { numero: 0 }), { nota: 'È la prima pagina' })
  assert.match((await esegui(c, 'cancella', {})).errore, /sconosciuta/)
  assert.match((await esegui(finto(() => { throw new Error('rotto') }), 'smonta', {})).errore, /rotto/)
})

test('le dichiarazioni: ogni funzione eseguibile è dichiarata', () => {
  const f = funzioni(finto())
  assert.ok(f.every(x => x.type === 'function' && x.description && x.parameters.type === 'object'))
  for (const n of ['cosa_vedi', 'mostra_unita', 'smonta', 'fase', 'apri_allegato', 'testo_pagina', 'cambia_scena']) assert.ok(f.some(x => x.name === n), n)
  assert.equal(new Set(f.map(x => x.name)).size, f.length)
})

test('foto e registrazione: a VirtualP o al programma', async () => {
  const c = finto(), fatti = []
  Object.assign(c, { foto: async di => { fatti.push(['foto', di]); return { salvata: 'a.png' } }, registra: async si => { fatti.push(['registra', si]); return { registrazione: 'avviata' } } })
  assert.deepEqual(await esegui(c, 'foto', {}), { salvata: 'a.png' }); await esegui(c, 'foto', { di: 'programma' }); await esegui(c, 'registra', { si: true })
  assert.deepEqual(fatti, [['foto', 'virtualp'], ['foto', 'programma'], ['registra', true]])
})

test('strati, misure e dati delle scene nuove', async () => {
  const c = finto(); Object.assign(c.scena(), { strato: 'insieme', metro: { dati: { altezza: '3 m' } } })
  assert.deepEqual(await esegui(c, 'strato', { quale: 'oggi' }), { fatto: true }); assert.deepEqual(await esegui(c, 'misura', { cosa: 'altezza', nome: 'US 2' }), { misure: { altezza: '3 m' } }); await esegui(c, 'misura', { cosa: 'volume' }); await esegui(c, 'misura', { cosa: 'via' })
  assert.deepEqual(c.detti, [['strato', 'oggi'], ['scheda', 1], ['misura', 'altezza'], ['misura', 'modello'], ['misura', 'via']]); assert.equal((await esegui(c, 'cosa_vedi')).strato, 'insieme')
  assert.match((await esegui(finto(), 'strato', { quale: 'oggi' })).errore, /Materiali veri/); assert.match((await esegui(finto(), 'misura', { cosa: 'modello' })).errore, /misurare/)
  const g = finto(undefined, { tipo: 'grafico', nomi: { unita: undefined, voci: [{ titolo: 'Bronzo', dati: { voce: 'Bronzo', US: '12' } }] } }); g.appunti = () => 'Dire del 2019'
  assert.deepEqual((await esegui(g, 'cosa_vedi')).voci, [{ voce: 'Bronzo', US: '12' }]); assert.equal((await esegui(g, 'cosa_vedi')).appunti, 'Dire del 2019')
  await esegui(g, 'indica_dato', { titolo: 'bronzo' }); await esegui(g, 'tabella', { si: true }); assert.deepEqual(g.detti, [['voce', 0], ['tabella', true]]); assert.match((await esegui(g, 'indica_dato', { titolo: 'Ferro' })).errore, /Bronzo/)
})
