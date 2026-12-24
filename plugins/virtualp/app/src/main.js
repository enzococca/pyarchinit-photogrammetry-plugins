import * as THREE from 'three'
import { api, crea, indirizzo } from './archivio.js'
import { aspetto } from './aspetto.js'
import { frasario } from './comandi-voce.js'
import { DueMani, UnaMano } from './gesti.js'
import { disegnaMani } from './mani-luce.js'
import { Puntatori } from './puntatori.js'
import { ScenaModello } from './scena-modello.js'
import { ScenaSchermate } from './scena-schermate.js'
import { Sfondo } from './sfondi.js'

const $ = id => document.getElementById(id)
const video = $('video'), tela = $('tela'), comandi = $('comandi')
const renderer = new THREE.WebGLRenderer({ canvas: tela, alpha: true, antialias: true })
renderer.shadowMap.enabled = true
renderer.toneMapping = THREE.ACESFilmicToneMapping
const misura = () => { renderer.setPixelRatio(Math.min(devicePixelRatio, 2)); renderer.setSize(innerWidth, innerHeight, false) }
addEventListener('resize', misura); misura()

const domanda = new URLSearchParams(location.search), anteprima = domanda.has('anteprima')
const puntatori = new Puntatori()
let look, sfondo, persona, testa, voce
let deck, id, scena = null, indice = -1, turno = 0

document.body.classList.toggle('anteprima', anteprima)

function avviso(testo, ms = 6000) {
  $('avviso').textContent = testo
  clearTimeout(avviso.t)
  if (ms) avviso.t = setTimeout(() => { $('avviso').textContent = '' }, ms)
}

async function vai(i) {
  if (i < 0 || i >= deck.scene.length || i === indice) return
  const mio = ++turno
  indice = i
  scena?.chiudi(); scena = null
  const dati = deck.scene[i]
  $('titolo').textContent = anteprima ? '' : dati.titolo ?? ''
  const url = file => indirizzo(id, file)
  const nuova = dati.tipo === 'modello'
    ? new ScenaModello(dati, { renderer, scheda: $('scheda'), filo: $('filo'), url, stile: look.stile, chiaro: look.chiaro })
    : new ScenaSchermate(dati, $('schermate'), url)
  pulsanti(nuova)
  try { await nuova.pronta() } catch (e) { console.error(e); if (mio === turno) avviso(e.message, 0); return }
  if (mio !== turno) { if (dati.tipo === 'modello') nuova.chiudi(); return }
  scena = nuova; insegna()
  if (nuova.mancanti?.length) avviso(`Proxy mancanti: ${nuova.mancanti.join(', ')}`)
}

// --- voce: le frasi possibili seguono la scena aperta
function insegna() { if (scena) voce?.impara(frasario(deck.scene.map(s => s.titolo), { tipo: deck.scene[indice].tipo, nomi: scena.nomi })) }
function dillo(testo, ms) { $('voce').textContent = testo; $('voce').classList.add('parla'); clearTimeout(dillo.t); dillo.t = setTimeout(() => { $('voce').textContent = ''; $('voce').classList.remove('parla') }, ms) }
function esegui([nome, v]) { // restituisce un testo solo se c'è qualcosa da spiegare
  if (nome === 'scena') {
    const n = v === '+1' ? indice + 1 : v === '-1' ? indice - 1 : v === -1 ? deck.scene.length - 1 : v
    if (n < 0 || n >= deck.scene.length) return v === '-1' ? 'Sei alla prima scena' : 'Sei all\'ultima scena'
    vai(n)
  } else if (nome === 'pulsanti') comandi.classList.toggle('nascosti', !v)
  else return scena?.voce(nome, v)
}

function pulsanti(s) {
  const voci = [['Indietro', () => vai(indice - 1), indice > 0 && !anteprima], ...s.comandi.map(c => [...c, true]), ['Avanti', () => vai(indice + 1), indice < deck.scene.length - 1 && !anteprima]]
  comandi.replaceChildren(...voci.filter(v => v[2]).map(([testo, fn]) => {
    const b = document.createElement('button')
    if (typeof testo === 'function') b.testo = testo; else b.textContent = testo
    b.dataset.hit = 'comando'
    b.addEventListener('click', () => { fn(); b.blur() })
    return b
  }))
}

