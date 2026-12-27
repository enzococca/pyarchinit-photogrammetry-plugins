import test from 'node:test'
import assert from 'node:assert/strict'
import { applica, contestoCostruttore } from '../src/jarvis-costruttore.js'
import { voceScena } from '../src/jarvis-progetto.js'
const nuova = () => ({ titolo: 'P', scene: [{ tipo: 'slide', titolo: 'Foto', file: 'a.png', posto: 'destra' }, { tipo: 'modello', titolo: 'Torre', progetto: 'x', schede: { a: { definizione: 'Vecchia' } } }] })
test('crea slide di testo in fondo o dove si dice, e le cambia', () => {
  const d = nuova(); assert.equal(applica(d, { fai: 'crea', tipo: 'testo', titolo: 'Lo scavo', righe: ['Uno', ' ', 'Due'], appunti: 'Dire del 2019' }).apri, 2); assert.deepEqual(d.scene[2], { tipo: 'slide', titolo: 'Lo scavo', appunti: 'Dire del 2019', righe: ['Uno', 'Due'], posto: 'destra' })
  assert.equal(applica(d, { fai: 'crea', tipo: 'schermate', titolo: 'Schede', scena: 1 }).apri, 1); applica(d, { fai: 'modifica', scena: 4, righe: ['Tre'], posto: 'centro' }); assert.deepEqual([d.scene[3].righe, d.scene[3].posto], [['Tre'], 'centro']); assert.ok(applica(d, { fai: 'modifica', scena: 1, righe: ['x'] }).errore)
  assert.match(voceScena(d.scene[3]).note, /Tre/); assert.equal(voceScena(d.scene[3]).voci[0].dati.appunti, 'Dire del 2019')
})
test('sposta, duplica, elimina; i numeri sbagliati non fanno danni', () => {
  const d = nuova(); assert.equal(applica(d, { fai: 'sposta', scena: 2, a: 1 }).apri, 0); assert.equal(d.scene[0].titolo, 'Torre'); applica(d, { fai: 'duplica', scena: 1 }); d.scene[1].schede.a.definizione = 'Altra'; assert.equal(d.scene[0].schede.a.definizione, 'Vecchia')
  const prima = JSON.stringify(d); for (const o of [{ fai: 'elimina', scena: 9 }, { fai: 'sposta', scena: 1, a: 0 }, { fai: 'sposta', scena: 1 }, { fai: 'boh' }, { fai: 'modifica', scena: 1 }]) assert.ok(applica(d, o).errore, o.fai); assert.equal(JSON.stringify(d), prima); applica(d, { fai: 'elimina', scena: 1 }); assert.equal(d.scene.length, 2)
})
test('note sulle immagini e schede dei pezzi', () => {
  const d = nuova(); applica(d, { fai: 'nota', scena: 1, x: 120, y: 33.33, titolo: 'Qui' }); assert.deepEqual(d.scene[0].punti, [{ x: 100, y: 33.3, titolo: 'Qui', testo: '' }]); assert.ok(applica(d, { fai: 'nota', scena: 1, titolo: 'Senza punto' }).errore); assert.ok(applica(d, { fai: 'nota', scena: 2, x: 1, y: 1 }).errore)
  applica(d, { fai: 'pezzo', scena: 2, pezzo: 'a', descrizione: 'Nuova' }, { pezzo: () => ({ nome: 'a' }) }); assert.deepEqual(d.scene[1].schede.a, { definizione: 'Vecchia', descrizione: 'Nuova' }); assert.match(contestoCostruttore(d, 1), /Scena aperta: 2[\s\S]*Torre/)
})

test('la bella copia cambia solo i testi che c\'erano; se fallisce restano gli originali', async () => {
  const { rivedi } = await import('../src/jarvis-costruttore.js'), op = [{ fai: 'crea', titolo: 'Ato', righe: ['a'], appunti: 'x' }, { fai: 'elimina', scena: 2 }, { fai: 'modifica', titolo: 'Detto da me', righe: ['b'] }]
  const r = await rivedi(op, async s => { assert.equal(s.length, 2); return s.map(() => ({ titolo: 'Atto', righe: ['bene'], appunti: 'y' })) })
  assert.deepEqual(r, [{ fai: 'crea', titolo: 'Atto', righe: ['bene'], appunti: 'y' }, op[1], { fai: 'modifica', titolo: 'Detto da me', righe: ['bene'] }])
  assert.equal(await rivedi(op, async () => { throw new Error() }), op); assert.equal(await rivedi(op, async () => []), op)
})
