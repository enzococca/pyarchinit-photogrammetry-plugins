import test from 'node:test'
import assert from 'node:assert/strict'
import { anno, leggiTabella, posizioni, scrivi, tacche } from '../src/tabella.js'
test('legge tabelle da Excel e CSV, all\'italiana e all\'inglese', () => {
  assert.deepEqual(leggiTabella('Fase\tUS\tReperti\nFerro\t177\t1.234,5\nBronzo\t81\t20'), { intestazione: 'Fase', etichette: ['Ferro', 'Bronzo'], serie: [{ nome: 'US', valori: [177, 81] }, { nome: 'Reperti', valori: [1234.5, 20] }] })
  assert.deepEqual(leggiTabella('a,b\n"Uno, due",1.5\nTre,2').etichette, ['Uno, due', 'Tre']); assert.deepEqual(leggiTabella('a,b\nx,1.5').serie[0].valori, [1.5])
  assert.deepEqual(leggiTabella('x;1.200\ny;3.400').serie[0].valori, [1200, 3400]); assert.deepEqual(leggiTabella('x\t0.125\ny\t1.234').serie[0].valori, [0.125, 1.234]); assert.deepEqual(leggiTabella('x;12%\ny;€ 7,5').serie[0].valori, [12, 7.5])
  assert.deepEqual(leggiTabella('Anno;A;B\n2016;1;\n2017;;4').serie, [{ nome: 'A', valori: [1, null] }, { nome: 'B', valori: [null, 4] }]); assert.deepEqual(leggiTabella('a;"1,234.5"\nb;"2,000.0"').serie[0].valori, [1234.5, 2000])
})
test('tabelle sbagliate: lo dice', () => { for (const t of ['', 'solo', 'a;b', 'a;b\nc;d']) assert.ok(leggiTabella(t).errore, t); assert.match(leggiTabella(Array.from({ length: 60 }, (_, i) => `r${i};${i}`).join('\n')).nota, /40 righe su 60/) })
test('tacche rotonde e numeri scritti', () => {
  assert.deepEqual(tacche(0, 177), [0, 50, 100, 150, 200]); assert.deepEqual(tacche(-3, 7), [-4, -2, 0, 2, 4, 6, 8]); assert.equal(tacche(5, 5)[0], 0); assert.deepEqual(tacche(0, 0.3), [0, 0.1, 0.2, 0.3])
  assert.equal(scrivi(1234.5, 'm'), '1.234,5 m'); assert.equal(scrivi(12, '%'), '12%'); assert.equal(scrivi(null), 'nessun dato')
})
test('date di ogni tipo in anni, e distanze', () => {
  assert.deepEqual(['2200 a.C.', '79', '2018', 'III millennio a.C.', 'XV secolo', 'circa 300 a. C.', 'boh', '2700-2000 a.C.'].map(anno), [-2200, 79, 2018, -2500, 1450, -300, null, -2700]); assert.ok(anno('15/06/2018') > 2018.4 && anno('15/06/2018') < 2018.5); assert.ok(anno('giugno 2018') > anno('marzo 2018'))
  const e = ['2000', '2010', '2020', '2100'].map(data => ({ data })); assert.deepEqual(posizioni(e, true), [0, 0.1, 0.2, 1]); assert.deepEqual(posizioni([...e, { data: 'boh' }], true), [0, 0.25, 0.5, 0.75, 1]); assert.deepEqual(posizioni([{ data: '1' }], true), [0.5])
})
