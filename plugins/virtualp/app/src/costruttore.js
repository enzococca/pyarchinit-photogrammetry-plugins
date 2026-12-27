import { api, crea, indirizzo } from './archivio.js'
import { BOZZE } from './bozze.js'
import { pannelloConfronto, pannelloGrafico, pannelloTempo, pannelloVideo, sceltaPezzi } from './costruttore-scene.js'
import { elencoTappe, luoghiVicini, ortofoto, rigaTappa } from './costruttore-mappa.js'
import { comandiJarvis } from './jarvis-comandi.js'
import { applica, contestoCostruttore, COSTRUISCE, riassunto, rivedi } from './jarvis-costruttore.js'
import { trovaTappe } from './luoghi.js'
import { generi } from './raccolta.js'
import { cercaWeb } from './ricerche.js'
import { PRESENZE, COSA_FANNO, DENTRO_FANNO, GESTI, SFONDI, STILI, TESTA, VOCE, aspetto } from './aspetto.js'
import { allegati, copertina, filmato, immagine, modello, piante, slide } from './importa.js'
import { unitaDellaScena } from './modello-dati.js'
import { Documento } from './documento.js'
import { PDF, VIDEO, genere } from './media.js'
import { unitaDellaPianta } from './pianta.js'
import { SLIDE, giro } from './scena-schermate.js'
import { Sfondo } from './sfondi.js'
import { lavagna } from './lavagna.js'
import { leggiTabella } from './tabella.js'

const $ = q => document.getElementById(q)
const domanda = new URLSearchParams(location.search), id = domanda.get('p'), palco = $('palco'), strato = $('strato'), pannello = $('pannello')
let dati, i = +domanda.get('scena') || 0 // scena aperta
let voce = null, punto = null, note = false, vestito = false // schermata scelta, punto scelto, vista "note sull'immagine"
const scena = () => dati.scene[i], url = f => indirizzo(id, f)
const limita = (v, a, b) => Math.min(b, Math.max(a, v)), tondo = v => Math.round(v * 10) / 10

// --- salvataggio automatico e Annulla

let salvo, passato = [], ultimo, fila = Promise.resolve()
function cambiato({ ridisegna = false } = {}) {
  const ora = JSON.stringify(dati)
  if (ora === ultimo.testo) return
  if (performance.now() - ultimo.quando > 700 || ridisegna) passato.push(ultimo.testo) // le lettere scritte di seguito sono un passo solo
  if (passato.length > 100) passato.shift()
  ultimo = { testo: ora, quando: performance.now() }
  $('annulla').disabled = false
  stato('Salvo…'); clearTimeout(salvo); salvo = setTimeout(salva, 400)
  if (ridisegna) tutto(); else elencoScene()
}
function salva() {
  clearTimeout(salvo); salvo = null
  const testo = ultimo.testo
  return (fila = fila.then(async () => {
    try { await api('PUT', `presentazioni/${id}`, new Blob([testo])); if (testo === ultimo.testo) stato('Salvato') }
    catch (e) { stato('Non salvato', true); avviso(e.message); salvo = setTimeout(salva, 5000) }
  }))
}
function stato(t, male = false) { $('stato').textContent = t; $('stato').classList.toggle('male', male) }
function avviso(t, ms = 8000) { $('avviso').textContent = t; clearTimeout(avviso.t); if (ms) avviso.t = setTimeout(() => { $('avviso').textContent = '' }, ms) }
addEventListener('beforeunload', e => { if (salvo) { salva(); e.preventDefault() } })
function annulla() {
  const p = passato.pop(); if (!p) return
  dati = JSON.parse(p); ultimo = { testo: p, quando: 0 }; i = limita(i, 0, Math.max(0, dati.scene.length - 1)); voce = punto = null; note = false
  $('annulla').disabled = !passato.length; $('nome').value = dati.titolo; salva(); tutto()
}
async function occupato(fn) { // importazioni: si racconta l'avanzamento e si blocca il resto
  document.body.inert = true
  try { await fn(t => avviso(t, 0)); avviso('') } catch (e) { console.error(e); avviso(e.message, 12000) } finally { document.body.inert = false }
}

function scegliFile({ accept, multiple = false, cartella = false }) {
  return new Promise(ok => {
    const f = crea('input', { type: 'file', multiple }); if (accept) f.accept = accept
    if (cartella) f.webkitdirectory = true
    f.addEventListener('change', () => ok([...f.files])); f.addEventListener('cancel', () => ok([])); f.click()
  })
}

// --- scene

const TIPI = { schermate: 'Schermate intorno a te', slide: 'Slide o immagine grande', modello: 'Modello 3D', pianta: 'Piante per fasi', mappa: 'Mappa, dalla regione al luogo', confronto: 'Confronto prima e dopo', tempo: 'Linea del tempo', grafico: 'Grafico o numeri' }
function aggiungi(...nuove) {
  const dove = dati.scene.length ? i + 1 : 0
  dati.scene.splice(dove, 0, ...nuove); i = dove; vestito = false; voce = punto = null; note = false
  cambiato({ ridisegna: true })
}
function vaiA(n) { i = n; vestito = false; voce = punto = null; note = false; tutto() }
function sposta(da, a) {
  if (a < 0 || a >= dati.scene.length || da === a) return
  dati.scene.splice(a, 0, ...dati.scene.splice(da, 1)); i = a; cambiato({ ridisegna: true })
}

function elencoScene() {
  $('scene').replaceChildren(...dati.scene.map((s, n) => {
    const mini = crea('div', { className: 'mini' })
    if (s.righe) mini.append(lavagna(s))
    if (s.tipo === 'grafico' || s.tipo === 'tempo' || (s.tipo === 'confronto' && !s.prima?.file)) mini.textContent = { grafico: 'Grafico', tempo: 'Linea del tempo', confronto: 'Prima e dopo' }[s.tipo]
    if (VIDEO.test(s.file ?? '')) mini.textContent = 'Video'
    const foto = s.tipo === 'confronto' ? [s.prima, s.dopo].flatMap((v, k) => (v?.file ? [{ file: v.file, x: k ? 74 : 26, y: 50, larghezza: 46 }] : [])) : s.tipo === 'slide' ? (s.file && !VIDEO.test(s.file) ? [{ file: s.file, x: SLIDE[s.posto][0], y: 50, larghezza: SLIDE[s.posto][2] }] : []) : s.schermate ?? []
    mini.append(...foto.map(f => { const m = crea('img', { src: url(f.file), alt: '', draggable: false }); Object.assign(m.style, { left: `${f.x}%`, top: `${f.y}%`, width: `${f.larghezza}%` }); return m }))
    if (s.tipo === 'modello') mini.textContent = s.parti ? (s.parti.length === 1 ? '3D, un pezzo' : `3D, ${s.parti.length} pezzi`) : '3D'
    if (s.tipo === 'mappa') mini.textContent = 'Mappa'
    if (s.tipo === 'pianta') mini.textContent = 'Pianta'
    const li = crea('li', { className: n === i ? 'scelta' : '', draggable: true, tabIndex: 0,
      onclick: () => { if (n !== i) vaiA(n) }, onkeydown: e => { if (e.key === 'Enter' && e.target === li) vaiA(n) },
      ondragstart: e => { e.dataTransfer.setData('text/scena', String(n)); e.dataTransfer.effectAllowed = 'move' },
      ondragover: e => { if (e.dataTransfer.types.includes('text/scena')) { e.preventDefault(); li.classList.add('sopra') } }, ondragleave: () => li.classList.remove('sopra'),
      ondrop: e => { const da = e.dataTransfer.getData('text/scena'); li.classList.remove('sopra'); if (da !== '') { e.preventDefault(); sposta(+da, n) } },
    }, mini, crea('span', { textContent: s.titolo || TIPI[s.tipo] }), crea('div', { className: 'sposta' },
      crea('button', { textContent: 'Su', disabled: n === 0, onclick: e => { e.stopPropagation(); sposta(n, n - 1) } }),
      crea('button', { textContent: 'Giù', disabled: n === dati.scene.length - 1, onclick: e => { e.stopPropagation(); sposta(n, n + 1) } }),
      crea('button', { textContent: 'Duplica', onclick: e => { e.stopPropagation(); dati.scene.splice(n + 1, 0, structuredClone(s)); i = n + 1; voce = punto = null; note = false; cambiato({ ridisegna: true }) } }),
      crea('button', { textContent: 'Elimina', onclick: e => { e.stopPropagation(); dati.scene.splice(n, 1); i = limita(i, 0, Math.max(0, dati.scene.length - 1)); voce = punto = null; note = false; cambiato({ ridisegna: true }); avviso('Scena eliminata. Con Annulla la recuperi.', 4000) } })))
    return li
  }))
}

