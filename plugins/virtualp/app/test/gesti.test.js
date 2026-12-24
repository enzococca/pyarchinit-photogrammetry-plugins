import test from 'node:test'
import assert from 'node:assert/strict'
import { Occhi, direzione } from '../src/testa.js'
import { DueMani, Filtro, UnaMano, doppia, posa, suSchermo } from '../src/gesti.js'

// mano verticale, polso in basso; le dita sono [base, medio, punta] in altezza sopra il polso
function mano({ indice = 0.4, medio = 0.1, anulare = 0.1, pollice = [0.12, 0.15] } = {}) {
  const p = Array.from({ length: 21 }, () => ({ x: 0.5, y: 0.8 }))
  const dito = (base, x, punta) => { p[base] = { x, y: 0.6 }; p[base + 1] = { x, y: 0.5 }; p[base + 2] = { x, y: 0.8 - (punta + 0.3) / 2 }; p[base + 3] = { x, y: 0.8 - punta } }
  dito(5, 0.47, indice); dito(9, 0.5, medio); dito(13, 0.53, anulare); dito(17, 0.56, 0.1)
  p[4] = { x: 0.5 - pollice[0], y: 0.8 - pollice[1] }
  return p
}

const tipo = (m, prima) => posa(m, prima).tipo
test('indice steso e altre dita chiuse: indica', () => assert.equal(tipo(mano()), 'indica'))
test('indice puntato verso la webcam: indica lo stesso', () => {
  const m = mano(); m[6] = { x: 0.47, y: 0.6, z: -0.1 }; m[7] = { x: 0.47, y: 0.6, z: -0.17 }; m[8] = { x: 0.47, y: 0.6, z: -0.23 }
  assert.equal(tipo(m), 'indica')
})
test('indice e medio: mostra le informazioni', () => assert.equal(tipo(mano({ medio: 0.42 })), 'info'))

// mano aperta vista dalla webcam, polso nell'origine: destra, palmo in vista, dita in alto; poi la si gira
function aperta({ pollice = 'aperto', dorso = false, ruota = 0, schiaccia = [1, 1] } = {}) {
  const p = [[0, 0], [0.04, -0.02], [0.07, -0.05], [0.1, -0.08], pollice === 'aperto' ? [0.15, -0.11] : [0.02, -0.1]]
  for (const [x, l] of [[0.035, 0.18], [0.01, 0.2], [-0.012, 0.185], [-0.035, 0.16]]) for (const k of [0.5, 0.7, 0.86, 1]) p.push([x, -l * k])
  const r = (ruota * Math.PI) / 180
  const gira = ([x, y], [sx, sy]) => { const a = (dorso ? -x : x) * sx, b = y * sy; return { x: a * Math.cos(r) - b * Math.sin(r), y: a * Math.sin(r) + b * Math.cos(r) } }
  return { p: p.map(q => gira(q, [1, 1])), img: p.map(q => gira(q, schiaccia)) }
}
const vista = (o, destra = true, prima) => { const { p, img } = aperta(o); return posa(p, prima, { img, destra }).tipo }
test('mano aperta di fronte: palmo o dorso, per la destra e per la sinistra', () => {
  assert.equal(vista({}), 'palmo'); assert.equal(vista({ dorso: true }), 'dorso')
  assert.equal(vista({}, false), 'dorso'); assert.equal(vista({ dorso: true }, false), 'palmo')
  assert.equal(vista({ pollice: 'chiuso' }), 'palmo')
})
test('mano orizzontale: pollice chiuso gira, piatta col pollice aperto guarda dall\'alto', () => {
  assert.equal(vista({ ruota: 90, pollice: 'chiuso' }), 'quattro'); assert.equal(vista({ ruota: -90, pollice: 'chiuso' }), 'quattro')
  assert.equal(vista({ ruota: 90, schiaccia: [0.3, 1] }), 'piatta') // di lato
  assert.equal(vista({ schiaccia: [1, 0.35] }), 'piatta') // verso la webcam
  assert.equal(vista({ schiaccia: [1, 0.35], pollice: 'chiuso' }), 'quattro')
  assert.equal(vista({ schiaccia: [0.3, 1] }), 'aperta') // in piedi, di taglio
})
test('mano chiusa: pugno, anche col pollice sull\'indice', () => assert.equal(tipo(mano({ indice: 0.12, pollice: [0.03, 0.13] })), 'pugno'))
test('pollice e indice uniti: pizzico', () => assert.equal(tipo(mano({ indice: 0.3, pollice: [0.04, 0.29] })), 'pizzico'))
test('per lasciare basta riaprire un poco le dita', () => {
  const dita = apri => mano({ indice: 0.3, pollice: [0.03 + apri, 0.3] }) // palmo 0.2
  assert.equal(tipo(dita(0.01), { tipo: 'pizzico', min: 0.02 }), 'pizzico')
  assert.notEqual(tipo(dita(0.05), { tipo: 'pizzico', min: 0.02 }), 'pizzico')
})
test('video a specchio: la sinistra del video va a destra', () => {
  const s = suSchermo({ x: 0, y: 0.5 }, { w: 1280, h: 720 }, { w: 1280, h: 720 })
  assert.deepEqual(s, { x: 1280, y: 360 })
})
test('video tagliato per riempire lo schermo: il centro resta al centro', () => {
  const v = { w: 640, h: 480 }, s = { w: 1600, h: 900 }
  assert.deepEqual(suSchermo({ x: 0.5, y: 0.5 }, v, s), { x: 800, y: 450 })
  assert.equal(suSchermo({ x: 0.5, y: 0 }, v, s).y, -150)
})
test('il filtro smorza il tremolio e segue il movimento', () => {
  const f = new Filtro(); let v
  for (let i = 0; i < 30; i++) v = f.next(100 + (i % 2 ? 3 : -3), i * 33)
  assert.ok(Math.abs(v - 100) < 1.5)
  for (let i = 30; i < 60; i++) v = f.next(600, i * 33)
  assert.ok(Math.abs(v - 600) < 5)
})
test('la stessa mano vista due volte conta una volta sola', () => {
  const a = mano(), sposta = d => a.map(q => ({ x: q.x + d, y: q.y }))
  assert.equal(doppia([a, sposta(0.02)], 1, 1), true)
  assert.equal(doppia([a, sposta(0.3)], 1, 1), false)
})

