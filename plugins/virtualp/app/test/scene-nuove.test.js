import test from 'node:test'
import assert from 'node:assert/strict'
import { applica, riassunto } from '../src/jarvis-costruttore.js'
import { aspetto } from '../src/aspetto.js'
import { BOZZE } from '../src/bozze.js'
import { frasario, suggerimenti } from '../src/comandi-voce.js'
import { anno, leggiTabella } from '../src/tabella.js'
const TIPI = ['mappa', 'slide', 'schermate', 'confronto', 'tempo', 'grafico']
test('le bozze sono presentazioni valide, sempre nuove, con tabelle e date leggibili', () => {
  for (const [k, b] of Object.entries(BOZZE)) {
    const scene = b.scene(); assert.ok(b.nome && b.spiega && scene.length > 3, k); assert.notEqual(scene[0], b.scene()[0])
    for (const s of scene) { assert.ok(TIPI.includes(s.tipo) && s.titolo, k); if (s.tipo === 'grafico') { assert.equal(leggiTabella(s.tabella).errore, undefined); assert.match(s.fonte, /esempio/) } if (s.tipo === 'tempo') for (const e of s.eventi) assert.notEqual(anno(e.data), null, e.data) }
  }
})
test('frasi per grafico, tempo e confronto', () => {
  const voci = ['Bronzo', 'Ferro'].map(titolo => ({ titolo })), t = frasario(['A', 'B'], { tipo: 'tempo', nomi: { voci, tempo: true } }), g = frasario(['A', 'B'], { tipo: 'grafico', nomi: { voci, dati: {} } }), c = frasario(['A', 'B'], { tipo: 'confronto', nomi: { voci: [{ titolo: 'Prima' }, { titolo: '2018' }], confronto: true } })
  assert.deepEqual(t.get('avanti'), ['voce', '+1']); assert.deepEqual(t.get('mostra ferro'), ['voce', 1]); assert.deepEqual(t.get('prossima slide'), ['scena', '+1']); assert.deepEqual(g.get('avanti'), ['scena', '+1']); assert.deepEqual(g.get('mostra la tabella'), ['tabella', true]); assert.deepEqual(c.get('dopo'), ['taglio', 0]); assert.deepEqual(c.get('mostra il prima'), ['taglio', 100])
  assert.deepEqual(frasario(['A'], { tipo: 'slide', nomi: { filmato: true, immagini: [], punti: [] } }).get('pausa'), ['video', 'pausa']); assert.ok(suggerimenti(['A', 'B'], { tipo: 'grafico', nomi: { voci, dati: {} } }).flat(2).includes('mostra la tabella'))
})
test('le frasi non promettono ciò che qui non c\'è', () => {
  const f = [...frasario(['A', 'B'], { tipo: 'modello', nomi: { unita: [], piani: [], misure: {} } }).keys()]; assert.ok(!f.some(x => /satellite|mappa|tappa/.test(x))); assert.ok(f.includes('traduci in inglese') && f.includes('ferma la visita')); assert.ok(f.includes('misura la distanza'))
  assert.equal(aspetto({ gesti: 'gira' }).gesti, 'gira'); assert.equal(aspetto({ gesti: 'boh' }).gesti, 'tutti')
})
test('Jarvis crea e cambia grafici e linee del tempo', () => {
  const d = { titolo: 'P', scene: [] }; assert.ok(applica(d, { fai: 'crea', tipo: 'grafico', titolo: 'X' }).errore); assert.ok(applica(d, { fai: 'crea', tipo: 'tempo', eventi: [] }).errore); assert.equal(d.scene.length, 0)
  applica(d, { fai: 'crea', tipo: 'grafico', titolo: 'US', tabella: 'Periodo;US\nBronzo;12', forma: 'barre' }); applica(d, { fai: 'crea', tipo: 'tempo', titolo: 'Fasi', eventi: [{ data: '1900', titolo: 'Uno' }, { data: '2000', titolo: 'Due' }] }); assert.deepEqual(d.scene.map(s => [s.tipo, s.posto]), [['grafico', 'destra'], ['tempo', 'sinistra']])
  d.scene[1].eventi[0].file = 'a.jpg'; applica(d, { fai: 'modifica', scena: 2, eventi: [{ data: '1901', titolo: 'Uno' }] }); assert.deepEqual(d.scene[1].eventi, [{ data: '1901', titolo: 'Uno', testo: '', file: 'a.jpg' }])
  const prima = JSON.stringify(d); for (const o of [{ scena: 1, tabella: 'boh' }, { scena: 2, forma: 'linee' }, { scena: 1, eventi: [{ data: '1', titolo: 'x' }] }]) assert.ok(applica(d, { fai: 'modifica', ...o }).errore); assert.equal(JSON.stringify(d), prima); assert.equal(riassunto(d)[0].forma, 'barre')
})
