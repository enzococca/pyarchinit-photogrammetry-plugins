import test from 'node:test'
import assert from 'node:assert/strict'
import { alPosto, disposta, INVITO, posa, Presenza } from '../src/presenza.js'
import { aspetto, PRESENZE, SFONDI, STILI } from '../src/aspetto.js'
import { capisci, frasario } from '../src/comandi-voce.js'

const m = { x: 0.4, alto: 0.2, basso: 1, parte: 0.45 }, p = posa(m, 1920, 1080)
test('in piccolo sta in basso a destra, intero sullo schermo e fuori dal posto di Jarvis', () => {
  for (const [w, h] of [[1920, 1080], [1080, 1350], [1024, 768]]) { const q = posa(m, w, h); assert.ok(q.x > w * 0.7 && q.x + q.raggio < w && q.y > h * 0.8 && q.y < h, `${w}x${h}`); assert.ok(q.scala * (m.basso - m.alto) * h <= h * 0.34) }
  const q = posa(m, 1920, 1080, 1700); assert.ok(q.x + q.raggio < 1700)
})
test('la figura esce dal cerchio: i piedi stanno al centro, e nascondendosi scende', () => {
  const d = disposta(m, p, 1, 0, 1920, 1080); assert.ok(Math.abs(d.x + m.x * 1920 * d.s - p.x) < 1e-6); assert.ok(Math.abs(d.y + m.basso * 1080 * d.s - p.y) < 1e-6)
  const giu = disposta(m, p, 1, 1, 1920, 1080); assert.ok(giu.taglio < m.alto); assert.ok(Math.abs(giu.y + giu.taglio * 1080 * giu.s - p.y) < 1e-6)
  const intero = disposta(m, p, 0, 0, 1920, 1080); assert.deepEqual([intero.s, intero.x, intero.y, intero.sfuma], [1, 0, 0, 0])
})
test('mentre Jarvis spiega si fa da parte, e poi torna', () => {
  const a = new Presenza('intera'); a.passo(0, true); assert.equal(a.passo(800, true), 'intera'); a.passo(900, false); assert.equal(a.passo(2000, false), 'intera') // una parola non basta
  assert.equal(a.passo(4000, false), 'intera'); a.passo(5000, true); assert.equal(a.passo(6300, true), 'piccola'); assert.equal(a.passo(8000, false), 'piccola'); assert.equal(a.passo(9000, false), 'intera')
})
test('chi sceglie mentre Jarvis parla ha ragione; nascosto resta nascosto', () => {
  const a = new Presenza('intera'); a.passo(0, true); a.passo(2000, true); a.scegli('intera'); assert.equal(a.passo(3000, true), 'intera'); a.passo(9000, false); a.passo(10000, true); assert.equal(a.passo(12000, true), 'piccola')
  const b = new Presenza('nascosta'); b.passo(0, true); assert.equal(b.passo(5000, true), 'nascosta'); assert.equal(b.prossima, 'intera')
})
test('la stanza non resta mai sullo schermo senza chi presenta', () => {
  for (const s of Object.keys(STILI)) for (const f of Object.keys(SFONDI)) assert.ok(!['webcam', 'sfocato', undefined].includes(alPosto(f, s)))
  assert.equal(alPosto('nero', 'spazio'), 'nero')
})
test('scelta nel costruttore e a voce', () => {
  assert.equal(aspetto({}).presenza, 'intera'); assert.equal(aspetto({ presenza: 'piccola' }).presenza, 'piccola'); assert.deepEqual(Object.keys(INVITO), Object.keys(PRESENZE))
  const f = frasario(['A'], { tipo: 'slide', nomi: { punti: [] } }); assert.deepEqual(capisci('computer nascondimi', f, 'parola').azione, ['persona', 'nascosta']); assert.deepEqual(capisci('computer figura intera', f, 'parola').azione, ['persona', 'intera'])
})
