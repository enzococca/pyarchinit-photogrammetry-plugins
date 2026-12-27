import test from 'node:test'
import assert from 'node:assert/strict'
import { Occhi, direzione } from '../src/testa.js'
import { DueMani, Filtro, Presa, UnaMano, doppia, posa, suSchermo } from '../src/gesti.js'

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
  p.muovi('pizzico', 3, 3); p.muovi('pizzico', 3, 6); assert.ok(Math.abs(p.stato.zoom - 2) < 0.15)
  p.muovi('pizzico', 6, 1.5); assert.ok(Math.abs(p.stato.zoom - 0.5) < 0.05)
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
test('due mani chiuse mosse insieme spostano; ferme, niente', () => {
  const g = new DueMani(); let ora = 0, x = 0, zoom = 1; const passo = (sx, tipi) => { ora += 33; const r = g.aggiorna([0, 1].map(i => ({ x: 300 + i * 300 + sx, y: 400, px: 300 + i * 300 + sx, py: 400, palmo: 100, tipo: tipi[i] })), ora, { apertura: 0, zoom }); x += r.dx ?? 0; zoom = r.zoom ?? zoom }
  for (let i = 0; i < 30; i++) passo(i % 2 ? 4 : -4, ['pizzico', 'pugno']); assert.equal(x, 0); for (let i = 0; i <= 20; i++) passo(i * 10, ['pugno', 'pizzico']); assert.ok(x > 150 && x <= 205, x); assert.equal(zoom, 1)
  for (const t of ['palmo', 'aperta']) { const p = prova(); p.muovi(t, 1.5, 6); p.muovi(t, 6, 1.5); assert.deepEqual(p.stato, { apertura: 0, zoom: 1 }) }
})
function chiude() { const p = new Presa(); let ora = 1000; return (tipo, ms) => { let r; for (let t = 0; t < ms; t += 33) { ora += 33; r = p.aggiorna(tipo, ora) } return r } }
test('chiudere la mano prende, col pizzico o col pugno; una lettura sbagliata non lascia, aprire sì', () => {
  const m = chiude(); m('indica', 300); assert.equal(m('pugno', 150), true); assert.equal(m('indica', 60), true); assert.equal(m('pizzico', 100), true); assert.equal(m('riposo', 100), true); assert.equal(m('pugno', 2000), true); assert.equal(m('palmo', 140), false)
  assert.equal(m('pizzico', 33), true); assert.equal(m('indica', 170), false)
})
test('un pugno arrivato già chiuso prende solo se si ferma, e solo i pezzi', () => {
  const p = new Presa(); let ora = 0, x = 0; const m = (tipo, ms, vx = 0) => { for (let t = 0; t < ms; t += 33) { ora += 33; x += vx * 0.033; p.aggiorna(tipo, ora, { x, y: 0, palmo: 100 }) } return p.tiene }
  assert.equal(m('pugno', 1000, 400), false); assert.equal(m('pugno', 400), true); assert.equal(p.soloPezzi, true); m('palmo', 300); m('indica', 200); assert.equal(m('pugno', 150, 400), true); assert.equal(p.soloPezzi, false)
})
function mia(dentro = false) {
  const g = new UnaMano(); let ora = 1000, x = 500; const tot = { x: 0, azioni: [] }
  return { tot, tieni(tipo, ms, vx = 0) { for (let t = 0; t < ms; t += 33) { ora += 33; x += vx * 0.033; const r = g.aggiorna([{ id: 'a', x, y: 300, tipo, punti: Array(21).fill({ x, y: 300 }) }], ora, dentro); tot.x += r.dx ?? 0; if (r.azione) tot.azioni.push(r.azione) } } }
}
test('fuori dal modello una mano sola non fa partire niente; dentro cammina e cambia piano', () => {
  const m = mia(); for (const t of ['pugno', 'palmo', 'dorso', 'piatta', 'pugno', 'palmo']) m.tieni(t, 1500, 200); assert.deepEqual(m.tot, { x: 0, azioni: [] })
  const d = mia(true); d.tieni('palmo', 1000, 300); assert.ok(d.tot.x > 100); d.tieni('dorso', 700); d.tieni('piatta', 700); d.tieni('pugno', 2000); assert.deepEqual(d.tot.azioni, ['basso', 'alto'])
})

