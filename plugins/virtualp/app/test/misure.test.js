import test from 'node:test'
import assert from 'node:assert/strict'
import { contorno, impronta, improntaPianta, metri, quadri, rettangolo, tratto, volume } from '../src/misure.js'

const vicino = (a, b, err = 0.01) => assert.ok(Math.abs(a - b) <= Math.abs(b) * err, `${a} invece di ${b}`)
function scatola(x0, y0, z0, x1, y1, z1, gira = 0) {
  const v = [[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0], [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]].map(([x, y, z]) => [x * Math.cos(gira) - z * Math.sin(gira), y, x * Math.sin(gira) + z * Math.cos(gira)])
  return [[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [3, 6, 2], [3, 7, 6], [0, 7, 3], [0, 4, 7], [1, 2, 6], [1, 6, 5]].flatMap(f => f.flatMap(i => v[i]))
}
test('impronta di un muro dritto e di uno storto', () => {
  for (const gira of [0, 0.35, 0.8]) {
    const t = scatola(0, 0, 0, 7, 3, 4, gira), i = impronta(t), r = rettangolo(i.contorni), lati = r.lati.sort((a, b) => b - a)
    vicino(i.area, 28); vicino(i.perimetro, 22); vicino(lati[0], 7); vicino(lati[1], 4); vicino(volume(t), 84, 1e-6)
  }
})
test('impronta con rientranza, con cortile e in due corpi', () => {
  const l = impronta([...scatola(0, 0, 0, 6, 2, 2), ...scatola(0, 0, 0, 2, 2, 6)]); vicino(l.area, 20); vicino(l.perimetro, 24)
  const cortile = impronta([...scatola(0, 0, 0, 6, 1, 1), ...scatola(0, 0, 5, 6, 1, 6), ...scatola(0, 0, 0, 1, 1, 6), ...scatola(5, 0, 0, 6, 1, 6)])
  vicino(cortile.area, 20); vicino(cortile.conInterno, 36); vicino(cortile.perimetro, 24); assert.equal(cortile.contorni.filter(c => !c.fuori).length, 1)
  const corpi = impronta([...scatola(0, 0, 0, 2, 1, 2), ...scatola(5, 0, 0, 7, 1, 2)]); vicino(corpi.area, 8); vicino(corpi.perimetro, 16)
})
test('un cerchio: il bordo a gradini non allunga il perimetro', () => {
  const t = []; for (let i = 0; i < 128; i++) { const a = (i / 128) * Math.PI * 2, b = ((i + 1) / 128) * Math.PI * 2; t.push(0, 0, 0, 5 * Math.cos(a), 0, 5 * Math.sin(a), 5 * Math.cos(b), 0, 5 * Math.sin(b)) }
  const i = impronta(t); vicino(i.area, Math.PI * 25); vicino(i.perimetro, Math.PI * 10)
})
test('volume: niente numero se la superficie è aperta', () => { assert.equal(volume(scatola(0, 0, 0, 1, 1, 1).slice(9)), null); assert.equal(volume([]), null) })
test('pianta: poligoni con buco, conto esatto', () => {
  const i = improntaPianta([[[[0, 0], [10, 0], [10, 5], [0, 5], [0, 0]], [[1, 1], [2, 1], [2, 2], [1, 2], [1, 1]]]])
  assert.equal(i.area, 49); assert.equal(i.perimetro, 30)
})
test('due punti e contorni a mano', () => {
  assert.deepEqual(tratto([0, 0, 0], [3, 12, 4]), { distanza: 13, piano: 5, dislivello: 12 })
  assert.equal(tratto([0, 0, 0], [3, 12, 4], true).distanza, 5)
  const parete = contorno([[0, 0, 0], [3, 0, 4], [3, 2, 4], [0, 2, 0]]); vicino(parete.area, 10); vicino(parete.perimetro, 14)
})
test('scritte come le legge un italiano', () => { assert.equal(metri(7.468), '7,47 m'); assert.equal(metri(0.85), '85 cm'); assert.equal(metri(0.034), '3,4 cm'); assert.equal(metri(0.999), '1,00 m'); assert.equal(quadri(55.512), '55,5 m²') })