// due mani a distanza d (in palmi) l'una dall'altra; fa scorrere il tempo a 30 fotogrammi al secondo
function prova() {
  const g = new DueMani(), stato = { apertura: 0, zoom: 1 }; let ora = 1000, ultimo
  const passo = mani => { ora += 33; ultimo = g.aggiorna(mani, ora, stato); if (ultimo.apertura !== undefined) stato.apertura = ultimo.apertura; if (ultimo.zoom) stato.zoom = ultimo.zoom; return ultimo }
  const coppia = (tipo, d) => [-1, 1].map(s => ({ x: 700 + s * d * 50, y: 400, px: 700 + s * d * 50, py: 300, palmo: 100, tipo }))
  const muovi = (tipo, da, a, n = 20) => { for (let i = 0; i <= n; i++) passo(coppia(tipo, da + ((a - da) * i) / n)) }
  return { stato, muovi, passo, coppia, niente: n => { for (let i = 0; i < n; i++) passo([]) }, ultimo: () => ultimo }
}
test('due pizzichi: allontanare ingrandisce, avvicinare rimpicciolisce', () => {
  const p = prova()
  p.muovi('pizzico', 3, 3); p.muovi('pizzico', 3, 6); assert.ok(Math.abs(p.stato.zoom - 2) < 0.01)
  p.muovi('pizzico', 6, 1.5); assert.ok(Math.abs(p.stato.zoom - 0.5) < 0.01)
  assert.equal(p.stato.apertura, 0)
})
test('due indici: allontanare smonta seguendo le dita, avvicinare rimonta', () => {
  const p = prova()
  p.muovi('indica', 2, 2); p.muovi('indica', 2, 3.75); assert.ok(Math.abs(p.stato.apertura - 0.5) < 0.05)
  p.muovi('riposo', 3.75, 4); assert.equal(p.stato.apertura, 1) // si completa
  p.muovi('indica', 6, 6); p.muovi('indica', 6, 5); assert.ok(p.stato.apertura < 0.8)
  p.niente(16); assert.equal(p.stato.apertura, 0); assert.equal(p.stato.zoom, 1)
})
test('due indici: oltre il limite si riparte da lì, e tenerli fermi non cambia nulla', () => {
  const p = prova(); p.muovi('indica', 6, 6); p.muovi('indica', 6, 2); assert.equal(p.stato.apertura, 0)
  p.muovi('indica', 2, 3.75); assert.ok(Math.abs(p.stato.apertura - 0.5) < 0.05)
  const q = prova(); q.stato.apertura = 1; q.muovi('indica', 4, 4); q.niente(16); assert.equal(q.stato.apertura, 1)
})
test('due pugni o due mani aperte: nessun effetto a due mani', () => {
  for (const t of ['pugno', 'palmo', 'aperta']) { const p = prova(); p.muovi(t, 1.5, 6); p.muovi(t, 6, 1.5); assert.deepEqual(p.stato, { apertura: 0, zoom: 1 }) }
})