// mano dritta che torce: gradi 0 = palmo, 180 = dorso. Sullo schermo, a specchio
function torce(destra = true) {
  const g = new UnaMano(); let ora = 1000, giro = 0; const azioni = [], modi = new Set()
  const passo = (gradi, x = 500, solo = false) => {
    ora += 33; const w = 34 * Math.cos((gradi * Math.PI) / 180) * (destra ? 1 : -1), punti = Array(21).fill({ x, y: 300 }); punti[0] = { x, y: 400 }; punti[9] = { x, y: 300 }; punti[5] = { x: x - w, y: 305 }; punti[17] = { x: x + w, y: 305 }
    const tipo = gradi < 65 ? 'palmo' : gradi > 115 ? 'dorso' : 'aperta', r = g.aggiorna([{ id: 'a', x, y: 340, tipo, punti, destra: destra ? 1 : -1 }], ora, solo); giro += r.angolo ?? 0; modi.add(r.modo); if (r.azione) azioni.push(r.azione)
  }
  const va = (a, b, ms, o = {}) => { const n = Math.round(ms / 33); for (let i = 1; i <= n; i++) passo(a + ((b - a) * i) / n, 500 + ((o.corre ?? 0) * i) / n, o.solo) }
  return { va, azioni, modi, get gradi() { return (giro * 180) / Math.PI } }
}
test('torcere più volte: il giro si somma, il ritorno non lo disfa', () => {
  const m = torce(); m.va(10, 10, 200); m.va(10, 160, 400); const uno = m.gradi; assert.ok(uno > 110 && uno < 165, uno)
  m.va(160, 10, 400); assert.ok(Math.abs(m.gradi - uno) < 25, m.gradi); m.va(10, 160, 400); m.va(160, 10, 400); m.va(10, 160, 400); assert.ok(m.gradi > uno * 2.5, m.gradi)
  m.va(160, 160, 2000); assert.deepEqual(m.azioni, []) // resta sul dorso, ma non è una richiesta di vista dal basso
})
test('la sinistra gira al contrario; partendo dal dorso anche', () => {
  const s = torce(false); s.va(10, 10, 100); s.va(10, 160, 400); assert.ok(s.gradi < -100, s.gradi)
  const d = torce(); d.va(170, 170, 100); d.va(170, 20, 400); assert.ok(d.gradi < -100, d.gradi)
})
test('gesticolare, voltare piano la mano o tremare non gira', () => {
  const corre = torce(); corre.va(10, 160, 400, { corre: 260 }); assert.equal(corre.gradi, 0)
  const lento = torce(); lento.va(10, 170, 3500); assert.equal(lento.gradi, 0)
  const trema = torce(); for (let i = 0; i < 12; i++) trema.va(i % 2 ? 10 : 45, i % 2 ? 45 : 10, 150); assert.equal(trema.gradi, 0)
})
test('torcendo il palmo non sposta', () => { const m = torce(); m.va(5, 5, 1500); m.va(5, 150, 400); assert.ok(m.gradi > 90); assert.ok(!m.modi.has('sposta')) })