const nuovaTesto = () => { aggiungi({ tipo: 'slide', titolo: '', righe: [], posto: 'destra' }); pannello.querySelector('input')?.focus() }
const nuovaSchermate = () => aggiungi({ tipo: 'schermate', titolo: '', schermate: [] })
async function nuovaSlide() {
  const [f] = await scegliFile({ accept: 'image/*' })
  if (f) await occupato(async dillo => { dillo('Copio l\'immagine…'); const m = await immagine(id, f); aggiungi({ tipo: 'slide', titolo: m.titolo, file: m.file, posto: 'destra', punti: [] }) })
}
async function nuovoVideo() {
  const [f] = await scegliFile({ accept: 'video/mp4,video/webm,.m4v' })
  if (f) await occupato(async dillo => { dillo('Copio il video…'); aggiungi({ tipo: 'slide', ...await filmato(id, f), posto: 'destra' }) })
}
const nuovoGrafico = () => aggiungi({ tipo: 'grafico', titolo: '', forma: 'colonne', tabella: 'Voce;Valore\nPrima;10\nSeconda;18\nTerza;7', unita: '', fonte: 'Numeri di esempio: sostituiscili con i tuoi', posto: 'destra' })
const nuovoTempo = () => aggiungi({ tipo: 'tempo', titolo: '', posto: 'sinistra', eventi: [{ data: '2000', titolo: 'Primo evento', testo: '' }, { data: '2010', titolo: 'Secondo evento', testo: '' }] })
async function nuovoConfronto() {
  const files = (await scegliFile({ accept: 'image/*', multiple: true })).slice(0, 2)
  if (files.length) await occupato(async dillo => { dillo('Copio le immagini…'); const m = []; for (const f of files) m.push(await immagine(id, f)); aggiungi({ tipo: 'confronto', titolo: '', posto: 'destra', prima: { file: m[0].file, titolo: 'Prima' }, dopo: m[1] ? { file: m[1].file, titolo: 'Dopo' } : { titolo: 'Dopo' } }) })
}
async function modelloUnico() { // un oggetto, un edificio, un pezzo di macchina: un file solo, diviso nei suoi pezzi
  const [f] = await scegliFile({ accept: '.glb,.gltf,.obj,.stl,.ply,.fbx' })
  if (f) await occupato(async dillo => {
    const m = await (await import('./modello-importa.js')).modelloUnico(id, f, dillo); aggiungi({ tipo: 'modello', titolo: m.titolo, progetto: m.progetto, parti: m.parti, posto: 'sinistra', unico: true, entra: false })
    setTimeout(() => avviso(m.parti.length > 1 ? `${m.parti.length} pezzi: a destra scrivi nome e descrizione di ognuno.` : 'Il file è un pezzo solo: si gira e si misura, ma non si smonta.'), 50)
  })
}
async function nuovoModello() {
  const files = await scegliFile({ cartella: true })
  if (files.length) await occupato(async dillo => {
    const m = await modello(id, files, dillo)
    aggiungi({ tipo: 'modello', titolo: m.titolo, progetto: m.progetto, parti: m.parti, posto: 'sinistra' })
    if (m.foto.length) { const s = scena(); unisci(s, await allegati(id, m.foto, await unitaDi(s), null, dillo)); cambiato({ ridisegna: true }) }
    if (!m.conSchede) setTimeout(() => avviso('Nella cartella non c\'è un em.json: scrivi tu le informazioni di ogni parte, qui a destra.'), 50)
  })
}
const nuovaMappa = () => { aggiungi({ tipo: 'mappa', titolo: '', tappe: [], posto: 'sinistra' }); pannello.querySelector('input')?.focus() }
async function nuovaPianta() {
  const files = await scegliFile({ accept: '.geojson,.json,image/*', multiple: true })
  if (files.length) await occupato(async dillo => {
    const m = await piante(id, files, dillo); aggiungi({ tipo: 'pianta', titolo: m.titolo, progetto: m.progetto, posto: 'sinistra' })
    setTimeout(() => avviso(`${m.unita} unità in ${m.fasi === 1 ? 'una fase' : `${m.fasi} fasi`}.${m.fasi === 1 ? ' Per dividerle servono i campi periodo e fase, oppure un file per ogni fase.' : ''}`), 50)
  })
}

// --- foto e video delle unità
const unitaDi = async s => {
  const leggi = f => fetch(url(`${s.progetto}/${f}`)).then(r => (r.ok ? r.json() : null)).catch(() => null)
  if (s.tipo !== 'pianta') return unitaDellaScena(await leggi('em.json'), { parti: s.parti }).unita
  const p = await leggi('pianta.json'); return p ? unitaDellaPianta(p, { ...s, schede: null }) : []
}
function unisci(s, { media, senza }) {
  for (const [nome, voci] of Object.entries(media)) ((s.media ??= {})[nome] ??= []).push(...voci)
  if (senza.length) setTimeout(() => avviso(`Non so a quale unità appartengono: ${senza.slice(0, 5).join(', ')}${senza.length > 5 ? ` e altri ${senza.length - 5}` : ''}. Aggiungili dalla loro scheda.`, 15000), 50)
}
async function allega(s, unita, a, cartella = false) {
  const files = await scegliFile(cartella ? { cartella } : { accept: 'image/*,video/mp4,video/webm,application/pdf', multiple: true })
  if (files.length) await occupato(async dillo => { const e = await allegati(id, files, unita, a, dillo); unisci(s, e); if (a) aperta = a; cambiato({ ridisegna: true }) })
}
let aperta = null // la parte che resta aperta nel pannello mentre le si aggiungono foto

async function importaSlide(file) {
  const f = file ?? (await scegliFile({ accept: '.pptx,.ppt,.odp,.pdf' }))[0]
  if (f) await occupato(async dillo => { const s = await slide(id, f, dillo); aggiungi(...s) })
}
$('aggiungi').append(crea('p', { textContent: 'Aggiungi una scena' }),
  crea('button', { textContent: TIPI.schermate, onclick: nuovaSchermate }), crea('button', { textContent: TIPI.slide, onclick: nuovaSlide }), crea('button', { textContent: 'Slide di testo', onclick: nuovaTesto }),
  crea('button', { textContent: 'Video', onclick: nuovoVideo }), crea('button', { textContent: TIPI.confronto, onclick: nuovoConfronto }), crea('button', { textContent: TIPI.tempo, onclick: nuovoTempo }), crea('button', { textContent: TIPI.grafico, onclick: nuovoGrafico }),
  crea('button', { textContent: 'Modello 3D, da un file', onclick: modelloUnico }), crea('button', { textContent: 'Modello 3D, da una cartella', title: 'Una cartella con un file .glb per pezzo, come quelle di pyarchinit-photogrammetry', onclick: nuovoModello }), crea('button', { textContent: TIPI.pianta, onclick: nuovaPianta }), crea('button', { textContent: TIPI.mappa, onclick: nuovaMappa }), crea('button', { textContent: 'Importa PowerPoint o PDF', onclick: () => importaSlide() }))

