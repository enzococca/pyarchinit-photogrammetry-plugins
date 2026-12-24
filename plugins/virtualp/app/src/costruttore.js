import { api, crea, indirizzo } from './archivio.js'
import { COSA_FANNO, GESTI, SFONDI, STILI, TESTA, VOCE, aspetto } from './aspetto.js'
import { immagine, modello, slide } from './importa.js'
import { unitaDellaScena } from './modello-dati.js'
import { SLIDE, giro } from './scena-schermate.js'
import { Sfondo } from './sfondi.js'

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

const TIPI = { schermate: 'Schermate intorno a te', slide: 'Slide o immagine grande', modello: 'Modello 3D' }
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
    const foto = s.tipo === 'slide' ? (s.file ? [{ file: s.file, x: SLIDE[s.posto][0], y: 50, larghezza: SLIDE[s.posto][2] }] : []) : s.schermate ?? []
    mini.append(...foto.map(f => { const m = crea('img', { src: url(f.file), alt: '', draggable: false }); Object.assign(m.style, { left: `${f.x}%`, top: `${f.y}%`, width: `${f.larghezza}%` }); return m }))
    if (s.tipo === 'modello') mini.textContent = s.parti ? `3D, ${s.parti.length} parti` : '3D'
    const li = crea('li', { className: n === i ? 'scelta' : '', draggable: true, tabIndex: 0,
      onclick: () => { if (n !== i) vaiA(n) }, onkeydown: e => { if (e.key === 'Enter' && e.target === li) vaiA(n) },
      ondragstart: e => { e.dataTransfer.setData('text/scena', String(n)); e.dataTransfer.effectAllowed = 'move' },
      ondragover: e => { if (e.dataTransfer.types.includes('text/scena')) { e.preventDefault(); li.classList.add('sopra') } }, ondragleave: () => li.classList.remove('sopra'),
      ondrop: e => { const da = e.dataTransfer.getData('text/scena'); li.classList.remove('sopra'); if (da !== '') { e.preventDefault(); sposta(+da, n) } },
    }, mini, crea('span', { textContent: s.titolo || TIPI[s.tipo] }), crea('div', { className: 'sposta' },
      crea('button', { textContent: 'Su', disabled: n === 0, onclick: e => { e.stopPropagation(); sposta(n, n - 1) } }),
      crea('button', { textContent: 'Giù', disabled: n === dati.scene.length - 1, onclick: e => { e.stopPropagation(); sposta(n, n + 1) } }),
      crea('button', { textContent: 'Elimina', onclick: e => { e.stopPropagation(); dati.scene.splice(n, 1); i = limita(i, 0, Math.max(0, dati.scene.length - 1)); voce = punto = null; note = false; cambiato({ ridisegna: true }); avviso('Scena eliminata. Con Annulla la recuperi.', 4000) } })))
    return li
  }))
}

const nuovaSchermate = () => aggiungi({ tipo: 'schermate', titolo: '', schermate: [] })
async function nuovaSlide() {
  const [f] = await scegliFile({ accept: 'image/*' })
  if (f) await occupato(async dillo => { dillo('Copio l\'immagine…'); const m = await immagine(id, f); aggiungi({ tipo: 'slide', titolo: m.titolo, file: m.file, posto: 'destra', punti: [] }) })
}
async function nuovoModello() {
  const files = await scegliFile({ cartella: true })
  if (files.length) await occupato(async dillo => {
    const m = await modello(id, files, dillo)
    aggiungi({ tipo: 'modello', titolo: m.titolo, progetto: m.progetto, parti: m.parti, posto: 'sinistra' })
    if (!m.conSchede) setTimeout(() => avviso('Nella cartella non c\'è un em.json: scrivi tu le informazioni di ogni parte, qui a destra.'), 50)
  })
}
async function importaSlide(file) {
  const f = file ?? (await scegliFile({ accept: '.pptx,.ppt,.odp,.pdf' }))[0]
  if (f) await occupato(async dillo => { const s = await slide(id, f, dillo); aggiungi(...s) })
}
$('aggiungi').append(crea('p', { textContent: 'Aggiungi una scena' }),
  crea('button', { textContent: TIPI.schermate, onclick: nuovaSchermate }), crea('button', { textContent: TIPI.slide, onclick: nuovaSlide }),
  crea('button', { textContent: TIPI.modello, onclick: nuovoModello }), crea('button', { textContent: 'Importa PowerPoint o PDF', onclick: () => importaSlide() }))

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
const conPunti = () => (scena()?.tipo === 'slide' ? scena() : scena()?.schermate?.[voce])

