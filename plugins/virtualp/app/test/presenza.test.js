import test from 'node:test'
import assert from 'node:assert/strict'
import { alPosto, disposta, INVITO, posa, Presenza, segui } from '../src/presenza.js'
import { allarga, dentroSchermo, finta, fuoriPortata, riquadroViso } from '../src/gesti.js'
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

test('in piccolo occupa meno di un decimo dello schermo', () => { assert.ok(p.scala * (m.basso - m.alto) <= 0.091) })
test('i pulsanti in basso si raggiungono senza uscire dalla webcam', () => {
  const s = { w: 1920, h: 1080 }, y = (v, k) => dentroSchermo(allarga({ x: 960, y: v * 1080 }, s, k), s).y / 1080
  assert.ok(y(0.8, 0) > 0.92 && y(0.72, 1) > 0.95); assert.equal(y(0.3, 0), 0.3); assert.ok(y(0.1, 1) < 0.07); assert.equal(y(1, 0), 0.985) // da intero la metà alta combacia col dito
  assert.ok(dentroSchermo(allarga({ x: 1650, y: 400 }, s, 1), s).x > 1900); let prima = -1; for (let v = 0; v <= 1; v += 0.02) for (const q of [y(v, 0)]) { assert.ok(q >= prima); prima = q }
})

const viso = riquadroViso([{ x: 0.4, y: 0.3 }, { x: 0.6, y: 0.7 }])
test('il viso preso per un pugno non è una mano; una mano vera sì', () => {
  const barba = {}; for (let t = 0; t < 3000; t += 33) assert.ok(finta(barba, { x: 0.5, y: 0.75 }, viso, 'pugno', t))
  const vera = {}; assert.equal(finta(vera, { x: 0.2, y: 0.5 }, viso, 'indica', 0), false)
  for (let t = 33; t < 4000; t += 33) assert.equal(finta(vera, { x: 0.5, y: 0.5 }, viso, 'indica', t), false) // passa davanti al viso
  const indica = {}; let g; for (let t = 0; t < 400; t += 33) g = finta(indica, { x: 0.5, y: 0.5 }, viso, 'indica', t); assert.equal(g, false) // compare già davanti al viso
  const sale = {}; for (let t = 0; t < 300; t += 33) g = finta(sale, { x: 0.5, y: 0.8 - t / 1000 }, viso, 'pugno', t); assert.equal(g, false) // un pugno che si alza
  const sbaglia = {}; for (let t = 0; t < 3000; t += 33) assert.ok(finta(sbaglia, { x: 0.5, y: 0.75 }, viso, t % 330 < 100 ? 'indica' : 'pugno', t)) // la barba letta male per un attimo
  const ferma = {}; finta(ferma, { x: 0.2, y: 0.5 }, viso, 'pugno', 0); for (let t = 33; t < 9000; t += 33) assert.equal(finta(ferma, { x: 0.5, y: 0.5 }, viso, 'pugno', t), false) // un pugno vero tenuto davanti al viso
  assert.equal(finta(ferma, { x: 0.5, y: 0.75 }, viso, 'pugno', 9033, true), true) // la mano se n'è andata, resta la barba
  const nata = {}; finta(nata, { x: 0.5, y: 0.5 }, viso, 'indica', 0); let f; for (let t = 33; t < 400; t += 33) f = finta(nata, { x: 0.8, y: 0.5 }, viso, 'indica', t); assert.equal(f, false)
  assert.equal(finta({}, { x: 0.5, y: 0.5 }, null, 'indica', 0), false) // senza viso non si scarta niente
})
test('una mano appoggiata in basso non preme i pulsanti', () => {
  const s = { w: 1920, h: 1080 }, giu = (v, k) => fuoriPortata(allarga({ x: 960, y: v * 1080 }, s, k), s)
  assert.equal(giu(0.72, 1), false); assert.equal(giu(0.85, 1), true); assert.equal(giu(0.8, 0), false); assert.equal(giu(0.95, 0), true)
})
test('una mano davanti alla testa per due secondi non ingrandisce la figura', () => {
  let a = 0.2; for (let i = 0; i < 60; i++) a = segui('alto', a, 0.75, 1 / 30, false); assert.ok((1 - 0.2) / (1 - a) < 1.15)
})
