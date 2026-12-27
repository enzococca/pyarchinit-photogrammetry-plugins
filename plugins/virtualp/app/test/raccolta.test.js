import test from 'node:test'
import assert from 'node:assert/strict'
import { comeScena, indice, iniziali, trovaVoci } from '../src/raccolta.js'
import { cerca, panoramica } from '../src/jarvis-progetto.js'
import { funzioni } from '../src/jarvis-funzioni.js'

const lista = [
  { genere: 'foto', titolo: 'La torre da est', testo: 'Prima dello scavo', anno: '2007', file: 'immagini/a.jpg' },
  { genere: 'foto', titolo: 'Muro perimetrale', testo: 'Settore 7', anno: '2024', file: 'immagini/b.jpg' },
  { genere: 'reperti', titolo: 'Pugnale di bronzo', testo: 'US 358', file: 'immagini/c.jpg' },
  { genere: 'persone', titolo: 'Ada Rossi', testo: 'Direzione scientifica' },
  { genere: 'pubblicazioni', titolo: 'Relazione finale 2018', testo: 'Relazione', autore: 'Ada Rossi', file: 'immagini/r.pdf' },
]
const nomi = r => r.voci.map(v => v.titolo)
test('la raccolta si cerca per genere e per parole', () => {
  assert.deepEqual(nomi(trovaVoci(lista, { genere: 'persone' })), ['Ada Rossi'])
  assert.deepEqual(nomi(trovaVoci(lista, { genere: 'foto', cosa: 'foto dello scavo' })), ['La torre da est', 'Muro perimetrale'])
  assert.deepEqual(nomi(trovaVoci(lista, { cosa: 'i pugnali' })), ['Pugnale di bronzo'])
  assert.deepEqual(nomi(trovaVoci(lista, { genere: 'tutto', cosa: 'Rossi' })), ['Ada Rossi', 'Relazione finale 2018'])
  assert.deepEqual(nomi(trovaVoci(lista, { genere: 'foto', cosa: 'muro 2024' })), ['Muro perimetrale'])
  assert.deepEqual(trovaVoci(lista, { cosa: 'astronave' }), { voci: [], tutte: 0 }); assert.deepEqual(trovaVoci(undefined, {}), { voci: [], tutte: 0 })
  assert.deepEqual(trovaVoci(lista, { genere: 'foto' }, 1).tutte, 2)
})
test('la raccolta entra nelle ricerche nel progetto senza diventare una slide', () => {
  const p = [{ titolo: 'Uno', tipo: 'slide', note: '', voci: [] }]; p.raccolta = comeScena(lista)
  const r = cerca(p, 'pugnale'); assert.equal(r.trovati[0].slide, undefined); assert.equal(r.trovati[0].titolo, 'Pugnale di bronzo')
  assert.ok(!panoramica(p).includes('Slide 2')); assert.match(indice(lista), /Reperti \(genere "reperti", 1\)/); assert.equal(comeScena([]), null)
})
test('Jarvis ha la funzione della raccolta', () => { assert.deepEqual(funzioni().find(f => f.name === 'raccolta').parameters.required, ['genere', 'cosa', 'apri']) })
test('iniziali per chi non ha una foto', () => { assert.equal(iniziali('Prof. Ada Bianchi Rossi'), 'AR'); assert.equal(iniziali('Ada'), 'A') })
