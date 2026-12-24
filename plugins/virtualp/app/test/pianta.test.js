import test from 'node:test'
import assert from 'node:assert/strict'
import { abbina, leggiPiante, leggiRapporti, unitaDellaPianta } from '../src/pianta.js'

const q = (x, y, l) => [[[x, y], [x + l, y], [x + l, y + l], [x, y + l], [x, y]]]
const f = (us, periodo, rapporti = '', x = 0) => ({ type: 'Feature', properties: { us_s: us, area_s: '1', periodo_iniziale: periodo, fase_iniziale: '1', rapporti, unita_tipo: 'US' }, geometry: { type: 'Polygon', coordinates: q(500000 + x, 4600000, 10) } })
const fc = (...features) => ({ type: 'FeatureCollection', features })

test('rapporti come li scrive pyArchInit', () => assert.deepEqual(leggiRapporti("[['Copre', '12', '1', 'Sito'], ['Si appoggia a', '3']]"), [['Copre', '12'], ['Si appoggia a', '3']]))
test('unità, fasi e coordinate attorno al centro', () => {
  const p = leggiPiante([{ nome: 'us', dati: fc(f('1', '1'), f('2', '2', '', 20), f('2', '2', '', 40)) }])
  assert.deepEqual(p.unita.map(u => [u.nome, u.sigla, u.poligoni.length]), [['1.1', 'US 1', 1], ['1.2', 'US 2', 2]]); assert.deepEqual(p.fasi.map(x => x.nome), ['Periodo 1, fase 1', 'Periodo 2, fase 1'])
  assert.deepEqual(p.unita[0].poligoni[0][0][0], [-25, -5])
})
test('se il periodo 1 è il più recente lo dicono i rapporti', () => {
  const p = leggiPiante([{ nome: 'us', dati: fc(f('1', '1', "[['Copre', '2', '1', 'S']]"), f('2', '2', "[['Coperto da', '1', '1', 'S']]")) }]); assert.equal(p.fasi[0].nome, 'Periodo 2, fase 1')
  assert.equal(unitaDellaPianta(p, { inverti: true })[0].fase.ordine, 0); assert.equal(unitaDellaPianta(p, {})[0].fase.ordine, 1)
})
test('senza periodo né fase vale il nome del file', () => {
  const g = us => ({ type: 'Feature', properties: { us }, geometry: { type: 'MultiPolygon', coordinates: [q(0, 0, 5)] } })
  const p = leggiPiante([{ nome: 'Romana', dati: fc(g(1)) }, { nome: 'Medievale', dati: fc(g(1)) }]); assert.deepEqual(p.fasi.map(x => x.nome).sort(), ['Medievale', 'Romana']); assert.equal(new Set(p.unita.map(u => u.nome)).size, 2)
})
test('gradi in metri', () => { const g = { type: 'Feature', properties: { us: 1 }, geometry: { type: 'Polygon', coordinates: q(12.5, 41.9, 0.001) } }, [x] = leggiPiante([{ nome: 'a', dati: fc(g) }]).unita[0].poligoni[0][0][0]; assert.ok(Math.abs(x + 41.4) < 0.3) })
test('file sbagliati: errore comprensibile', () => { assert.throws(() => leggiPiante([{ nome: 'x', dati: null }]), /GeoJSON/); assert.throws(() => leggiPiante([{ nome: 'x', dati: fc({ type: 'Feature', geometry: { type: 'Point', coordinates: [0, 0] } }) }]), /poligoni/) })
test('foto e unità si abbinano dal nome', () => {
  const u = [['1.USM7', 'USM 7', 'USM'], ['1.US7', 'US 7', 'US'], ['1.US12', 'US 12', 'US']].map(([nome, sigla, tipo]) => ({ nome, sigla, tipo }))
  assert.equal(abbina('foto/1.USM7_dettaglio.jpg', u), '1.USM7'); assert.equal(abbina('foto/US 7 (2).JPG', u), '1.US7'); assert.equal(abbina('scavo/US_012/IMG_0231.jpg', u), '1.US12'); assert.equal(abbina('foto/IMG_12.jpg', u), null); assert.equal(abbina('status 12.jpg', u), null)
})