// --- immagini sul palco

const LIBERI = [[16, 30], [84, 30], [16, 70], [84, 70], [50, 14]]
async function aggiungiImmagini(files, dove) {
  const s = scena(); if (!files.length || s?.tipo !== 'schermate') return
  await occupato(async dillo => {
    for (const [n, f] of files.entries()) {
      dillo(`Copio l'immagine ${n + 1} di ${files.length}…`)
      const m = await immagine(id, f)
      const [x, y] = dove ? [limita(dove[0] + n * 4, 5, 95), limita(dove[1] + n * 4, 5, 95)] : LIBERI.find(([x, y]) => !s.schermate.some(v => Math.hypot(v.x - x, v.y - y) < 12)) ?? [30 + (s.schermate.length * 7) % 40, 50]
      // le immagini verticali entrano più strette; quella sopra la testa più piccola
      s.schermate.push({ file: m.file, titolo: m.titolo, testo: '', x: tondo(x), y: tondo(y), larghezza: tondo((x > 35 && x < 65 && y < 30 ? 15 : 25) * Math.min(1, m.proporzione / 1.4)), punti: [] })
    }
    voce = s.schermate.length - 1; punto = null; note = false; cambiato({ ridisegna: true })
  })
}
const inPalco = e => { const r = palco.getBoundingClientRect(); return [((e.clientX - r.left) / r.width) * 100, ((e.clientY - r.top) / r.height) * 100] }
palco.addEventListener('dragover', e => { if (e.dataTransfer.types.includes('Files')) { e.preventDefault(); palco.classList.add('trascina') } })
palco.addEventListener('dragleave', () => palco.classList.remove('trascina'))
addEventListener('dragover', e => { if (e.dataTransfer.types.includes('Files')) e.preventDefault() }) // un file lasciato fuori non deve aprirsi al posto dell'app
addEventListener('drop', e => {
  if (!e.dataTransfer.files.length) return
  e.preventDefault(); palco.classList.remove('trascina')
  const files = [...e.dataTransfer.files], foto = files.filter(f => f.type.startsWith('image/')), doc = files.find(f => /\.(pptx?|odp|pdf)$/i.test(f.name))
  if (doc) importaSlide(doc)
  else if (foto.length) { if (scena()?.tipo !== 'schermate') nuovaSchermate(); aggiungiImmagini(foto, palco.contains(e.target) ? inPalco(e) : null) }
  else avviso('Qui puoi trascinare immagini, PowerPoint o PDF. Per un modello 3D usa il pulsante "Modello 3D".')
})
addEventListener('paste', e => {
  const foto = [...e.clipboardData.files].filter(f => f.type.startsWith('image/')); if (!foto.length) return
  e.preventDefault(); if (scena()?.tipo !== 'schermate') nuovaSchermate(); aggiungiImmagini(foto)
})

// trascinamento comune a schermate, maniglie e punti
function trascina(el, muovi, fine) {
  el.addEventListener('pointerdown', e => {
    if (e.button !== 0) return
    e.stopPropagation(); e.preventDefault(); document.activeElement?.blur?.(); el.setPointerCapture(e.pointerId)
    let mosso = false; const x0 = e.clientX, y0 = e.clientY, inizio = muovi(null)
    const m = ev => { if (!mosso && Math.hypot(ev.clientX - x0, ev.clientY - y0) < 4) return; mosso = true; muovi(inizio, ev.clientX - x0, ev.clientY - y0) }
    const su = () => { el.removeEventListener('pointermove', m); el.removeEventListener('pointerup', su); el.removeEventListener('pointercancel', su); fine(mosso) }
    el.addEventListener('pointermove', m); el.addEventListener('pointerup', su); el.addEventListener('pointercancel', su)
  })
}

const sagoma = x => { const d = crea('div'); d.innerHTML = '<svg class="sagoma" viewBox="0 0 200 220" aria-hidden="true"><path d="M100 12c25 0 40 19 40 46 0 20-8 36-20 45v14c0 8 6 12 16 15 34 9 58 22 60 88H4c2-66 26-79 60-88 10-3 16-7 16-15v-14C68 94 60 78 60 58c0-27 15-46 40-46z"/></svg>'; d.firstChild.style.left = `${x}%`; return d.firstChild }
const didascalia = (t, s) => crea('div', {}, crea('b', { textContent: t }), crea('small', { textContent: s ?? '' }))
const vuoto = (testo, ...azioni) => crea('div', { className: 'vuoto' }, crea('p', { textContent: testo }), ...azioni)
const conPunti = () => (VIDEO.test(scena()?.file ?? '') ? null : scena()?.tipo === 'slide' ? scena() : scena()?.schermate?.[voce])

function disegna() {
  const s = scena(), aiuto = $('aiuto'); aiuto.textContent = ''
  const vecchio = palco.querySelector('iframe')
  if (!s) {
    strato.replaceChildren(sagoma(50), vuoto('Da dove vuoi cominciare?', crea('button', { textContent: 'Importa PowerPoint o PDF', onclick: () => importaSlide() }), crea('button', { textContent: TIPI.schermate, onclick: nuovaSchermate }), crea('button', { textContent: 'Modello 3D, da un file', onclick: modelloUnico })))
    aiuto.textContent = 'A destra trovi le bozze per cominciare. Puoi anche trascinare qui le tue immagini o un file PowerPoint.'; return
  }
  if (s.tipo === 'mappa' && !s.tappe.length) { vecchio?.remove(); strato.replaceChildren(sagoma(50), vuoto('Scrivi a destra i luoghi, dal più grande al più piccolo.')); return }
  const manca = s.tipo === 'confronto' && !(s.prima?.file && s.dopo?.file) ? 'Scegli a destra le due immagini da confrontare.' : s.tipo === 'tempo' && !s.eventi?.length ? 'Aggiungi a destra il primo evento.' : s.tipo === 'grafico' && leggiTabella(s.tabella).errore ? 'Scrivi o incolla la tabella qui a destra.' : ''
  if (manca) { vecchio?.remove(); strato.replaceChildren(sagoma(50), vuoto(manca)); return }
  if (['modello', 'pianta', 'mappa', 'grafico', 'tempo', 'confronto'].includes(s.tipo) || VIDEO.test(s.file ?? '')) { // il modello si vede e si prova com'è in scena
    const chiave = JSON.stringify([i, { ...s, titolo: '', appunti: '' }, dati.stile, dati.sfondo, dati.sfondoFile])
    if (vecchio?.chiave !== chiave) {
      const f = crea('iframe', { title: 'Anteprima del modello' }); f.chiave = chiave; strato.replaceChildren(f)
      const n = i; clearTimeout(salvo); salva().then(() => { if (f.isConnected) f.src = `/?p=${id}&scena=${n}&modo=mouse&anteprima=1` })
    }
    aiuto.textContent = 'Anteprima vera: passa sui pezzi, trascinali, prova Smonta e Ricostruisci.'; if (s.tipo === 'pianta') aiuto.textContent = 'Anteprima vera: passa sulle US, scegli una fase, prova Smonta.'; if (s.tipo === 'mappa') aiuto.textContent = 'Anteprima vera: trascina la mappa, prova Più vicino e Intorno.';
    const altro = { grafico: 'passa sui dati, prova Tabella.', tempo: 'passa sugli eventi, prova Evento dopo.', confronto: 'trascina il cursore da un lato all\'altro.', slide: 'prova Avvia e Da capo.' }[s.tipo]; if (altro) aiuto.textContent = `Anteprima vera: ${altro}`; return
  }
  if (note) return disegnaNote(aiuto)
  if (s.tipo === 'slide') {
    const [x, y, l] = SLIDE[s.posto]
    const el = crea('div', { className: 'schermata slide' }, crea('div', { className: 'quadro' }, s.file ? crea('img', { src: url(s.file), alt: s.titolo }) : lavagna(s)))
    Object.assign(el.style, { left: `${x}%`, top: `${y}%` }); el.style.setProperty('--larghezza', l)
    if (s.file) el.addEventListener('dblclick', () => { note = true; tutto() })
    strato.replaceChildren(sagoma(s.posto === 'destra' ? 18 : s.posto === 'sinistra' ? 82 : 50), el)
    aiuto.textContent = s.posto === 'centro' ? 'La slide ti copre: usala quando conta solo l\'immagine.' : `In video mettiti un po' a ${s.posto === 'destra' ? 'sinistra' : 'destra'}, come la sagoma.`; return
  }
  strato.replaceChildren(sagoma(50), ...s.schermate.map((v, n) => {
    const el = crea('div', { className: `schermata${n === voce ? ' scelta' : ''}` }, crea('div', { className: 'quadro' }, crea('img', { src: url(v.file), alt: v.titolo })),
      crea('div', { className: 'testo' }, crea('i', { className: 'segnale' }), didascalia(v.titolo, v.testo)))
    const metti = () => { el.style.left = `${v.x}%`; el.style.top = `${v.y}%`; el.style.setProperty('--larghezza', v.larghezza); el.style.setProperty('--giro', `${giro(v.x)}deg`) }
    metti(); el.metti = metti
    trascina(el, (da, dx, dy) => { if (!da) return { x: v.x, y: v.y }; v.x = tondo(limita(da.x + (dx / palco.clientWidth) * 100, 3, 97)); v.y = tondo(limita(da.y + (dy / palco.clientHeight) * 100, 3, 97)); metti() },
      mosso => { const altra = voce !== n; voce = n; if (mosso) cambiato({ ridisegna: true }); else if (altra) tutto() })
    el.addEventListener('dblclick', () => { voce = n; note = true; punto = null; tutto() })
    if (n === voce) {
      const m = crea('div', { className: 'maniglia', title: 'Trascina per ridimensionare' })
      trascina(m, (da, dx) => { if (da === null) return v.larghezza; v.larghezza = tondo(limita(da + (dx / palco.clientWidth) * 200, 8, 60)); metti() }, mosso => mosso && cambiato({ ridisegna: true }))
      el.append(m)
    }
    return el
  }))
  if (!s.schermate.length) strato.append(vuoto('Trascina qui le immagini, incollale con Cmd+V, oppure', crea('button', { textContent: 'Scegli le immagini', onclick: async () => aggiungiImmagini(await scegliFile({ accept: 'image/*', multiple: true })) })))
  else aiuto.textContent = 'Trascina per spostare. Doppio clic su un\'immagine per aggiungere le note da indicare.'
}

