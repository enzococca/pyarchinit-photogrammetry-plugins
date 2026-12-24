import test from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { inquadra, leggiEm, ordineCostruzione, smonta, smontaPerPeriodo, unitaDellaScena } from '../src/modello-dati.js'

const dir = new URL('../../ppg_virtualp/example/', import.meta.url)
const em = leggiEm(JSON.parse(readFileSync(new URL('em.json', dir))))
const us = s => em.unita.find(u => u.sigla === s)

test('la torre: 12 unità, ognuna con fase e proxy', () => {
  assert.equal(em.unita.length, 12)
  for (const u of em.unita) { assert.ok(u.fase, u.nome); assert.ok(existsSync(new URL(`EM/proxies/${u.nome}.glb`, dir)), u.nome) }
})
test('i rapporti si leggono dai due lati', () => {
  assert.deepEqual(us('USM 1').rapporti, { Copre: ['US 10'], 'Coperto da': ['USM 2'] })
  assert.deepEqual(us('US 9').rapporti['Si appoggia a'], ['USM 2'])
})
test('solo le USVs sono ipotesi', () => assert.deepEqual(em.unita.filter(u => u.ipotesi).map(u => u.sigla), ['USVs 101', 'USVs 102']))
test('em.json con un grafo solo (formato precedente)', () => {
  assert.equal(leggiEm({ graph: { name: 'x', nodes: [{ id: 'a', node_type: 'US', name: 'US1' }], edges: [] } }).unita[0].nome, 'US1')
})
test('smontando, chi sta sopra resta sopra e chi è di lato va in fuori', () => {
  const s = smonta([{ id: 'a', centro: [0, 0, 0] }, { id: 'b', centro: [0, 5, 0] }, { id: 'c', centro: [0, 10, 0] }, { id: 'l', centro: [6, 1, 0] }])
  assert.ok(s.get('a')[1] < s.get('l')[1] && s.get('l')[1] < s.get('b')[1] && s.get('b')[1] < s.get('c')[1])
  assert.ok(s.get('l')[0] > 1 && s.get('b')[0] === 0)
})
test('si costruisce per fasi, dal basso, con le ipotesi in fondo alla fase', () => {
  const p = (id, inizio, base, ipotesi = false) => ({ id, base, unita: { fase: { inizio }, ipotesi } })
  assert.deepEqual(ordineCostruzione([p('crollo', 1600, 0), p('tetto', 1320, 8, true), p('alto', 1320, 9), p('base', 1180, 0), p('muro', 1180, 3)]).map(x => x.id),
    ['base', 'muro', 'alto', 'tetto', 'crollo'])
})
test('scena: solo le parti presenti, coi testi riscritti; i proxy senza em.json valgono da soli', () => {
  const doc = JSON.parse(readFileSync(new URL('em.json', dir)))
  const u = unitaDellaScena(doc, { parti: ['1.USM2', 'colonna'], schede: { '1.USM2': { definizione: 'Mia', descrizione: '' } } }).unita
  assert.deepEqual(u.map(x => [x.sigla, x.definizione]), [['USM 2', 'Mia'], ['colonna', '']]); assert.match(u[0].descrizione, /scarpa/)
  assert.equal(unitaDellaScena(null, { parti: ['tetto'] }).unita[0].nome, 'tetto')
})
test('si smonta per periodo: ogni periodo si muove intero, il più antico in basso', () => {
  const p = (id, periodo, y) => ({ id, centro: [0, y, 0], unita: { fase: periodo && { periodo, inizio: +periodo } } })
  const s = smontaPerPeriodo([p('a', '1', 0), p('b', '1', 5), p('c', '2', 1), p('x', null, 0)])
  assert.deepEqual(s.get('a'), s.get('b'))
  assert.ok(s.get('a')[1] < s.get('c')[1] && s.get('c')[1] < s.get('x')[1])
  assert.equal(s.get('c')[0], 0)
})
test('con un solo periodo si smonta pezzo per pezzo, come prima', () => {
  const parti = [0, 1, 2].map(y => ({ id: y, centro: [0, y, 0], unita: { fase: { periodo: '1', inizio: 1 } } }))
  assert.deepEqual(smontaPerPeriodo(parti), smonta(parti))
})
test('fasi senza date: vale l’ordine in cui sono scritte', () => {
  const fase = (id, start_time) => ({ id, node_type: 'EpochNode', name: id, data: { periodo: id, start_time } })
  const nodes = [fase('I', null), fase('II', -200), { id: 'u', node_type: 'US', name: 'u' }, { id: 'v', node_type: 'US', name: 'v' }]
  const edges = [{ edge_type: 'has_first_epoch', source: 'u', target: 'I' }, { edge_type: 'has_first_epoch', source: 'v', target: 'II' }]
  const [u, v] = leggiEm({ graph: { nodes, edges } }).unita
  assert.equal(u.fase.periodo, 'I')
  assert.ok(u.fase.inizio < v.fase.inizio)
})
test('un modello largo sta tutto nello schermo, uno stretto resta com’è', () => {
  assert.deepEqual(inquadra(1, 2, 0.3, 10), { scala: 1, base: 0.3 }) // largo 2 su 10: ci sta a sinistra
  const medio = inquadra(1, 8, 0.3, 10) // ci sta per intero, ma non a sinistra: si sposta verso il centro
  assert.equal(medio.scala, 1)
  assert.equal(medio.base, 0.4)
  const largo = inquadra(1, 30, 0.7, 10) // non ci sta: si rimpicciolisce al 90% dello schermo, al centro
  assert.ok(Math.abs(largo.scala - 0.3) < 1e-9 && Math.abs(largo.base - 0.55) < 1e-9)
})
test('lo stato di fatto resta fermo quando si smonta, e viene per primo', () => {
  const p = (id, y, fisso) => ({ id, centro: [y, y, 0], base: y, unita: { fisso, ipotesi: false, fase: fisso ? null : { periodo: '1', inizio: 1 } } })
  const parti = [p('a', 1), p('b', 5), p('r', 0, true)]
  for (const passi of [smonta(parti), smontaPerPeriodo(parti)]) {
    assert.deepEqual(passi.get('r'), [0, 0, 0])
    assert.ok(passi.get('b')[1] > 0)
  }
  assert.equal(ordineCostruzione(parti)[0].id, 'r')
})
test('lo stato di fatto e il velo si leggono dall’em.json', () => {
  const nodes = [{ id: 'a', node_type: 'US', name: 'a', data: { stato_di_fatto: true } }, { id: 'b', node_type: 'US', name: 'b', data: { velo: true } }]
  const [a, b] = leggiEm({ graph: { nodes, edges: [] } }).unita
  assert.ok(a.fisso && !a.velo && b.velo && !b.fisso)
})
test('le foto di un’unità si leggono dall’em.json, e nell’esempio ci sono i file', () => {
  assert.equal(us('USM 2').media.length, 2)
  for (const u of em.unita) for (const m of u.media) assert.ok(existsSync(new URL(m.file, dir)), m.file)
  assert.deepEqual(us('USM 1').media, [])
})