// --- cosa c'è sotto il dito: i bersagli piccoli attirano il cursore della mano
function bersaglio(p) {
  let meglio = null, min = p.mano ? 30 : 0.5
  for (const el of document.querySelectorAll('[data-hit]')) {
    if (comandi.contains(el) && comandi.classList.contains('nascosti')) continue
    if (scena?.occupata && el.dataset.hit !== 'comando' && !el.closest('.grande')) continue // ciò che sta dietro la schermata grande
    const r = el.getBoundingClientRect()
    if (!r.width) continue
    let d = Math.hypot(Math.max(r.left - p.x, 0, p.x - r.right), Math.max(r.top - p.y, 0, p.y - r.bottom))
    if (d < 30 && el.dataset.hit === 'punto') d -= 1 // un punto vince sulla schermata che lo contiene
    if (d < min) { min = d; meglio = el }
  }
  return meglio
}

const stato = new Map() // id puntatore -> {el, da, fatto, pizzico, libero}
const due = new DueMani(), una = new UnaMano()
let gesto = { modo: null }, solo = { modo: null }
const ATTESA = 900 // ms di dito fermo su un comando per premerlo senza pizzico

const ANNUNCI = { modello: { esplodi: 'Smontato', costruisci: 'Ricostruzione', alto: 'Vista dall\'alto', basso: 'Vista dal basso' }, altro: { esplodi: 'Mostra tutte', costruisci: 'Chiudi tutte' } }
let annuncio = null

function interazione(ora) {
  const liberi = []
  document.querySelectorAll('.indicata').forEach(e => e.classList.remove('indicata'))
  comandi.querySelectorAll('button').forEach(b => {
    b.style.removeProperty('--attesa')
    if (b.testo && b.textContent !== b.testo()) b.textContent = b.testo()
  })
  gesto = scena?.dueMani && look.gesti === 'tutti' ? due.aggiorna(puntatori.viste, ora, scena.gesto) : { modo: null }
  if (gesto.modo || gesto.fine) scena.dueMani(gesto)
  if (gesto.modo === 'zoom' || gesto.modo === 'esplodi') { una.lascia(); solo = { modo: null }; stato.clear(); puntatori.fineFotogramma(); return } // le mani sono impegnate
  if (look.gesti !== 'tutti' || scena?.presa) { una.lascia(); solo = { modo: null } }
  else { solo = una.aggiorna(puntatori.viste, ora); if (solo.azione) { annuncio = { testo: ANNUNCI[deck.scene[indice].tipo === 'modello' ? 'modello' : 'altro'][solo.azione], fino: ora + 1300 } } scena?.unaMano?.(solo) }
  for (const id of stato.keys()) if (!puntatori.attivi.has(id)) stato.delete(id)
  for (const q of puntatori.attivi.values()) {
    const p = q.mano && !q.testa && look.gesti === 'indice' ? { ...q, pizzico: false } : q
    const s = stato.get(p.id) ?? { el: null, da: ora, fatto: false, pizzico: false, libero: false }
    stato.set(p.id, s)
    const premuto = p.pizzico && !s.pizzico
    s.pizzico = p.pizzico
    if (!p.pizzico) s.libero = false
    if (s.libero) { liberi.push(p); continue } // sta tenendo il modello: i comandi non lo interrompono
    const el = bersaglio(p)
    if (el !== s.el) { s.el = el; s.da = ora; s.fatto = false }
    if (!el) { if (premuto) s.libero = true; if (premuto || !p.pizzico) liberi.push(p); continue }
    el.classList.add('indicata')
    const ms = ora - s.da
    if (el.dataset.hit === 'comando') {
      if (!p.mano) continue // il mouse usa il clic normale
      if (!s.fatto) el.style.setProperty('--attesa', Math.min(1, ms / ATTESA))
      if (!s.fatto && (premuto || ms > ATTESA)) { s.fatto = true; el.click() }
    } else {
      scena?.indica?.(el, ms)
      if (premuto) scena?.premi?.(el)
    }
  }
  scena?.puntatori?.(liberi, ora)
  puntatori.fineFotogramma()
}