function disegnaNote(aiuto) {
  const v = conPunti(), foglio = crea('div', { className: 'foglio' }, crea('img', { src: url(v.file), alt: v.titolo, draggable: false }))
  v.punti ??= []
  foglio.append(...v.punti.map((p, n) => {
    const el = crea('div', { className: `punto${n === punto ? ' scelta' : ''}` }, crea('span', {}, ...didascalia(p.titolo || 'Nota senza titolo', p.testo).childNodes))
    const metti = () => { el.style.left = `${p.x}%`; el.style.top = `${p.y}%` }; metti()
    trascina(el, (da, dx, dy) => { if (!da) return { x: p.x, y: p.y }; p.x = tondo(limita(da.x + (dx / foglio.clientWidth) * 100, 0, 100)); p.y = tondo(limita(da.y + (dy / foglio.clientHeight) * 100, 0, 100)); metti() },
      mosso => { punto = n; if (mosso) cambiato({ ridisegna: true }); else tutto() })
    el.addEventListener('click', e => e.stopPropagation())
    return el
  }))
  foglio.addEventListener('click', e => {
    const r = foglio.getBoundingClientRect()
    v.punti.push({ x: tondo(((e.clientX - r.left) / r.width) * 100), y: tondo(((e.clientY - r.top) / r.height) * 100), titolo: '', testo: '' })
    punto = v.punti.length - 1; cambiato({ ridisegna: true }); pannello.querySelector('input')?.focus()
  })
  strato.replaceChildren(foglio)
  aiuto.textContent = 'Clicca sull\'immagine dove vuoi una nota. In scena compare quando la indichi.'
}

// --- pannello

function campo(nome, oggetto, chiave, { lungo = false, segnaposto = '', dopo, allaFine } = {}) {
  const c = crea(lungo ? 'textarea' : 'input', { value: oggetto[chiave] ?? '', placeholder: segnaposto, oninput: () => { oggetto[chiave] = c.value; cambiato(); dopo?.() } })
  if (lungo) c.rows = 3
  if (allaFine) c.addEventListener('change', allaFine)
  return crea('label', {}, nome, c)
}
const q = { id, url, scene: () => dati.scene, campo, scegliFile, occupato, avviso, cercaLuoghi, posti: (s, v) => posti(s, v), cambiato: () => cambiato(), rifai: () => cambiato({ ridisegna: true }), disegna: () => disegna(), tutto: () => tutto() }
const posti = (s, voci) => crea('div', { className: 'scelte', role: 'group' }, ...voci.map(([k, t]) => crea('button', { textContent: t, ariaPressed: String(s.posto === k), onclick: () => { s.posto = k; cambiato({ ridisegna: true }) } })))
const quante = v => { const n = v.punti?.length ?? 0; return n ? `Note sull'immagine (${n})` : 'Aggiungi note sull\'immagine' }

