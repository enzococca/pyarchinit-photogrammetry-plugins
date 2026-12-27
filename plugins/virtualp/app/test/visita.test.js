import { mossa, segui } from '../src/racconto.js'
import test from 'node:test'
import assert from 'node:assert/strict'
import { creaVisita } from '../src/visita.js'
const tappa = (n, p = 50) => ({ slide: n, mossa: 'niente', mostra: '', racconto: Array(p).fill('parola').join(' ') })
function finta({ passo = 400, esiti = {} } = {}) { // un orologio finto: ogni parola dura passo ms
  let t = 0, v; const viste = [], dette = [], jarvis = { libero: true, finito() { this.chiuso = true }, async racconta(x) { t += x.split(' ').length * passo; dette.push(t); return esiti[dette.length] ?? true } }
  v = creaVisita({ jarvis: () => jarvis, mostra: async x => { viste.push(x.slide); if (esiti.ferma === viste.length) v.ferma() }, attesa: async ms => { t += ms }, ora: () => t }); return { v, viste, dette, jarvis }
}
test('mostra e racconta ogni tappa in ordine, poi lascia libero Jarvis', async () => { const f = finta(); await f.v.parti({ tappe: [1, 2, 3].map(n => tappa(n)), minuti: 2 }); assert.deepEqual(f.viste, [1, 2, 3]); assert.equal(f.dette.length, 3); assert.equal(f.v.attiva, false); assert.ok(f.jarvis.chiuso) })
test('se è in ritardo salta tappe di mezzo, mai la chiusura', async () => { const f = finta({ passo: 900 }); await f.v.parti({ tappe: [1, 2, 3, 4, 5, 6].map(n => tappa(n)), minuti: 2 }); assert.equal(f.viste.at(-1), 6); assert.ok(f.viste.length < 6); assert.ok(f.dette.at(-1) < 200000, f.dette.at(-1)) })
test('si ferma subito; una domanda la sospende; se cade lo dice', async () => {
  const a = finta({ esiti: { ferma: 2 } }); await a.v.parti({ tappe: [1, 2, 3].map(n => tappa(n)), minuti: 2 }); assert.deepEqual([a.viste, a.dette.length], [[1, 2], 1])
  const b = finta({ esiti: { 1: 'interrotto' } }); await b.v.parti({ tappe: [1, 2].map(n => tappa(n)), minuti: 2 }); assert.deepEqual(b.viste, [1, 2]); const c = finta({ esiti: { 1: false } }); assert.match(await c.v.parti({ tappe: [1, 2].map(n => tappa(n)), minuti: 2 }), /interrotta/); assert.equal(c.v.attiva, false)
})

test('un racconto è finito quando è stato detto, non alla prima pausa', () => {
  const t = 'La torre poggia sulla roccia. Sopra si imposta lo zoccolo a scarpa, in grandi conci squadrati.', f = segui(t)
  f.sente('La torre poggia sulla roc'); assert.equal(f.finito, false); f.sente('La torre poggia sulla roccia.'); assert.equal(f.finito, false); assert.match(f.resto, /^Sopra si imposta/)
  f.sente('La torre poggia sulla roccia . Sopra si imposta lo zoccolo a scarpa , in grandi conci squadrati .'); assert.equal(f.finito, true)
  f.sente('La torre poggia sopra la roccia, e sopra si imposta uno zoccolo a scarpa in grandi conci squadrati'); assert.equal(f.finito, true)
  f.sente('Certo: la malta è di calce.'); assert.equal(f.finito, false); assert.equal(f.bastano('The tower stands on rock and above it sits a battered plinth of large squared ashlar blocks'), true)
  const m = o => mossa({ finito: false, muto: 0, domanda: false, riprese: 0, ...o })
  assert.equal(m({ muto: 2500 }), 'aspetta'); assert.equal(m({ muto: 5000 }), 'riprendi'); assert.equal(m({ muto: 5000, riprese: 2 }), 'fatto'); assert.equal(m({ finito: true, muto: 1000 }), 'fatto'); assert.equal(m({ finito: true, muto: 1000, domanda: true }), 'aspetta')
})