import { UnaMano as Una } from '../src/gesti.js'
const RAD = Math.PI / 180
function pugno() { // la mano vera girata nello spazio: torto e piegato in gradi, x e y del palmo
  const una = new Una(), s = { ora: 0, giro: 0, piega: 0, torci: 0, una }
  s.va = (da, a, ms, { tipo = 'pugno', vuoto = 'a', altra, usata } = {}) => { for (let i = 0; i <= ms; i += 33) {
    const k = i / ms, v = j => (da[j] ?? 0) + ((a[j] ?? 0) - (da[j] ?? 0)) * k, t = v(0) * RAD, p = v(1) * RAD, mondo = Array.from({ length: 21 }, () => ({ x: 0, y: 0, z: 0 }))
    mondo[5] = { x: 0.03 * Math.cos(t), y: -0.08, z: -0.03 * Math.sin(t) }; mondo[17] = { x: -0.03 * Math.cos(t), y: -0.08, z: 0.03 * Math.sin(t) }; mondo[9] = { x: 0, y: -0.09 * Math.cos(p), z: -0.09 * Math.sin(p) }
    const punti = Array.from({ length: 21 }, () => ({ x: 500, y: 500 })); punti[9] = { x: 500, y: 400 }; punti[5] = { x: 500 - 34 * Math.cos(t), y: 400 }; punti[17] = { x: 500 + 34 * Math.cos(t), y: 400 }
    s.ora += 33; const e = una.aggiorna([{ id: 'a', x: 500 + v(2), y: 450 + v(3), palmo: 100, tipo, punti, mondo, destra: 1, usata }, ...(altra ? [{ id: 'b', x: 900, y: 450, tipo: altra }] : [])], s.ora, false, vuoto)
    s.giro += (e.giro ?? 0) / RAD; s.piega += (e.piega ?? 0) / RAD; s.torci += (e.angolo ?? 0) / RAD } }
  return s
}
test('il pugno tiene il modello: lo segue nei due versi, girando e inclinando', () => {
  const p = pugno(); p.va([0], [0], 300); p.va([0], [40], 500); p.va([40], [40], 400); assert.ok(p.giro > 45 && p.giro < 62, p.giro); assert.ok(Math.abs(p.piega) < 3)
  p.va([40], [0], 500); p.va([0], [0], 400); assert.ok(Math.abs(p.giro) < 10, p.giro)
  const q = pugno(); q.va([0, 0], [0, 35], 500); q.va([0, 35], [0, 35], 400); assert.ok(q.piega > 33 && q.piega < 48, q.piega); q.va([0, 35], [0, -20], 700); assert.ok(q.piega < 0)
  const r = pugno(); r.va([0, 0, 0, 0], [0, 0, 200, 100], 600); r.va([0, 0, 200, 100], [0, 0, 200, 100], 400); assert.ok(r.giro > 40 && r.piega > 12)
  const lento = pugno(); lento.va([0], [40], 4000); assert.ok(lento.giro > 40, lento.giro)
})
test('aprendo la mano il modello resta lì, anche se il polso torna dritto', () => {
  const p = pugno(); p.va([0], [50], 500); p.va([50], [50], 300); const g = p.giro; p.va([50], [-30], 500, { tipo: 'palmo', vuoto: null }); assert.ok(Math.abs(p.giro - g) < 3, `${g} ${p.giro}`); assert.equal(p.torci, 0)
  p.va([-30], [20], 500); assert.ok(p.giro > g + 40) // si riprende
})
test('il pugno che trema, o con l altra mano chiusa, o dopo lo zoom, non gira', () => {
  const p = pugno(); for (let i = 0; i < 20; i++) p.va([i % 2 ? 2 : -2, 0, i % 2 ? 4 : -4], [i % 2 ? -2 : 2, 0, i % 2 ? -4 : 4], 99); assert.ok(Math.abs(p.giro) < 6, p.giro)
  const q = pugno(); q.va([0], [50], 500, { altra: 'pugno' }); assert.equal(q.giro, 0); q.va([0], [50], 500, { usata: true }); assert.equal(q.giro, 0)
})
test('mano aperta: raddrizzare il polso dopo una pausa non gira al contrario', () => {
  const m = torce(); m.va(10, 10, 200); m.va(10, 130, 400); const g = m.gradi; assert.ok(g > 60); m.va(130, 130, 1200); m.va(130, 20, 450); assert.ok(m.gradi - g > -1 && m.gradi - g < 12, `${g} ${m.gradi}`)
})
test('due pugni ingrandiscono, e aprendo le mani non si torna indietro', () => {
  const g = new DueMani(); let ora = 0, zoom = 1; const passo = (l, tipo) => { ora += 33; const r = g.aggiorna([0, 1].map(i => ({ x: 500 + (i ? l : -l), y: 400, px: 500 + (i ? l : -l), py: 400, palmo: 100, tipo })), ora, { apertura: 0, zoom }); zoom = r.zoom ?? zoom }
  for (let i = 0; i < 12; i++) passo(100, 'pugno'); for (let i = 0; i <= 20; i++) passo(100 + i * 5, 'pugno'); assert.ok(zoom > 1.7, zoom); const z = zoom
  for (let i = 0; i < 3; i++) passo(200 - i * 10, 'pugno'); for (let i = 0; i < 8; i++) passo(170, 'palmo'); assert.ok(zoom > z * 0.93, `${z} ${zoom}`)
})