function pannelloScena() {
  const s = scena()
  $('aspetto').setAttribute('aria-pressed', String(vestito))
  if (vestito) return pannelloAspetto()
  if (!s) return pannello.replaceChildren(crea('h2', { textContent: 'Presentazione vuota' }), crea('p', { textContent: 'Aggiungi la prima scena dalla colonna a sinistra, o parti da una bozza: è una traccia da riempire. Ogni modifica viene salvata da sola.' }), crea('div', { className: 'bozze' }, ...Object.entries(BOZZE).map(([k, b]) => crea('button', { onclick: () => { dati.ambito = k; dati.scene = b.scene(); i = 0; cambiato({ ridisegna: true }) } }, b.nome, crea('small', { textContent: b.spiega })))))
  if (note) {
    const v = conPunti(), p = v.punti?.[punto]
    return pannello.replaceChildren(crea('h2', { textContent: 'Note sull\'immagine' }), ...(p ? [
      campo('Titolo', p, 'titolo', { segnaposto: 'Es. Numero di US', dopo: disegna }), campo('Testo', p, 'testo', { lungo: true, dopo: disegna }),
      crea('button', { textContent: 'Elimina questa nota', onclick: () => { v.punti.splice(punto, 1); punto = null; cambiato({ ridisegna: true }) } }),
    ] : [crea('p', { textContent: v.punti?.length ? 'Scegli una nota per modificarla, o clicca altrove per aggiungerne una.' : 'Clicca sull\'immagine nel punto da spiegare.' })]),
      crea('button', { className: 'forte', textContent: 'Fatto', onclick: () => { note = false; punto = null; tutto() } }))
  }
  const testa = [campo('Titolo della scena', s, 'titolo', { segnaposto: 'Compare in alto a sinistra', dopo: s.righe && disegna }), ...(s.righe ? [campo('Righe, una per riga', { get righe() { return s.righe.join('\n') }, set righe(v) { s.righe = v.split('\n').filter(r => r.trim()) } }, 'righe', { lungo: true, segnaposto: 'Da due a cinque righe brevi', dopo: disegna })] : []), campo('Appunti per Jarvis', s, 'appunti', { lungo: true, segnaposto: 'Non si vedono in scena: Jarvis li usa per raccontarla', dopo: () => { if (!s.appunti) delete s.appunti } })]
  if (s.tipo === 'schermate') {
    const v = s.schermate[voce]
    pannello.replaceChildren(...testa, crea('button', { textContent: 'Aggiungi immagini', onclick: async () => aggiungiImmagini(await scegliFile({ accept: 'image/*', multiple: true })) }), crea('hr'), ...(v ? [
      crea('h2', { textContent: 'Immagine scelta' }), campo('Titolo', v, 'titolo', { dopo: disegna }), campo('Sottotitolo', v, 'testo', { dopo: disegna }),
      crea('label', {}, 'Grandezza', crea('input', { type: 'range', min: 8, max: 60, step: 0.5, value: v.larghezza, oninput: e => { v.larghezza = +e.target.value; palco.querySelectorAll('.schermata')[voce].metti(); cambiato() } })),
      crea('button', { textContent: quante(v), onclick: () => { note = true; punto = null; tutto() } }),
      crea('button', { textContent: 'Togli l\'immagine', onclick: togli }),
    ] : [crea('p', { textContent: s.schermate.length ? 'Scegli un\'immagine sul palco per cambiarne titolo, grandezza e note.' : 'In scena ogni immagine è un piccolo segnale: si apre quando la indichi.' })]))
  } else if (s.tipo === 'slide') {
    pannello.replaceChildren(...testa, crea('label', {}, 'Dove sta la slide'), posti(s, [['sinistra', 'Sinistra'], ['destra', 'Destra'], ['centro', 'Grande']]),
      crea('button', { textContent: 'Applica a tutte le slide', onclick: () => { dati.scene.forEach(x => { if (x.tipo === 'slide') x.posto = s.posto }); cambiato({ ridisegna: true }); avviso('Fatto: tutte le slide hanno la stessa posizione.', 3000) } }),
      ...(VIDEO.test(s.file ?? '') ? pannelloVideo(q, s) : s.file ? [crea('button', { textContent: quante(s), onclick: () => { note = true; punto = null; tutto() } })] : []))
  } else if (s.tipo === 'mappa') pannelloMappa(s, testa)
  else if (s.tipo === 'grafico') pannello.replaceChildren(...testa, ...pannelloGrafico(q, s))
  else if (s.tipo === 'tempo') pannello.replaceChildren(...testa, ...pannelloTempo(q, s))
  else if (s.tipo === 'confronto') pannello.replaceChildren(...testa, ...pannelloConfronto(q, s))
  else {
    const parti = crea('div'), pianta = s.tipo === 'pianta'
    const spunta = (testo, spiega, vero, fn) => crea('label', { className: 'voce' }, crea('input', { type: 'checkbox', checked: vero, onchange: e => { fn(e.target.checked); cambiato({ ridisegna: true }) } }), crea('span', {}, crea('b', { textContent: testo }), crea('small', { textContent: spiega })))
    const extra = crea('div')
    if (pianta) fasiPianta(s, extra, spunta)
    else extra.replaceChildren(...[crea('div', { className: 'dove' }, crea('label', {}, 'Dove si trova', ...cercaLuoghi(s.luogo ? (s.luogo.per_esteso ?? `${s.luogo.nome} | ${s.luogo.lat}, ${s.luogo.lon}`) : '', ([l]) => { if (l) { const { confine, ...posto } = l; s.luogo = { ...posto, ...(s.luogo?.gira && { gira: s.luogo.gira }) } } else delete s.luogo; cambiato({ ridisegna: true }) }, 1)), crea('small', { textContent: s.luogo ? `Sulla mappa: ${s.luogo.per_esteso ?? s.luogo.nome}` : 'Serve per posarlo sulla mappa: "Jarvis, partiamo dalla regione e arriviamo alla torre"' }), s.luogo && giraModello(s.luogo, () => cambiato()) || ''), crea('label', {}, 'Un\'unità del modello vale (metri)', crea('input', { type: 'number', min: 0.0001, step: 'any', value: s.metri ?? 1, title: 'Serve per le misure. 1 se il modello è in metri, 0,01 se è in centimetri, 0,001 se è in millimetri', onchange: e => { const v = +e.target.value; if (v > 0 && v !== 1) s.metri = v; else delete s.metri; cambiato({ ridisegna: true }) } })), !s.codice && spunta('Materiali veri', 'Le texture del modello invece dell\'ologramma. Con il rilievo e i pezzi ricostruiti nella stessa scena si passa da com\'è oggi a ricostruita', !!s.veri, v => { if (v) s.veri = true; else delete s.veri }), spunta('Si può entrare', 'Ti rimpicciolisci e cammini fra le stanze', s.entra !== false, v => { if (v) delete s.entra; else s.entra = false }),
      s.entra !== false && crea('label', {}, 'La tua altezza nel modello (metri)', crea('input', { type: 'number', min: 0.1, max: 50, step: 0.05, value: s.statura ?? 1.7, onchange: e => { const v = +e.target.value; if (v > 0) s.statura = v; else delete s.statura; cambiato({ ridisegna: true }) } }))].filter(Boolean))
    pannello.replaceChildren(...testa, crea('label', {}, 'Dove sta il modello'), posti(s, [['sinistra', 'Sinistra'], ['centro', 'Centro'], ['destra', 'Destra']]), ...(pianta || !s.progetto || s.codice ? [] : [sceltaPezzi(q, s)]), extra, crea('hr'),
      crea('h2', { textContent: pianta ? 'Informazioni delle US' : 'Informazioni delle parti' }), crea('p', { textContent: 'Compaiono quando indichi un pezzo. Quello che scrivi qui non cambia i tuoi dati originali.' }),
      crea('button', { textContent: 'Allega una cartella di foto', title: 'Ogni foto va alla sua unità se il nome del file o della cartella la contiene, per esempio "US 12.jpg"', onclick: async () => allega(s, await unitaDi(s), null, true) }), crea('p', { textContent: 'Riconosco l\'unità dal nome del file o della cartella, per esempio "US 12.jpg".' }), parti)
    schedeParti(s, parti)
  }
}
// I luoghi si cercano su OpenStreetMap; si salvano le coordinate trovate, così in scena non si cerca più
function cercaLuoghi(testo, trovati, quante = 8, note) {
  const campoTesto = crea(quante > 1 ? 'textarea' : 'input', { value: testo, placeholder: quante > 1 ? 'Toscana\nSan Gimignano\nTorre Grossa' : 'Es. San Gimignano, oppure 43.4677, 11.0432' }), dice = crea('p', {}); if (quante > 1) campoTesto.rows = 4
  const cercaOra = crea('button', { textContent: quante > 1 ? 'Trova i luoghi' : 'Trova il luogo', onclick: async () => {
    cercaOra.disabled = true; dice.textContent = 'Cerco sulla mappa…'; const r = await trovaTappe(campoTesto.value.split('\n').slice(0, quante), undefined, note); cercaOra.disabled = false
    dice.textContent = r.errore ?? (r.mancanti.length ? `Non trovo: ${r.mancanti.join(', ')}. Prova ad aggiungere il comune, o scrivi le coordinate.` : ''); if (r.tappe.length || !campoTesto.value.trim()) trovati(r.tappe, r)
  } })
  return [campoTesto, cercaOra, dice]
}
const giraModello = (o, dopo) => crea('label', {}, 'Orientamento del modello (gradi)', crea('input', { type: 'number', min: 0, max: 359, step: 1, value: o.gira ?? 0, onchange: e => { const v = ((+e.target.value % 360) + 360) % 360; if (v) o.gira = v; else delete o.gira; dopo() } }))
function pannelloMappa(s, testa) {
  const rifai = () => cambiato({ ridisegna: true }), modelli = dati.scene.filter(x => x.tipo === 'modello'), [scritti, bottone, dice] = cercaLuoghi(s.tappe.map(rigaTappa).join('\n'), (tappe, r) => { s.tappe = tappe; s.titolo ||= tappe.at(-1)?.nome ?? ''; rifai(); if (r.mancanti.length) avviso(`Non trovo: ${r.mancanti.join(', ')}. Prova ad aggiungere il comune, o scrivi le coordinate.`, 12000) }, 8, new Map(s.tappe.map(t => [rigaTappa(t), t]))) // le tappe già pronte restano com'erano
  const conNome = modelli.findIndex(m => m.progetto === s.modello && m.titolo === s.modelloTitolo), posato = !s.modello ? -1 : conNome >= 0 ? conNome : modelli.findIndex(m => m.progetto === s.modello)
  const menu = crea('select', { onchange: () => { const m = modelli[menu.value]; delete s.modelloTitolo; if (m) { s.modello = m.progetto; if (m.titolo) s.modelloTitolo = m.titolo; if (m.luogo) { s.tappe = [...s.tappe.filter(t => t.nome !== m.luogo.nome), structuredClone(m.luogo)]; if (m.luogo.gira) s.gira = m.luogo.gira } } else delete s.modello; rifai() } }, crea('option', { value: '', textContent: 'Nessuno' }), ...modelli.map((m, k) => crea('option', { value: k, textContent: m.titolo || 'Modello 3D', selected: k === posato })))
  pannello.replaceChildren(...testa, crea('label', {}, 'Luoghi, uno per riga, dal più grande', scritti), bottone, dice, elencoTappe(q, s), luoghiVicini(q, s), ortofoto(q, s), crea('hr'),
    crea('label', { className: 'tendina' }, 'Modello 3D sull\'ultimo luogo', menu), ...(s.modello ? [giraModello(s, rifai)] : []),
    crea('label', { className: 'voce' }, crea('input', { type: 'checkbox', checked: !!s.satellite, onchange: e => { if (e.target.checked) s.satellite = true; else delete s.satellite; rifai() } }), crea('span', {}, crea('b', { textContent: 'Foto dal satellite' }), crea('small', { textContent: 'Da lontano; da vicino compaiono strade ed edifici. Uso non commerciale' }))),
    crea('label', {}, 'Dove sta il luogo'), posti(s, [['sinistra', 'Sinistra'], ['centro', 'Centro'], ['destra', 'Destra']]))
}
// Segnalibri di un PDF: si clicca un capoverso e gli si dà un nome da dire a voce
function sfoglia(m) {
  const d = new Documento(url(m.file)), elenco = crea('div'), dove = crea('span'), errore = crea('p', { textContent: 'Apro il documento…' })
  const dialogo = crea('dialog', { className: 'sfoglia', ariaLabel: 'Segnalibri', onclose: () => { d.chiudi(); dialogo.remove(); cambiato({ ridisegna: true }) } })
  const vai = async (n, c) => { if (await d.vai(n, c)) dove.textContent = `Pagina ${d.n} di ${d.pagine}` }
  const scrivi = () => elenco.replaceChildren(...(m.segnalibri ?? []).map((s, i) => crea('div', { className: 'segno' }, campo(`Pagina ${s.pagina}${s.capoverso ? `, capoverso ${s.capoverso}` : ''}`, s, 'titolo', { segnaposto: 'Es. la torre nel Trecento' }),
    crea('button', { textContent: 'Vedi', onclick: () => vai(s.pagina, s.capoverso) }), crea('button', { textContent: 'Togli', onclick: () => { m.segnalibri.splice(i, 1); if (!m.segnalibri.length) delete m.segnalibri; cambiato(); scrivi() } }))))
  const aggiungi = capoverso => { (m.segnalibri ??= []).push({ titolo: '', pagina: d.n, ...(capoverso && { capoverso }) }); d.scegli(capoverso); cambiato(); scrivi(); elenco.lastChild.querySelector('input').focus() }
  d.foglio.addEventListener('click', e => { const c = e.target.closest('.capoverso'); if (c) aggiungi(c.numero) })
  dialogo.append(crea('div', { className: 'pagina-pdf' }, errore, d.foglio), crea('div', { className: 'lato' }, crea('h2', { textContent: 'Segnalibri' }), crea('p', { textContent: 'Clicca un capoverso e dagli un nome breve, con parole comuni. In scena basta dire "mostra" e quel nome.' }), elenco,
    crea('div', { className: 'pagine' }, crea('button', { textContent: 'Pagina prima', onclick: () => vai(d.n - 1) }), dove, crea('button', { textContent: 'Pagina dopo', onclick: () => vai(d.n + 1) })),
    crea('button', { textContent: 'Segna tutta la pagina', onclick: () => d.n && aggiungi(null) }), crea('button', { className: 'forte', textContent: 'Fatto', onclick: () => dialogo.close() })))
  document.body.append(dialogo); dialogo.showModal(); scrivi()
  d.pronto.then(() => { errore.remove(); vai(1) }).catch(e => { errore.textContent = e.message })
}
async function fasiPianta(s, dove, spunta) {
  const p = await fetch(url(`${s.progetto}/pianta.json`)).then(r => r.json()).catch(() => null); if (!p) return
  const nomi = s.nomiFasi ?? new Proxy({}, { set: (o, k, v) => { s.nomiFasi = { ...s.nomiFasi, [k]: v }; o[k] = v; return true } }), ordine = s.inverti ? [...p.fasi].reverse() : p.fasi
  dove.replaceChildren(crea('h2', { textContent: 'Fasi, dalla più antica' }), ...ordine.map((f, n) => campo(`Livello ${n + 1}`, nomi, f.id, { segnaposto: f.nome, allaFine: disegna })), ...(p.fasi.length > 1 ? [spunta('Inverti l\'ordine', 'Se la fase più antica risulta in alto', !!s.inverti, v => { if (v) s.inverti = true; else delete s.inverti })] : []))
}
async function schedeParti(s, dove) {
  const unita = await unitaDi(s)
  dove.replaceChildren(...unita.map(u => {
    const testi = { ...s.schede?.[u.nome] }
    const scrivi = () => { s.schede ??= {}; s.schede[u.nome] = Object.fromEntries(Object.entries(testi).filter(([, v]) => v)); if (!Object.keys(s.schede[u.nome]).length) delete s.schede[u.nome]; cambiato() }
    const c = (nome, chiave, lungo) => campo(nome, testi, chiave, { lungo, segnaposto: u[chiave], dopo: scrivi, allaFine: disegna })
    const foto = s.media?.[u.nome] ?? []
    return crea('details', { open: aperta === u.nome, ontoggle: e => { if (e.target.open) aperta = u.nome; else if (aperta === u.nome) aperta = null } }, crea('summary', { textContent: [u.sigla, testi.definizione || u.definizione, foto.length && (foto.length === 1 ? '1 allegato' : `${foto.length} allegati`)].filter(Boolean).join(', ') }), c('Nome', 'sigla'), c('Definizione', 'definizione'), c('Descrizione', 'descrizione', true),
      ...foto.map((m, n) => crea('div', { className: 'allegato' }, PDF.test(m.file) ? crea('b', { textContent: 'PDF' }) : crea(genere(m) === 'video' ? 'video' : 'img', { src: url(m.file), alt: '' }), campo('Didascalia', m, 'titolo', { allaFine: disegna }),
        crea('button', { textContent: 'Togli', onclick: () => { foto.splice(n, 1); if (!foto.length) delete s.media[u.nome]; cambiato({ ridisegna: true }) } }),
        PDF.test(m.file) && crea('button', { className: 'largo', textContent: m.segnalibri?.length ? `Segnalibri (${m.segnalibri.length})` : 'Metti dei segnalibri', onclick: () => sfoglia(m) }))),
      crea('button', { textContent: 'Allega foto, video o PDF', onclick: () => allega(s, unita, u.nome) }))
  }))
}
function pannelloAspetto() {
  const a = aspetto(dati)
  const scelte = (nome, chiave, voci, ora) => crea('fieldset', {}, crea('legend', { textContent: nome }), ...Object.entries(voci).map(([k, [t, spiega]]) => crea('label', { className: 'voce' },
    crea('input', { type: 'radio', name: chiave, checked: k === ora, onchange: () => (chiave === 'sfondo' && k === 'immagine' ? sfondoMio() : (dati[chiave] = k, cambiato({ ridisegna: true }))) }),
    crea('span', {}, crea('b', { textContent: t }), spiega && crea('small', { textContent: spiega })))))
  pannello.replaceChildren(...[crea('h2', { textContent: 'Aspetto della presentazione' }), crea('p', { textContent: 'Vale per tutte le scene.' }),
    sceltaAmbito(), scelte('Stile', 'stile', STILI, a.stile), scelte('Sfondo dietro di te', 'sfondo', SFONDI, dati.sfondo === 'immagine' ? 'immagine' : a.sfondo),
    scelte('Come appari', 'persona', { naturale: ['Al naturale'], ologramma: ['Ologramma anche tu', 'Nel colore dello stile scelto'] }, a.persona),
    scelte('Quanto ti si vede', 'presenza', PRESENZE, a.presenza),
    scelte('Voce', 'voce', VOCE, a.voce), a.voce !== 'no' && frasiUtili(), sceltaRaccolta(), scelte('Mani', 'gesti', GESTI, a.gesti), a.gesti === 'tutti' && gestiUtili(),
    scelte('Testa e occhi', 'testa', TESTA, a.testa), crea('button', { className: 'forte', textContent: 'Fatto', onclick: () => { vestito = false; tutto() } })].filter(Boolean))
}
const sceltaAmbito = () => { const menu = crea('select', { onchange: () => { dati.ambito = menu.value; cambiato({ ridisegna: true }) } }, ...Object.entries(BOZZE).map(([k, b]) => crea('option', { value: k, textContent: b.nome }))); menu.value = dati.ambito ?? 'archeologia'; return crea('label', { className: 'tendina' }, 'Ambito', menu, crea('small', { textContent: 'Cambia i nomi della raccolta: reperti, opere, prodotti…' })) }
// la raccolta: foto, persone e documenti da mostrare a richiesta, senza farne delle slide
let quale = 'foto', sfogliata = null
const sceltaRaccolta = () => {
  const ridisegna = () => cambiato({ ridisegna: true }), mie = (dati.raccolta ?? []).filter(v => v.genere === quale), chi = quale === 'persone', testi = quale === 'pubblicazioni'
  const menu = crea('select', { onchange: () => { quale = menu.value; sfogliata = null; pannelloScena() } }, ...Object.entries(generi(dati.ambito)).map(([k, t]) => crea('option', { value: k, textContent: `${t} (${(dati.raccolta ?? []).filter(v => v.genere === k).length})` }))); menu.value = quale
  const prendi = async (molti, metti) => { const files = await scegliFile({ accept: testi ? 'application/pdf,image/*' : 'image/*', multiple: molti }); if (files.length) await occupato(async dillo => { const { media } = await allegati(id, files, [], 'nuovi', dillo); const nuovi = media.nuovi ?? []; if (testi) for (const m of nuovi) if (PDF.test(m.file)) { dillo('Preparo la copertina…'); m.copertina = await copertina(id, url(m.file)).catch(e => { console.error(e) }) } metti(nuovi); ridisegna() }) }
  const metti = voci => { (dati.raccolta ??= []).push(...voci); sfogliata = voci.at(-1) ?? null }
  return crea('fieldset', { className: 'raccolta' }, crea('legend', { textContent: 'Raccolta da mostrare a richiesta' }), crea('label', { className: 'tendina' }, 'Che cosa contiene', menu),
    ...mie.map(v => crea('details', { open: v === sfogliata, ontoggle: e => { if (e.target.open) sfogliata = v; else if (sfogliata === v) sfogliata = null } }, crea('summary', { textContent: v.titolo || 'Senza titolo' }),
      campo(chi ? 'Nome' : 'Titolo', v, 'titolo'), campo(chi ? 'Ruolo' : 'Testo', v, 'testo', { lungo: true }), !chi && campo('Anno', v, 'anno'), campo(testi ? 'Autori' : 'Autore o fonte della foto', v, 'autore'), (chi || testi) && campo('Pagina web', v, 'link', { segnaposto: 'https://…' }),
      crea('button', { textContent: testi ? (v.file ? 'Cambia il file' : 'Aggiungi il PDF') : v.file ? 'Cambia la foto' : 'Metti la foto', onclick: () => prendi(false, ([m]) => { if (m) { v.file = m.file; if (m.copertina) v.copertina = m.copertina; else delete v.copertina } }) }),
      crea('button', { textContent: 'Togli dalla raccolta', onclick: () => { dati.raccolta.splice(dati.raccolta.indexOf(v), 1); if (!dati.raccolta.length) delete dati.raccolta; ridisegna() } }))),
    crea('button', { textContent: chi ? 'Aggiungi una persona' : testi ? 'Aggiungi PDF' : 'Aggiungi foto', onclick: () => (chi ? (metti([{ genere: quale, titolo: '' }]), ridisegna()) : prendi(true, m => metti(m.map(x => ({ genere: quale, titolo: x.titolo, file: x.file, ...(x.copertina && { copertina: x.copertina }) }))))) }),
    crea('small', { textContent: 'Durante la presentazione chiedila a Jarvis: "mostrami le foto dello scavo", "chi sono i responsabili?", "apri la relazione".' }))
}
const gestiUtili = () => crea('details', {}, crea('summary', { textContent: 'I gesti su modelli e piante' }), ...COSA_FANNO.map(([t, f]) => crea('p', {}, crea('b', { textContent: `${t}: ` }), f)), crea('h2', { textContent: 'Dentro il modello' }), ...DENTRO_FANNO.map(([t, f]) => crea('p', {}, crea('b', { textContent: `${t}: ` }), f)))
const frasiUtili = () => crea('details', {}, crea('summary', { textContent: 'Cosa puoi dire' }), ...[
  ['Scene', 'avanti, indietro, vai alla slide tre, ultima slide, torna a (titolo)'],
  ['Slide e immagini', 'punto uno, prossimo punto, mostra (titolo della nota), apri (titolo), ingrandisci, riduci, mostra tutte, chiudi'],
  ['Modello', 'smonta, rimonta, ricostruisci, gira, ferma, ingrandisci, vista dall\'alto, vista dal basso, vista frontale, vista di lato, azzera, unità sette, mostra (definizione)'],
  ['Misure', 'misura la distanza, traccia un\'area; poi segna il punto, chiudi l\'area, togli il punto; misura questo, misura il perimetro, misura l\'area, misura l\'altezza, misura il volume, misura il modello, togli le misure'],
  ['Con Jarvis disponibile', 'traduci in inglese (o un\'altra lingua), togli i sottotitoli, ferma la visita'],
  ['Mentre indichi un pezzo', 'cos\'è questo, isola questo, togli questo, mostra tutto'],
  ['Foto, video e documenti', 'mostra le foto, avvia il video, apri il documento, ingrandisci, riduci, chiudi; pausa, riparti, da capo; pagina tre, capoverso due, prossimo capoverso, tutta la pagina, mostra (nome del segnalibro)'], ['Fasi', 'fase uno, mostra (nome della fase), tutte le fasi'],
  ['Per entrare nel modello', 'entra; poi avanti, indietro, a destra, a sinistra, sali, scendi, primo piano, girati, guarda a destra, esci. Per cambiare scena: prossima slide'],
].map(([t, f]) => crea('p', {}, crea('b', { textContent: `${t}: ` }), f)))
async function sfondoMio() {
  const [f] = await scegliFile({ accept: 'image/*' })
  if (!f) return tutto()
  await occupato(async dillo => { dillo('Copio lo sfondo…'); dati.sfondoFile = (await immagine(id, f)).file; dati.sfondo = 'immagine'; cambiato({ ridisegna: true }) })
}
let fondo, qualeFondo
function vesti() { // il palco mostra lo stesso stile e lo stesso sfondo della scena vera
  const a = aspetto(dati), q = a.sfondo + (dati.sfondoFile ?? '')
  palco.dataset.stile = a.stile; palco.classList.toggle('chiaro', a.chiaro); $('fondo').hidden = a.sfondo === 'webcam' || a.sfondo === 'sfocato'
  if (q !== qualeFondo) { qualeFondo = q; fondo = new Sfondo($('fondo'), a.sfondo, dati.sfondoFile && url(dati.sfondoFile)) }
}
requestAnimationFrame(function gira(ora) { if (fondo && !palco.querySelector('iframe')) fondo.disegna(ora); requestAnimationFrame(gira) })
$('aspetto').addEventListener('click', () => { vestito = !vestito; note = false; tutto() })