function disegna() {
  const s = scena(), aiuto = $('aiuto'); aiuto.textContent = ''
  const vecchio = palco.querySelector('iframe')
  if (!s) {
    strato.replaceChildren(sagoma(50), vuoto('Da dove vuoi cominciare?', crea('button', { textContent: 'Importa PowerPoint o PDF', onclick: () => importaSlide() }), crea('button', { textContent: TIPI.schermate, onclick: nuovaSchermate }), crea('button', { textContent: TIPI.modello, onclick: nuovoModello })))
    aiuto.textContent = 'Puoi anche trascinare qui le tue immagini o un file PowerPoint.'; return
  }
  if (s.tipo === 'modello') { // il modello si vede e si prova com'è in scena
    const chiave = JSON.stringify([i, s.progetto, s.posto, s.parti, s.schede, dati.stile, dati.sfondo, dati.sfondoFile])
    if (vecchio?.chiave !== chiave) {
      const f = crea('iframe', { title: 'Anteprima del modello' }); f.chiave = chiave; strato.replaceChildren(f)
      const n = i; clearTimeout(salvo); salva().then(() => { if (f.isConnected) f.src = `/?p=${id}&scena=${n}&modo=mouse&anteprima=1` })
    }
    aiuto.textContent = 'Anteprima vera: passa sui pezzi, trascinali, prova Smonta e Ricostruisci.'; return
  }
  if (note) return disegnaNote(aiuto)
  if (s.tipo === 'slide') {
    const [x, y, l] = SLIDE[s.posto]
    const el = crea('div', { className: 'schermata slide' }, crea('div', { className: 'quadro' }, crea('img', { src: url(s.file), alt: s.titolo })))
    Object.assign(el.style, { left: `${x}%`, top: `${y}%` }); el.style.setProperty('--larghezza', l)
    el.addEventListener('dblclick', () => { note = true; tutto() })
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
const posti = (s, voci) => crea('div', { className: 'scelte', role: 'group' }, ...voci.map(([k, t]) => crea('button', { textContent: t, ariaPressed: String(s.posto === k), onclick: () => { s.posto = k; cambiato({ ridisegna: true }) } })))
const quante = v => { const n = v.punti?.length ?? 0; return n ? `Note sull'immagine (${n})` : 'Aggiungi note sull\'immagine' }

function pannelloScena() {
  const s = scena()
  $('aspetto').setAttribute('aria-pressed', String(vestito))
  if (vestito) return pannelloAspetto()
  if (!s) return pannello.replaceChildren(crea('h2', { textContent: 'Presentazione vuota' }), crea('p', { textContent: 'Aggiungi la prima scena dalla colonna a sinistra. Ogni modifica viene salvata da sola.' }))
  if (note) {
    const v = conPunti(), p = v.punti?.[punto]
    return pannello.replaceChildren(crea('h2', { textContent: 'Note sull\'immagine' }), ...(p ? [
      campo('Titolo', p, 'titolo', { segnaposto: 'Es. Numero di US', dopo: disegna }), campo('Testo', p, 'testo', { lungo: true, dopo: disegna }),
      crea('button', { textContent: 'Elimina questa nota', onclick: () => { v.punti.splice(punto, 1); punto = null; cambiato({ ridisegna: true }) } }),
    ] : [crea('p', { textContent: v.punti?.length ? 'Scegli una nota per modificarla, o clicca altrove per aggiungerne una.' : 'Clicca sull\'immagine nel punto da spiegare.' })]),
      crea('button', { className: 'forte', textContent: 'Fatto', onclick: () => { note = false; punto = null; tutto() } }))
  }
  const testa = [campo('Titolo della scena', s, 'titolo', { segnaposto: 'Compare in alto a sinistra' })]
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
      crea('button', { textContent: quante(s), onclick: () => { note = true; punto = null; tutto() } }))
  } else {
    const parti = crea('div')
    pannello.replaceChildren(...testa, crea('label', {}, 'Dove sta il modello'), posti(s, [['sinistra', 'Sinistra'], ['centro', 'Centro'], ['destra', 'Destra']]), crea('hr'),
      crea('h2', { textContent: 'Informazioni delle parti' }), crea('p', { textContent: 'Compaiono quando indichi un pezzo. Quello che scrivi qui non cambia i tuoi dati originali.' }), parti)
    schedeParti(s, parti)
  }
}
async function schedeParti(s, dove) {
  const r = await fetch(url(`${s.progetto}/em.json`)).catch(() => null), doc = r?.ok ? await r.json().catch(() => null) : null
  const { unita } = unitaDellaScena(doc, { parti: s.parti })
  dove.replaceChildren(...unita.map(u => {
    const testi = { ...s.schede?.[u.nome] }
    const scrivi = () => { s.schede ??= {}; s.schede[u.nome] = Object.fromEntries(Object.entries(testi).filter(([, v]) => v)); if (!Object.keys(s.schede[u.nome]).length) delete s.schede[u.nome]; cambiato() }
    const c = (nome, chiave, lungo) => campo(nome, testi, chiave, { lungo, segnaposto: u[chiave], dopo: scrivi, allaFine: disegna })
    return crea('details', {}, crea('summary', { textContent: [u.sigla, testi.definizione || u.definizione].filter(Boolean).join(', ') }), c('Nome', 'sigla'), c('Definizione', 'definizione'), c('Descrizione', 'descrizione', true))
  }))
}
function pannelloAspetto() {
  const a = aspetto(dati)
  const scelte = (nome, chiave, voci, ora) => crea('fieldset', {}, crea('legend', { textContent: nome }), ...Object.entries(voci).map(([k, [t, spiega]]) => crea('label', { className: 'voce' },
    crea('input', { type: 'radio', name: chiave, checked: k === ora, onchange: () => (chiave === 'sfondo' && k === 'immagine' ? sfondoMio() : (dati[chiave] = k, cambiato({ ridisegna: true }))) }),
    crea('span', {}, crea('b', { textContent: t }), spiega && crea('small', { textContent: spiega })))))
  pannello.replaceChildren(...[crea('h2', { textContent: 'Aspetto della presentazione' }), crea('p', { textContent: 'Vale per tutte le scene.' }),
    scelte('Stile', 'stile', STILI, a.stile), scelte('Sfondo dietro di te', 'sfondo', SFONDI, dati.sfondo === 'immagine' ? 'immagine' : a.sfondo),
    scelte('Come appari', 'persona', { naturale: ['Al naturale'], ologramma: ['Ologramma anche tu', 'Nel colore dello stile scelto'] }, a.persona),
    scelte('Voce', 'voce', VOCE, a.voce), a.voce !== 'no' && frasiUtili(), scelte('Mani', 'gesti', GESTI, a.gesti), a.gesti === 'tutti' && gestiUtili(),
    scelte('Testa e occhi', 'testa', TESTA, a.testa), crea('button', { className: 'forte', textContent: 'Fatto', onclick: () => { vestito = false; tutto() } })].filter(Boolean))
}
const gestiUtili = () => crea('details', {}, crea('summary', { textContent: 'I gesti sul modello 3D' }), ...COSA_FANNO.map(([t, f]) => crea('p', {}, crea('b', { textContent: `${t}: ` }), f)))
const frasiUtili = () => crea('details', {}, crea('summary', { textContent: 'Cosa puoi dire' }), ...[
  ['Scene', 'avanti, indietro, vai alla slide tre, ultima slide, torna a (titolo)'],
  ['Slide e immagini', 'punto uno, prossimo punto, mostra (titolo della nota), apri (titolo), ingrandisci, riduci, mostra tutte, chiudi'],
  ['Modello', 'smonta, rimonta, ricostruisci, gira, ferma, ingrandisci, vista dall\'alto, vista dal basso, vista frontale, vista di lato, azzera, unità sette, mostra (definizione)'],
  ['Mentre indichi un pezzo', 'isola questo, togli questo, mostra tutto'],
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

function tutto() { vesti(); elencoScene(); disegna(); pannelloScena() }

// --- barra e tastiera

$('nome').addEventListener('input', e => { dati.titolo = e.target.value || 'Senza titolo'; document.title = `${dati.titolo} - VirtualP`; cambiato() })
$('annulla').addEventListener('click', annulla)
const apri = async modo => { clearTimeout(salvo); await salva(); if (!salvo) location.href = `/?p=${id}&scena=${i}&modo=${modo}` }
$('presenta').addEventListener('click', () => apri('webcam')); $('prova').addEventListener('click', () => apri('mouse'))
palco.addEventListener('pointerdown', e => { if ((e.target === palco || e.target === strato || e.target === $('fondo')) && voce !== null && !note) { voce = null; tutto() } })
addEventListener('keydown', e => {
  if (e.target.closest('input, textarea')) return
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
  $('nome').value = dati.titolo; document.title = `${dati.titolo} - VirtualP`; $('annulla').disabled = true; stato('Salvato'); tutto()
  if (domanda.has('nuova')) { $('nome').focus(); $('nome').select(); history.replaceState(null, '', `?p=${id}`) }
} catch (e) { avviso(e.message, 0); document.querySelectorAll('.barra button, .barra input').forEach(b => { b.disabled = true }) }
