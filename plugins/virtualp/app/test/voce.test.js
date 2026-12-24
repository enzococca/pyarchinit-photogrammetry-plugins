import test from 'node:test'
import assert from 'node:assert/strict'
import { capisci, frasario, inLettere, pulita } from '../src/comandi-voce.js'

const torre = frasario(['Lo scavo', 'La torre', 'Le fasi'], { tipo: 'modello', nomi: { unita: [{ sigla: 'USM 2', definizione: 'Zoccolo a scarpa' }, { sigla: 'US 10', definizione: 'Banco argilloso' }] } })
const slide = frasario(['Lo scavo'], { tipo: 'slide', nomi: { punti: [{ titolo: 'Numero di US', dove: [0, 0] }, { titolo: '', dove: [0, 1] }] } })
const dopo = (t, f = torre, modo = 'parola') => capisci(t, f, modo)?.azione

test('numeri in lettere', () => { assert.deepEqual([3, 21, 28, 40, 101, 215].map(inLettere), ['tre', 'ventuno', 'ventotto', 'quaranta', 'centouno', 'duecentoquindici']); assert.equal(pulita("Dall'alto 3!"), 'dall alto tre') })
test('comandi con la parola chiave', () => {
  assert.deepEqual(dopo('computer smonta'), ['smonta', 1]); assert.deepEqual(dopo('computer torna alla slide uno'), ['scena', 0])
  assert.deepEqual(dopo('computer vai a le fasi'), ['scena', 2]); assert.deepEqual(dopo('computer mostra zoccolo a scarpa'), ['scheda', 0]); assert.deepEqual(dopo('computer unità dieci'), ['scheda', 1])
})
test('senza parola chiave non succede nulla', () => { assert.equal(capisci('smonta', torre, 'parola'), null); assert.equal(capisci('poi si smonta tutto', torre, 'diretto'), null) })
test('comandi diretti: solo se la frase è tutta lì', () => { assert.deepEqual(dopo('smonta', torre, 'diretto'), ['smonta', 1]); assert.equal(capisci('[unk] smonta', torre, 'diretto'), null) })
test('conta l\'ultima volta che si chiama', () => assert.deepEqual(dopo('[unk] computer [unk] computer gira'), ['ruota', 1]))
test('una parola persa si perdona, una frase qualunque no', () => {
  assert.deepEqual(dopo('computer torna alla slide due per favore'), ['scena', 1]); assert.deepEqual(capisci('computer [unk]', torre, 'parola'), { chiamato: true }); assert.deepEqual(capisci('computer mostra', torre, 'parola'), { chiamato: true })
})
test('i comandi dipendono dalla scena', () => { assert.deepEqual(dopo('computer punto uno', slide), ['punto', 0]); assert.deepEqual(dopo('computer mostra numero di us', slide), ['punto', [0, 0]]); assert.equal(slide.has('smonta'), false) })