function togli() { scena().schermate.splice(voce, 1); voce = null; cambiato({ ridisegna: true }) }

// --- Jarvis nel costruttore: le stesse voci della presentazione, con le funzioni che cambiano le scene

let noto = null, notoDi = ''
async function sapere() { // i dati delle scene si rileggono solo se sono cambiati
  const ora = JSON.stringify(dati.scene); if (notoDi !== ora) { const { carica } = await import('./jarvis-progetto.js'); noto = await carica(dati, url); notoDi = ora } return noto
}
const perJarvis = {
  async sapere() { return contestoCostruttore(dati, i) },
  situazione: () => `Scena aperta: ${dati.scene.length ? `${i + 1}, ${scena().titolo || 'senza titolo'}` : 'nessuna, la presentazione è vuota'}. Scene in tutto: ${dati.scene.length}.`,
  cerca_web: ({ domanda, dove }) => cercaWeb({ domanda, dove, contesto: dati.titolo }),
  cerca_nel_progetto: async ({ domanda }) => (await import('./jarvis-progetto.js')).cerca(await sapere(), String(domanda ?? '')),
  async componi({ operazioni = [] }) {
    const mancanti = []
    let lista = [operazioni].flat().slice(0, 30); if (!jarvis?.continuo) lista = await rivedi(lista, async slide => (await api('POST', 'jarvis/scrivi', { titolo: dati.titolo, slide })).slide)
    const esiti = []; let apri = i
    for (const o of lista) {
      if (o.tappe?.length) { const t = await trovaTappe(o.tappe); o.trovate = t.tappe; mancanti.push(...t.mancanti) }
      let trovato; if (o.fai === 'pezzo') { const s = dati.scene[o.scena ? o.scena - 1 : apri], nome = String(o.pezzo ?? '').toLowerCase().trim(), u = s && (s.tipo === 'modello' || s.tipo === 'pianta') ? await unitaDi(s) : [], v = u.filter(x => [x.nome, x.sigla, `${x.sigla} ${x.definizione ?? ''}`].some(t => t?.toLowerCase() === nome)), w = v.length ? v : u.filter(x => nome && `${x.sigla} ${x.definizione ?? ''}`.toLowerCase().includes(nome)); trovato = w.length === 1 ? w[0] : { errore: w.length ? 'Può essere più di un pezzo' : 'Pezzo non trovato', pezzi: (w.length ? w : u).slice(0, 50).map(x => `${x.sigla} ${x.definizione ?? ''}`) } }
      const r = applica(dati, o, { aperta: apri, pezzo: () => trovato }); if (!r.errore) apri = r.apri
      esiti.push(r.errore ? { operazione: o.fai, ...r } : { operazione: o.fai, scena: r.apri + 1, fatto: true })
    }
    i = limita(apri, 0, Math.max(0, dati.scene.length - 1)); vestito = false; voce = punto = null; note = false; $('nome').value = dati.titolo; document.title = `${dati.titolo} - VirtualP`
    if (JSON.stringify(dati) !== ultimo.testo) cambiato({ ridisegna: true }); else tutto()
    return { esiti, scene: dati.scene.length, ...(mancanti.length && { luoghi_non_trovati: mancanti }) }
  },
  async annulla() { if ($('annulla').disabled) return { errore: 'Non c\'è niente da annullare' }; annulla(); return { fatto: true } },
  async guarda() {
    const { jpeg } = await import('./jarvis-occhi.js'), s = scena(), file = s?.file ? [s.file] : (s?.schermate ?? []).slice(0, 4).map(v => v.file), immagini = []
    for (const f of file) { const m = new Image(); m.src = url(f); try { await m.decode(); immagini.push(jpeg(m, m.naturalWidth, m.naturalHeight, [1280, 1024, 768])) } catch {} }
    return { scena_aperta: i + 1, scene: riassunto(dati), immagini_in_ordine: file.length || undefined, immagini: immagini.filter(Boolean) }
  },
}
let jarvis = null
const accendiJarvis = () => { jarvis = comandiJarvis({ api, contesto: perJarvis, funzioni: COSTRUISCE, esegui: (c, nome, a) => c[nome](a), dove: 'costruttore', avviso, acceso: () => {} }) }

