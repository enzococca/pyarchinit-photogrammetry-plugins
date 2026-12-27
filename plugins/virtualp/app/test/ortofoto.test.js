import test from 'node:test'
import assert from 'node:assert/strict'
import proj4 from 'proj4'
import { angoli, angoliAMano, centro, daWorldFile, sistema } from '../src/ortofoto.js'
const gradi = e => { const p = proj4(sistema(e), '+proj=longlat +datum=WGS84 +no_defs'); return (x, y) => p.forward([x, y]) }, vicino = (a, b, t = 1e-5) => assert.ok(Math.abs(a - b) < t, `${a} ${b}`)
test('angoli di un GeoTIFF in UTM', () => { // sul meridiano centrale del fuso 33 l'arco fino a 45 gradi è 4984944,378 m, per 0,9996
  const a = angoli([0.05, 0, 500000, 0, -0.05, 4982950.4], 2000, 2000, gradi(32633)); vicino(a[0][0], 15, 1e-7); vicino(a[0][1], 45, 1e-7)
  vicino(a[2][0], 15 + 100 / 0.9996 / 78846.8, 1e-6); vicino(a[2][1], 45 - 100 / 0.9996 / 111131.8, 1e-6) // cento metri a est e cento a sud
})
test('Gauss-Boaga, codici ignoti, posizioni impossibili', () => {
  const [lon, lat] = gradi(3003)(1681000, 4850000); assert.ok(lon > 11.2 && lon < 11.3 && lat > 43.7 && lat < 43.9, `${lon} ${lat}`) // Firenze
  assert.equal(sistema(1234), null); assert.throws(() => angoli([1, 0, 500000, 0, -1, 4000000], 10, 10, gradi(4326)))
})
test('world file e posizione a mano', () => {
  assert.deepEqual(daWorldFile('0,5\n0\n0\n-0,5\n100,25\n199,75'), [0.5, 0, 100, 0, -0.5, 200]); assert.throws(() => daWorldFile('ciao'))
  const a = angoliAMano({ lat: 45, lon: 10, larga: 200 }, 2), c = centro(a); vicino(c.lon, 10); vicino(c.lat, 45); vicino((a[0][1] - a[3][1]) * 111320, 100, 0.01); const g = angoliAMano({ lat: 0, lon: 10, larga: 200, gira: 90 }, 2); assert.ok(g[0][0] > 10 && g[0][1] > 0) // un quarto di giro orario: l'angolo in alto a sinistra va in alto a destra
})