function cursori() {
  const insieme = gesto.modo && puntatori.viste.length > 1 ? puntatori.viste : null, box = $('cursori')
  const mani = insieme ? insieme.map(m => ({ x: m.px, y: m.py, pizzico: gesto.modo === 'zoom' }))
    : [...puntatori.attivi.values()].filter(p => p.mano)
  const nota = $('gesto')
  nota.textContent = gesto.modo === 'zoom' && scena.zoom ? `Zoom ${Math.round(scena.zoom * 100)}%`
    : gesto.modo === 'esplodi' ? (scena.apertoA !== undefined ? `Smontato al ${Math.round(scena.apertoA * 100)}%` : 'Allontana o avvicina') : ''
  const mia = !insieme && puntatori.viste.find(m => m.id === solo.id), modello = scena?.apertoA !== undefined
  if (mia) {
    nota.textContent = annuncio?.testo && performance.now() < annuncio.fino ? annuncio.testo
      : solo.modo === 'pugno' ? (modello ? 'Tieni chiuso: ricostruisce. Apri: smonta' : 'Tieni chiuso: chiude. Apri: mostra tutte') : !modello ? '' : solo.modo === 'sposta' ? 'Sposta' : solo.modo === 'gira' ? 'Gira' : ''
    nota.style.left = `${Math.min(innerWidth - 200, Math.max(200, mia.x))}px`; nota.style.top = `${Math.max(40, mia.y - mia.palmo * 1.5)}px`
  }
  nota.style.setProperty('--attesa', mia && solo.modo === 'pugno' ? solo.attesa : 0)
  if (insieme) { nota.style.left = `${(mani[0].x + mani[1].x) / 2}px`; nota.style.top = `${(mani[0].y + mani[1].y) / 2}px` }
  while (box.children.length < mani.length) box.append(Object.assign(document.createElement('div'), { className: 'cursore' }))
  while (box.children.length > mani.length) box.lastChild.remove()
  mani.forEach((p, i) => { const c = box.children[i]; c.style.left = `${p.x}px`; c.style.top = `${p.y}px`; c.classList.toggle('pizzico', !!p.pizzico); c.classList.toggle('info', !!p.info) })
}

let prima = performance.now()
function ciclo(ora) {
  const dt = Math.min(0.05, (ora - prima) / 1000); prima = ora
  sfondo.disegna(ora)
  try { persona?.(ora) } catch (e) { console.error(e); persona = null; avviso('Il ritaglio della persona si è fermato. Ricarica la pagina per riprovare.', 10000) }
  testa?.passo(ora)
  if (testa && scena && look.testa === 'prospettiva') scena.sguardoTesta = testa
  interazione(ora); cursori(); disegnaMani($('mani'), look.stile, puntatori.viste, gesto, ora, look.chiaro); scena?.aggiorna(ora, dt)
}

addEventListener('keydown', e => {
  if (!deck || e.metaKey || e.ctrlKey || e.altKey) return
  if (e.target.closest?.('button') && (e.key === ' ' || e.key === 'Enter')) return
  const k = e.key.toLowerCase()
  if (k === 'arrowright' || k === 'pagedown' || k === ' ') { e.preventDefault(); if (scena && !scena.avanti()) vai(indice + 1) }
  else if (k === 'arrowleft' || k === 'pageup') vai(indice - 1)
  else if (k === 'escape' && !document.fullscreenElement && !anteprima) location.href = domanda.get('p') ? `/costruttore.html?p=${id}&scena=${indice}` : '/'
  else if (k === 't') { testa?.centra(); if (testa) avviso('Guarda dritto davanti a te per un secondo.', 1500) }
  else if (k === 'h') comandi.classList.toggle('nascosti')
  else if (k === 's') scena?.alterna?.()
  else if (k === 'g' && scena?.voce) scena.voce('ruota', scena.rotazione ? 0 : 1)
  else if (k === 'v' && voce) { const si = voce.alterna(); $('voce').classList.toggle('muta', !si); dillo(si ? 'Ascolto' : 'Voce sospesa', 1500) }
  else if (k === 'c') scena?.costruisci?.()
  else if (k === 'r') scena?.reset()
  else if (k === 'f') document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen()
})
addEventListener('wheel', e => scena?.rotella?.(e.deltaY), { passive: true })