function tutto() { vesti(); elencoScene(); disegna(); pannelloScena() }

// --- barra e tastiera

$('nome').addEventListener('input', e => { dati.titolo = e.target.value || 'Senza titolo'; document.title = `${dati.titolo} - VirtualP`; cambiato() })
$('annulla').addEventListener('click', annulla)
const apri = async modo => { clearTimeout(salvo); await salva(); if (!salvo) location.href = `/?p=${id}&scena=${i}&modo=${modo}` }
$('presenta').addEventListener('click', () => apri('webcam')); $('prova').addEventListener('click', () => apri('mouse'))
palco.addEventListener('pointerdown', e => { if ((e.target === palco || e.target === strato || e.target === $('fondo')) && voce !== null && !note) { voce = null; tutto() } })
addEventListener('keyup', e => { if (e.key.toLowerCase() === 'j') jarvis?.su() })
addEventListener('keydown', e => {
  if (e.target.closest('input, textarea')) return
  if (jarvis?.tasto(e.key.toLowerCase())) return e.preventDefault()
  if (e.key.toLowerCase() === 'j' && !e.metaKey && !e.ctrlKey && !e.altKey) return jarvis?.giu(e)
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'z') { e.preventDefault(); annulla() }
  else if (e.key === 'Escape' && note) { note = false; punto = null; tutto() }
  else if (e.key === 'Delete' || e.key === 'Backspace') {
    if (note && punto !== null) { conPunti().punti.splice(punto, 1); punto = null; cambiato({ ridisegna: true }) }
    else if (!note && voce !== null && scena()?.tipo === 'schermate') togli()
  }
})

try {
  if (!id) throw new Error('Nessuna presentazione scelta: torna all\'elenco.')
  dati = await api('GET', `presentazioni/${id}`)
  ultimo = { testo: JSON.stringify(dati), quando: 0 }; i = limita(i, 0, Math.max(0, dati.scene.length - 1))
  $('nome').value = dati.titolo; document.title = `${dati.titolo} - VirtualP`; $('annulla').disabled = true; stato('Salvato'); tutto(); accendiJarvis()
  if (domanda.has('nuova')) { $('nome').focus(); $('nome').select(); history.replaceState(null, '', `?p=${id}`) }
} catch (e) { avviso(e.message, 0); document.querySelectorAll('.barra button, .barra input').forEach(b => { b.disabled = true }) }
