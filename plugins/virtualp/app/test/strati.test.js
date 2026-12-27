import test from 'node:test'
import assert from 'node:assert/strict'
import { frasario, suggerimenti } from '../src/comandi-voce.js'
import { dopoStrato, haStrati, siVede, smontaSopra } from '../src/modello-dati.js'
const parte = (id, ipotesi, x, y) => ({ id, unita: { id, ipotesi }, centro: [x, y, 0] }), parti = [parte('rilievo', false, 0, 0), parte('muro', true, 0, 2), parte('tetto', true, 0, 6), parte('scala', true, 9, 1)]
test('originale e ricostruzione: solo coi materiali veri e con tutti e due', () => {
  const u = parti.map(p => p.unita); assert.ok(haStrati({ veri: true }, u)); assert.ok(!haStrati({}, u)); assert.ok(!haStrati({ veri: true }, u.slice(1))); assert.ok(!haStrati({ veri: true }, u.slice(0, 1)))
  const chi = s => parti.filter(p => siVede(s, p.unita)).length; assert.deepEqual(['insieme', 'oggi', 'ricostruita', 'trasparente'].map(chi), [4, 1, 3, 4])
  assert.deepEqual(['insieme', 'oggi', 'ricostruita', 'trasparente'].map(dopoStrato), ['oggi', 'ricostruita', 'insieme', 'insieme'])
})
test('smontando i resti stanno fermi e la ricostruzione si stacca tutta', () => {
  const m = smontaSopra(parti, 3); assert.deepEqual(m.get('rilievo'), [0, 0, 0]); for (const p of parti.slice(1)) assert.ok(m.get(p.id)[1] >= 3); assert.ok(m.get('tetto')[1] > m.get('muro')[1])
})
test('frasi per passare dall\'originale alla ricostruzione', () => {
  const s = { tipo: 'modello', nomi: { unita: [], strati: true, piani: [] } }, f = frasario(['A', 'B'], s), senza = frasario(['A'], { tipo: 'modello', nomi: { unita: [], piani: [] } })
  assert.deepEqual(f.get('com è oggi'), ['strato', 'oggi']); assert.deepEqual(f.get('ricostruita'), ['strato', 'ricostruita']); assert.deepEqual(f.get('insieme'), ['strato', 'insieme']); assert.deepEqual(f.get('ricostruisci'), ['costruisci']); assert.equal(senza.get('insieme'), undefined)
  assert.ok(suggerimenti(['A', 'B'], s).some(([t, x]) => t === 'Originale e ricostruzione' && x.length === 4))
})