async function avvia(quale, webcam, prima = 0) {
  $('avvio').querySelectorAll('button').forEach(b => { b.disabled = true })
  try { deck = await api('GET', `presentazioni/${quale}`); id = quale } catch (e) { avviso(`La presentazione non si apre: ${e.message}`, 0); elenco(); return }
  if (!deck.scene.length) { avviso('Questa presentazione è ancora vuota: aggiungi una scena con "Modifica".'); elenco(); return }
  document.title = deck.titolo
  look = aspetto(deck)
  document.body.dataset.stile = look.stile; document.body.dataset.sfondo = look.sfondo; document.body.classList.toggle('chiaro', look.chiaro)
  sfondo = new Sfondo($('sfondo'), look.sfondo, deck.sfondoFile && indirizzo(id, deck.sfondoFile))
  let acceso = false
  if (webcam) {
    try {
      video.srcObject = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30 } }, audio: false })
      await video.play(); acceso = true
    } catch (e) { console.error(e); avviso('La webcam non è disponibile: controlla il permesso della fotocamera nel browser. Intanto puoi usare il mouse.', 10000) }
  }
  document.body.classList.toggle('senza-video', !acceso)
  // finché il ritaglio non è pronto la stanza non si vede: chi sceglie uno sfondo non vuole mostrarla
  document.body.classList.toggle('ritaglia', acceso && look.ritaglia)
  $('avvio').remove()
  puntatori.mouse(document.body)
  renderer.setAnimationLoop(ciclo)
  vai(Math.min(prima, deck.scene.length - 1))
  if (acceso && look.ritaglia) {
    import('./persona.js').then(m => m.ritaglia(video, $('persona'), { ologramma: look.persona === 'ologramma', tinta: { codice: [0.2, 1, 0.5], spazio: [0.62, 0.7, 1] }[look.stile] ?? [0.35, 0.85, 1] }))
      .then(f => { persona = f }).catch(e => { console.error(e); avviso('Lo sfondo non riesce a ritagliarti dal video. Nel costruttore scegli "La tua stanza".', 0) })
  }
  if (look.voce !== 'no' && !anteprima) {
    $('voce').hidden = false; dillo('Preparo la voce…', 60000)
    import('./voce.js').then(m => m.ascolta({ modo: look.voce, esegui, dillo })).then(v => { voce = v; insegna(); dillo(look.voce === 'parola' ? 'Di\' "computer" e un comando' : 'Ascolto i comandi', 3500) })
      .catch(e => { console.error(e); $('voce').hidden = true; avviso('I comandi vocali non sono partiti: controlla il permesso del microfono nel browser. Mani e tasti funzionano.', 10000) })
  }
  if (acceso && look.testa !== 'no') import('./testa.js').then(m => m.seguiTesta(video, puntatori, look.testa)).then(t => { testa = t }).catch(e => { console.error(e); avviso('Il riconoscimento della testa non è partito. Mani e mouse funzionano.', 10000) })
  if (acceso) puntatori.mani(video).catch(e => { console.error(e); avviso('Il riconoscimento delle mani non è partito. Mouse e tastiera funzionano.', 10000) })
}
// --- pagina iniziale: l'elenco delle presentazioni
async function elenco() {
  const lista = $('elenco')
  let voci
  try { voci = await api('GET', 'presentazioni') } catch (e) { lista.replaceChildren(crea('p', { textContent: e.message })); return }
  if (!voci.length) lista.replaceChildren(crea('p', { textContent: 'Non c\'è ancora nessuna presentazione. Creane una per cominciare.' }))
  else lista.replaceChildren(...voci.map(v => {
    const elimina = crea('button', { className: 'secondario', textContent: 'Elimina', onclick: async () => {
      if (!elimina.sicuro) { elimina.sicuro = true; elimina.textContent = 'Confermi?'; setTimeout(() => { elimina.sicuro = false; elimina.textContent = 'Elimina' }, 3000); return }
      await fai(() => api('DELETE', `presentazioni/${v.id}`)); avviso(`"${v.titolo}" è nella cartella presentazioni/.cestino`); elenco()
    } })
    return crea('li', {},
      crea('div', {}, crea('strong', { textContent: v.titolo }), crea('small', { textContent: v.scene === 1 ? '1 scena' : `${v.scene} scene` })),
      crea('button', { textContent: 'Presenta', onclick: () => avvia(v.id, true) }),
      crea('button', { className: 'secondario', textContent: 'Prova con il mouse', onclick: () => avvia(v.id, false) }),
      crea('a', { className: 'secondario', textContent: 'Modifica', href: `/costruttore.html?p=${v.id}` }),
      crea('button', { className: 'secondario', textContent: 'Duplica', onclick: async () => { await fai(() => api('POST', `presentazioni/${v.id}/duplica`)); elenco() } }), elimina)
  }))
}
async function fai(fn) { try { return await fn() } catch (e) { avviso(e.message) } }
$('nuova').addEventListener('click', async () => {
  const n = await fai(() => api('POST', 'presentazioni', { titolo: 'Nuova presentazione' }))
  if (n) location.href = `/costruttore.html?p=${n.id}&nuova=1`
})

// il costruttore apre direttamente una scena: ?p=<id>&scena=<n>&modo=webcam|mouse
if (domanda.get('p')) avvia(domanda.get('p'), domanda.get('modo') === 'webcam', +domanda.get('scena') || 0)
else elenco()
if (import.meta.env.DEV) window.__vp = { get scena() { return scena }, get indice() { return indice }, puntatori }