function mia() {
  const g = new UnaMano(); let ora = 1000; const tot = { x: 0, y: 0, azioni: [] }
  const passo = m => { ora += 33; const r = g.aggiorna(m ? [m] : [], ora); tot.x += r.dx ?? 0; tot.y += r.dy ?? 0; if (r.azione) tot.azioni.push(r.azione); return r }
  const tieni = (tipo, ms, vx = 0) => { let r; for (let t = 0; t < ms; t += 33) { x += vx * 0.033; r = passo({ id: 'a', x, y: 300, tipo, punti: Array(21).fill({ x, y: 300 }) }) } return r }
  let x = 500
  return { tot, passo, tieni }
}
test('pugno che si apre: smonta, e la mano aperta non sposta subito', () => {
  const m = mia(); m.tieni('pugno', 400); m.tieni('riposo', 100); m.tieni('palmo', 700, 300)
  assert.deepEqual(m.tot.azioni, ['esplodi']); assert.equal(m.tot.x, 0)
})
test('pugno tenuto: ricostruisce una volta, e riaprendolo non smonta', () => {
  const m = mia(); m.tieni('pugno', 2500); m.tieni('palmo', 500); assert.deepEqual(m.tot.azioni, ['costruisci'])
})
test('pugno di passaggio o abbandonato: niente', () => {
  const m = mia(); m.tieni('pugno', 60); m.tieni('palmo', 200); m.tieni('pugno', 300); m.tieni('indica', 800); m.tieni('palmo', 100); assert.deepEqual(m.tot.azioni, [])
})
test('palmo sposta, quattro dita girano, un gesto rapido no', () => {
  let m = mia(); m.tieni('palmo', 400); m.tieni('palmo', 600, 200); assert.ok(m.tot.x > 80 && m.tot.x < 125, m.tot.x)
  m = mia(); m.tieni('quattro', 250); assert.equal(m.tieni('quattro', 300, 200).modo, 'gira'); assert.ok(m.tot.x > 30)
  m = mia(); m.tieni('palmo', 250, 500); m.tieni('riposo', 100); assert.equal(m.tot.x, 0)
})
test('la mano che esce di scena in fretta non trascina il modello', () => {
  const m = mia(); m.tieni('palmo', 1000); m.tieni('palmo', 400, 900); assert.ok(m.tot.x > 150); m.passo(null); assert.ok(Math.abs(m.tot.x) < 30, m.tot.x)
})
test('dorso e mano piatta: una vista sola per volta', () => {
  const m = mia(); m.tieni('dorso', 1500); m.tieni('piatta', 1500); assert.deepEqual(m.tot.azioni, ['basso', 'alto'])
})
test('testa: dritta non sposta; gli occhi confermano solo se chiusi a lungo', () => {
  const d = direzione([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, -40, 1]); assert.ok(Math.abs(d.destra) + Math.abs(d.su) < 1e-9)
  const prova = ms => { const o = new Occhi(); o.legge(0.9, 0.9, 1000); return o.legge(0.1, 0.1, 1000 + ms) }
  assert.equal(prova(150), false); assert.equal(prova(600), true); assert.equal(prova(4000), false)
})
