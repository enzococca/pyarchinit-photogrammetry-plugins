import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { Spazi, nomePiano } from '../src/spazi.js'
import { misuraSagoma, quantaPersona } from '../src/sagoma.js'

const scatola = (s, x0, x1, y0, y1, z0, z1, chi = 0) => {
  const p = (i, j, k) => [i ? x1 : x0, j ? y1 : y0, k ? z1 : z0]
  for (const [a, b, c, d] of [[[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1]], [[0, 1, 1], [1, 1, 1], [1, 1, 0], [0, 1, 0]], [[0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], [[1, 0, 0], [0, 0, 0], [0, 1, 0], [1, 1, 0]], [[1, 0, 1], [1, 0, 0], [1, 1, 0], [1, 1, 1]], [[0, 0, 0], [0, 0, 1], [0, 1, 1], [0, 1, 0]]].map(q => q.map(v => p(...v)))) { s.triangolo(a, b, c, chi); s.triangolo(a, c, d, chi) }
}
// una casa di due piani, 4 x 4 m dentro, con una porta a z = +2
const casa = () => {
  const s = new Spazi([-2.3, -0.2, -2.3], [2.3, 6.2, 2.3], 1.7)
  scatola(s, -2, 2, -0.2, 0, -2, 2, 1); scatola(s, -2, 2, 2.8, 3, -2, 2, 2); scatola(s, -2.3, 2.3, 6, 6.2, -2.3, 2.3, 3)
  scatola(s, -2.3, -2, -0.2, 6, -2.3, 2.3); scatola(s, 2, 2.3, -0.2, 6, -2.3, 2.3); scatola(s, -2, 2, -0.2, 6, -2.3, -2)
  scatola(s, -2, -0.5, -0.2, 6, 2, 2.3); scatola(s, 0.5, 2, -0.2, 6, 2, 2.3); scatola(s, -0.5, 0.5, 2.2, 6, 2, 2.3)
  return s.calcola()
}
test('trova i piani e chi fa da pavimento', () => {
  const s = casa(); assert.equal(s.tipo, 'interno'); assert.equal(s.piani.length, 2)
  const a = s.entra(0), b = s.entra(1, a); assert.ok(Math.abs(a.y) < 0.01 && Math.abs(b.y - 3) < 0.01); assert.deepEqual([a.chi, b.chi], [1, 2]); assert.ok(Math.hypot(a.x, a.z) < 0.4)
})
test('i muri fermano, e di sbieco ci si scivola', () => {
  const s = casa(), a = s.entra(0); assert.ok(s.cammina(a, 9, 0).x < 2)
  const b = s.cammina(a, 9, -1); assert.ok(b.x < 2 && b.z < a.z - 0.1)
})
test('un blocco pieno non ha stanze: si sta davanti alla sezione', () => {
  const s = new Spazi([0, 0, 0], [6, 9, 6], 1.7); scatola(s, 0, 6, 0, 9, 0, 6); s.calcola()
  assert.equal(s.tipo, 'sezione'); assert.ok(s.piani.length >= 3); assert.ok(s.cammina(s.entra(0), 99, 0).x < 7)
})
test('su uno scavo basso si cammina', () => { const s = new Spazi([0, 0, 0], [12, 1, 12], 1.7); scatola(s, 0, 12, 0, 0.3, 0, 12); scatola(s, 4, 5, 0.3, 1, 0, 12); s.calcola(); assert.equal(s.tipo, 'aperto') })
test('la torre di esempio ha quattro piani', () => {
  const dir = new URL('../../ppg_virtualp/example/modelli/torre-esempio/EM/proxies/', import.meta.url), parti = readdirSync(dir).filter(f => f.endsWith('.glb')).map(f => {
    const b = readFileSync(new URL(f, dir)), n = b.readUInt32LE(12), j = JSON.parse(b.subarray(20, 20 + n)), v = j.bufferViews[0], pos = new Float32Array(b.buffer.slice(b.byteOffset + 28 + n, b.byteOffset + 28 + n + v.byteLength))
    return { f, pos, min: j.accessors[0].min, max: j.accessors[0].max }
  })
  const s = new Spazi([0, 1, 2].map(i => Math.min(...parti.map(p => p.min[i]))), [0, 1, 2].map(i => Math.max(...parti.map(p => p.max[i]))), 1.7)
  parti.forEach((p, k) => { for (let i = 0; i < p.pos.length; i += 9) s.triangolo(p.pos.slice(i, i + 3), p.pos.slice(i + 3, i + 6), p.pos.slice(i + 6, i + 9), k) }); s.calcola()
  assert.equal(s.tipo, 'interno'); assert.deepEqual(s.piani.map((_, i) => parti[s.entra(i).chi].f), ['1.US11.glb', '1.US4.glb', '1.US6.glb', '1.US8.glb'])
  assert.equal(nomePiano(1), 'Primo piano')
})
test('sagoma: una mano alzata di lato non cambia la statura', () => {
  const w = 100, h = 100, f = extra => { const m = new Float32Array(w * h), r = (x0, x1, y0, y1) => { for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) m[y * w + x] = 1 }; r(45, 55, 20, 35); r(35, 65, 35, 100); extra?.(r); return misuraSagoma(m, w, h) }
  const a = f(), b = f(r => r(72, 78, 2, 60)); assert.ok(Math.abs(a.alto - 0.2) < 0.02 && a.basso === 1 && Math.abs(a.x - 0.5) < 0.02); assert.ok(Math.abs(b.alto - a.alto) < 0.02 && Math.abs(b.x - a.x) < 0.05)
  assert.equal(misuraSagoma(new Float32Array(w * h), w, h), null); assert.equal(quantaPersona(0.7, 0.2, false), 1); assert.ok(quantaPersona(0.6, 0.3, true) < 0.7)
})
