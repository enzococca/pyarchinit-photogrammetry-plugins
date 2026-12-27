import test from 'node:test'
import assert from 'node:assert/strict'
import { frasario } from '../src/comandi-voce.js'
import { coordinate, inclina, trovaTappe, vicinanza } from '../src/luoghi.js'
import { applica } from '../src/jarvis-costruttore.js'

const L = (nome, lat, lon, m = 0.1) => ({ nome, per_esteso: nome, lat, lon, box: [lon - m, lat - m, lon + m, lat + m] })
test('coordinate scritte a mano', () => {
  assert.deepEqual(coordinate('43.4677, 11.0432'), { nome: 'Il punto', lat: 43.4677, lon: 11.0432 }); assert.deepEqual(coordinate('La torre | 43.46 11.04'), { nome: 'La torre', lat: 43.46, lon: 11.04 }); assert.equal(coordinate('San Gimignano'), null); assert.equal(coordinate('99, 11'), null)
})
test('un nome comune si cerca dentro la tappa prima; chi manca si dice', async () => {
  const chieste = [], cerca = async q => { chieste.push(q); const v = { Toscana: L('Toscana', 43.4, 11.1, 1), Torre: L('Torre', 38, 16), 'Torre, Toscana': L('Torre', 43.5, 11) }[q]; if (!v) throw new Error(`Non trovo "${q}"`); return v }
  const r = await trovaTappe(['Toscana', ' ', 'Torre', 'Atlantide', 'Qui | 43.1, 11'], cerca); assert.deepEqual(r.tappe.map(t => [t.nome, t.lat]), [['Toscana', 43.4], ['Torre', 43.5], ['Qui', 43.1]]); assert.deepEqual(r.mancanti, ['Atlantide'])
  const lontano = async q => ({ Toscana: L('Toscana', 43.4, 11.1, 1), Roma: L('Roma', 41.9, 12.5) }[q] ?? L('Torre Nostra', 38, 16)), v = await trovaTappe(['Toscana', 'la nostra torre', 'Roma'], lontano); assert.deepEqual(v.tappe.map(t => t.nome), ['Toscana', 'Roma']); assert.deepEqual(v.mancanti, ['la nostra torre'])
  assert.match((await trovaTappe(['x'], async () => { throw new Error('non risponde') })).errore, /risponde/)
})
test('le aree si inquadrano intere, i monumenti da vicino', () => { assert.equal(vicinanza(L('a', 43, 11)), null); assert.ok(vicinanza(L('b', 43, 11, 0.0002)) > 17); assert.equal(inclina(4), 0); assert.ok(inclina(17) > 55) })
test('frasi della mappa: avanti avvicina, chiudi la mappa solo se è aperta sopra', () => {
  const nomi = libera => ({ tappe: ['Toscana', 'San Gimignano'], segni: [{ titolo: 'Torre Chigi' }], mappa: { libera, modello: true } }), f = frasario(['a', 'b'], { tipo: 'mappa', nomi: nomi(true) })
  assert.deepEqual(f.get('avanti'), ['tappa', '+1']); assert.deepEqual(f.get('prossima slide'), ['scena', '+1']); assert.deepEqual(f.get('mostra san gimignano'), ['tappa', 1]); assert.deepEqual(f.get('mostra torre chigi'), ['segno', 0]); assert.deepEqual(f.get('chiudi la mappa'), ['mappa', false]); assert.equal(f.get('mostra tutte'), undefined)
  assert.equal(frasario(['a'], { tipo: 'mappa', nomi: nomi(false) }).get('chiudi la mappa'), undefined)
})
test('dal costruttore: una mappa nasce solo con luoghi trovati', () => { const d = { titolo: '', scene: [] }; assert.ok(applica(d, { fai: 'crea', tipo: 'mappa', titolo: 'x' }).errore); applica(d, { fai: 'crea', tipo: 'mappa', titolo: 'x', trovate: [L('a', 1, 1)] }); assert.equal(d.scene[0].tappe[0].nome, 'a') })
