import test from 'node:test'
import assert from 'node:assert/strict'
import { Lettore, frasi, fermaLettura, leggiPagina } from '../src/lettura.js'
import { frasario, suggerimenti } from '../src/comandi-voce.js'

class Frase { constructor(text) { this.text = text } }
function finto(voci = [{ lang: 'it-IT', localService: true, name: 'Alice' }]) {
  const detto = [], coda = []
  return { detto, coda, getVoices: () => voci, speak: f => { detto.push(f.text); coda.push(f) }, cancel: () => { coda.length = 0 }, fine: () => coda.shift()?.onend(), tutto() { while (coda.length) this.fine() } }
}
const documento = scelto => ({ voci: [{ testo: 'La torre. Ha due piani.' }, { testo: 'Il crollo è a est.' }], scelto, segnati: [], scegli(n) { this.scelto = n; this.segnati.push(n) } })

test('un testo lungo si legge a frasi brevi, senza perdere parole', () => {
  const lungo = `${'conci di calcare su corsi regolari, '.repeat(12)}fine. Poi un'altra frase!`
  const pezzi = frasi(lungo)
  assert.ok(pezzi.length > 2 && pezzi.every(p => p.length <= 200)); assert.equal(pezzi.join(' '), lungo)
})
test('il capoverso scelto si legge da solo', () => {
  const s = finto(), d = documento(2), l = new Lettore(s, Frase); assert.equal(leggiPagina(l, d), true); s.tutto()
  assert.deepEqual(s.detto, ['Il crollo è a est.']); assert.equal(d.scelto, 2); assert.equal(l.attivo, false)
})
test('senza scelta si legge la pagina, segnando ogni capoverso', () => {
  const s = finto(), d = documento(null), l = new Lettore(s, Frase); leggiPagina(l, d); assert.equal(l.attivo, true); s.tutto()
  assert.deepEqual(s.detto, ['La torre.', 'Ha due piani.', 'Il crollo è a est.']); assert.deepEqual(d.segnati.slice(0, 2), [1, 2]); assert.equal(d.scelto, null)
})
test('fermata, non va avanti', () => {
  const s = finto(), l = new Lettore(s, Frase); leggiPagina(l, documento(null)); const prima = s.coda[0]; l.ferma(); prima.onend?.()
  assert.equal(s.detto.length, 1); assert.equal(l.attivo, false)
})
test('solo voci italiane di questo computer: il testo non va in rete', () => {
  const s = finto([{ lang: 'it-IT', localService: false, name: 'in rete' }, { lang: 'en-US', localService: true, name: 'inglese' }])
  assert.equal(leggiPagina(new Lettore(s, Frase), documento(null)), false); assert.equal(s.detto.length, 0)
})
test('mentre legge, a voce si ferma anche in mezzo al rumore della lettura', () => {
  assert.ok(fermaLettura('[unk] [unk] smetti di leggere')); assert.ok(fermaLettura('computer basta leggere')); assert.ok(!fermaLettura('[unk] avanti'))
})
test('le frasi della lettura ci sono solo con un PDF aperto', () => {
  const f = q => frasario([], { tipo: 'modello', nomi: { unita: [], visore: q } })
  const pdf = f({ tipo: 'pdf', pagine: 2 })
  assert.deepEqual(pdf.get('leggi ad alta voce'), ['leggi', true]); assert.deepEqual(pdf.get('smetti di leggere'), ['leggi', false])
  assert.equal(f({ tipo: 'video' }).has('leggi'), false); assert.equal(f(null).has('leggi'), false)
})
test('fra le voci italiane si preferisce quella normale alle scherzose', () => {
  const s = finto(['Eddy (italiano (Italia))', 'Grandma (italiano (Italia))', 'Alice'].map(name => ({ lang: 'it-IT', localService: true, name })))
  const dette = []; s.speak = f => dette.push(f.voice.name); leggiPagina(new Lettore(s, Frase), documento(1)); assert.deepEqual(dette, ['Alice'])
})
test('«Cosa dire» con un documento aperto propone anche di leggerlo', () => {
  const s = { tipo: 'modello', nomi: { unita: [], visore: { tipo: 'pdf', pagine: 1 } } }
  assert.ok(suggerimenti(['x'], s).flatMap(g => g[1]).includes('leggi'))
})
