import test from 'node:test'
import assert from 'node:assert/strict'
import { capoversi } from '../src/capoversi.js'
import { capisci, frasario } from '../src/comandi-voce.js'

const riga = (testo, x, y, w, h = 10) => ({ testo, x, y, w, h })
test('righe vicine fanno un capoverso, lo stacco ne apre un altro', () => {
  const c = capoversi([riga('Titolo', 50, 20, 90, 18), riga('La torre fu co-', 50, 60, 300), riga('struita nel', 50, 74, 60), riga('1180.', 114, 74, 40), riga('Poi venne alzata.', 50, 110, 200), riga('3', 200, 800, 6)])
  assert.deepEqual(c.map(x => x.testo), ['Titolo', 'La torre fu costruita nel 1180.', 'Poi venne alzata.']); assert.deepEqual([c[1].x, c[1].y, c[1].w, c[1].h], [50, 60, 300, 24])
})
test('due colonne non si mescolano', () => assert.deepEqual(capoversi([riga('sinistra uno', 50, 60, 200), riga('sinistra due', 50, 74, 200), riga('destra uno', 300, 60, 200), riga('destra due', 300, 74, 200)]).map(x => x.testo), ['sinistra uno sinistra due', 'destra uno destra due']))
test('un rientro apre un capoverso', () => assert.equal(capoversi([riga('aaaa aaaa', 50, 60, 300), riga('bbbb bbbb', 50, 74, 300), riga('cccc cccc', 64, 88, 286), riga('dddd dddd', 50, 102, 300)]).length, 2))
test('voce: con un allegato aperto i comandi valgono per lui', () => {
  const f = visore => { const q = frasario(['a'], { tipo: 'modello', nomi: { unita: [], media: true, segnalibri: [{ titolo: 'La sopraelevazione', dove: [0, 1, { pagina: 2 }] }], visore } }); return t => capisci(t, q, 'diretto')?.azione }
  const niente = f(null), pdf = f({ tipo: 'pdf', pagine: 3 }), video = f({ tipo: 'video', pagine: 0 })
  assert.deepEqual(niente('ferma'), ['ruota', 0]); assert.deepEqual(video('ferma'), ['video', 'pausa']); assert.deepEqual(niente('ingrandisci'), ['grandezza', 1]); assert.deepEqual(video('ingrandisci'), ['riquadro', true])
  assert.deepEqual(pdf('pagina tre'), ['pagina', 3]); assert.equal(pdf('pagina quattro'), undefined); assert.deepEqual(pdf('capoverso due'), ['capoverso', 2]); assert.deepEqual(niente('mostra la sopraelevazione'), ['segnalibro', [0, 1, { pagina: 2 }]])
  assert.deepEqual(niente('avvia il video'), ['video', 'avvia']); assert.deepEqual(niente('apri il documento'), ['media', 'pdf'])
})
