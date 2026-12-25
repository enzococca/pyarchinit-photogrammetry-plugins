import test from 'node:test'
import assert from 'node:assert/strict'
import { Registra } from '../src/registra.js'

const traccia = () => ({ fermata: false, stop() { this.fermata = true }, addEventListener() {} })
const flusso = () => { const t = traccia(); return { t, getTracks: () => [t], getVideoTracks: () => [t], getAudioTracks: () => [t] } }
function mondo({ senzaClic = false, errore = false } = {}) {
  const salvati = [], stati = [], collegati = [], schermo = flusso(), voce = flusso()
  let bloccato = senzaClic
  class Finto { constructor(f, o) { this.f = f; this.o = o } start() { this.state = 'recording' } stop() { this.state = 'inactive'; this.ondataavailable({ data: new Blob(['abc']) }); this.onstop() } }
  const r = new Registra({
    cattura: async () => { if (bloccato) { bloccato = false; throw Object.assign(new Error('serve un clic'), { name: 'InvalidStateError' }) } if (errore) throw Object.assign(new Error('no'), { name: 'NotAllowedError' }); return schermo },
    microfono: async () => voce, Registratore: Finto,
    mixer: () => ({ collega: f => collegati.push(f), flusso: { getAudioTracks: () => [traccia()] }, chiudi() {} }),
    unisci: tracce => ({ tracce }), fotogramma: async () => new Blob(['png']),
    salva: async (nome, blob) => { salvati.push([nome, await blob.text()]); return { file: nome } },
    stato: s => stati.push(s), ora: () => new Date(2026, 11, 25, 18, 5, 9),
  })
  return { r, salvati, stati, collegati, schermo, voce }
}

test('registra con microfono e voce di Jarvis, poi salva un solo file', async () => {
  const m = mondo(), lui = flusso()
  m.r.sente(lui)
  assert.deepEqual(await m.r.registra(true), { registrazione: 'avviata' })
  assert.deepEqual(m.collegati, [m.voce, lui]); assert.equal(m.stati.at(-1), 'registro')
  assert.deepEqual(await m.r.registra(false), { salvata: 'jarvis-20261225-180509.webm' })
  assert.deepEqual(m.salvati, [['jarvis-20261225-180509.webm', 'abc']]); assert.ok(m.schermo.t.fermata && m.voce.t.fermata && !lui.t.fermata)
})

test('foto: un fotogramma, e la cattura si chiude', async () => {
  const m = mondo()
  assert.deepEqual(await m.r.foto(), { salvata: 'jarvis-20261225-180509.png' })
  assert.deepEqual(m.salvati, [['jarvis-20261225-180509.png', 'png']]); assert.ok(m.schermo.t.fermata)
})

test('chiesto a voce senza un clic: resta in attesa del tasto Avvia', async () => {
  const m = mondo({ senzaClic: true })
  assert.match((await m.r.registra(true)).nota, /Avvia/); assert.equal(m.stati.at(-1), 'attesa')
  assert.deepEqual(await m.r.conferma(), { registrazione: 'avviata' })
})

test('cattura rifiutata, o fermare senza registrare: lo dice', async () => {
  const m = mondo({ errore: true })
  assert.match((await m.r.registra(true)).errore, /cattura/)
  assert.match((await m.r.registra(false)).errore, /non sto registrando/i)
})
