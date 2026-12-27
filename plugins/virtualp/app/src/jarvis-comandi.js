// I comandi di Jarvis sullo schermo: avvio, modo del microfono, modello, tasto J, dito sul pulsante.
import { crea } from './archivio.js'
import { Azioni, puoConfermare, riassunto } from './azioni.js'
import { Jarvis } from './jarvis.js'
import { JarvisLive } from './jarvis-live.js'
import { mostraTabella } from './ricerche.js'
import { Registra } from './registra.js'

const STATI = { collego: 'Mi collego…', ascolto: 'Jarvis ascolta', 'ti ascolto': 'Ti ascolto', pensa: 'Ci penso…', parla: 'Jarvis parla', fermo: '' }
const LINGUE = { it: 'Risponde in italiano', en: 'Risponde in inglese', es: 'Risponde in spagnolo', fr: 'Risponde in francese', de: 'Risponde in tedesco', ar: 'Risponde in arabo' }
const MODELLI = { 'gpt-realtime-2.1': 'Voce completa', 'gpt-realtime-2.1-mini': 'Voce economica', live: 'Conversazione continua' }
const VOCI = { vesper: 'Vesper', meridian: 'Meridian', lino: 'Lino', marin: 'Marin', halo: 'Halo', senda: 'Senda' }
const AVVISO = 'Jarvis manda a OpenAI l’audio della stanza, la schermata quando la guarda e i dati del progetto così come sono (nomi, testi, documenti, schede del database), e si paga a consumo sulla tua chiave. Ripeti per avviarlo.'
const AVVISO_LIVE = 'Conversazione continua: finché è aperta OpenAI sente tutto quello che si dice nella stanza e si paga a tempo sulla tua chiave, anche mentre Jarvis tace. Ripeti per avviarla.'
const AVVISO_TRADUCI = 'La traduzione manda a OpenAI la tua voce mentre parli al pubblico, e si paga a tempo sulla tua chiave. Ripeti per avviarla.'
const leggi = (k, altro) => { try { return localStorage.getItem(k) ?? altro } catch { return altro } }
const tieni = (k, v) => { try { localStorage.setItem(k, v) } catch {} }

// contesto: ciò che le funzioni muovono, più sapere() -> testo per Jarvis e situazione() -> che cosa c'è adesso
export function comandiJarvis({ api, contesto, avviso, acceso, funzioni, esegui, dove: posto = 'presentazione', fermaVisita }) {
  const soloVoce = posto === 'costruttore'
  let lingua = leggi('jarvis-lingua', 'it'), conferme = leggi('jarvis-conferme', 'no') === 'si'
  let modo = leggi('jarvis-modo', 'tasto'), modello = leggi('jarvis-modello', 'gpt-realtime-2.1'), voceSua = leggi('jarvis-voce', 'vesper'), perche = '', conFinestra = false, aperte = false
  const premute = new Set() // cosa tiene premuto: 'tasto', 'mouse', 'mano'
  const stato = crea('p', { id: 'jarvis-stato', role: 'status' })
  const bottone = (id, testo, hit = 'comando') => { const b = crea('button', { id, textContent: testo }); b.dataset.hit = hit; return b }
  const avvio = bottone('jarvis-avvio', 'Jarvis'), parla = bottone('jarvis-parla', 'Tieni per parlare', 'tieni'), come = bottone('jarvis-modo', ''), quale = bottone('jarvis-modello', ''), conVoce = bottone('jarvis-voce', ''), parlaIn = bottone('jarvis-lingua', ''), chiede = bottone('jarvis-conferme', '')
  const scelte = bottone('jarvis-opzioni', 'Opzioni'), scatta = bottone('jarvis-foto', 'Foto'), gira = bottone('jarvis-registra', 'Registra'), via = bottone('jarvis-via', 'Avvia')
  via.hidden = true
  // la scheda di conferma: ciò che modifica il progetto parte solo da qui
  const titolo = crea('h2'), dove = crea('p'), dettagli = crea('pre'), si = bottone('jarvis-si', 'Conferma'), no = bottone('jarvis-no', 'No'), ferma = bottone('jarvis-ferma', 'Ferma')
  const carta = crea('div', { id: 'jarvis-conferma', role: 'alertdialog', hidden: true }, titolo, dove, dettagli, crea('div', {}, no, ferma, si))
  carta.dataset.hit = 'pannello'
  let aperta = 0
  const azioni = new Azioni({ api, conferme: () => conferme, scheda: q => {
    carta.hidden = !q
    if (!q) return
    titolo.textContent = q.titolo; dove.textContent = q.lavora ? 'In corso…' : q.codice ? 'Codice che verrà eseguito sul progetto. Confermalo col mouse o con Invio.' : `Chunk: ${q.chunk_nome}`
    dettagli.textContent = q.dettagli; dettagli.hidden = !q.dettagli
    si.hidden = no.hidden = !!q.lavora; ferma.hidden = !q.lavora
    if (q.codice) delete si.dataset.hit; else si.dataset.hit = 'comando' // il codice non si conferma col dito davanti alla webcam
    if (!q.lavora) aperta = performance.now()
  }, esito: (nome, r) => {
    avviso(riassunto(nome, r), 8000)
    jarvis().di(`Esito dell’azione «${nome}»: ${JSON.stringify(r)}`, `Dillo in una frase breve. Esito dell’azione, ${riassunto(nome, r)}.`)
  } })
  const conferma = fidato => { if (puoConfermare(performance.now() - aperta, fidato)) azioni.conferma() }
  si.addEventListener('click', e => { si.blur(); conferma(e.isTrusted) })
  no.addEventListener('click', () => { no.blur(); azioni.annulla() })
  ferma.addEventListener('click', () => { ferma.blur(); azioni.ferma() })

  const barra = crea('div', { id: 'jarvis' }, stato, via, parla, come, quale, conVoce, parlaIn, chiede, scelte, scatta, gira, avvio); scatta.hidden = gira.hidden = soloVoce

  async function salva(nome, blob) {
    try { return await api('PUT', `jarvis/file/${encodeURIComponent(nome)}`, blob) } catch (e) { // il disco o l'app non rispondono: non si perde
      crea('a', { href: URL.createObjectURL(blob), download: nome }).click()
      throw new Error(`${e.message}. Il file è nei Download.`)
    }
  }
  const registra = new Registra({ salva, stato: s => {
    via.hidden = s !== 'attesa'; gira.textContent = s === 'registro' ? 'Ferma registrazione' : 'Registra'; barra.classList.toggle('registra', registra.attivo)
    if (s === 'attesa') avviso('Per catturare lo schermo premi «Avvia» col mouse o con un tasto.', 10000)
  } })
  const esito = r => r?.errore ? avviso(r.errore, 8000) : r?.salvata && avviso(`Salvata in virtualp/registrazioni: ${r.salvata}`, 5000)
  const mostra = async p => { const r = await p; esito(r); return r }
  Object.assign(contesto, {
    foto: di => mostra(di === 'programma' ? api('POST', 'jarvis/vista', {}).then(r => (r.file ? { salvata: r.file } : { errore: r.error })) : registra.foto()),
    registra: si => mostra(registra.registra(si)),
  })
  scatta.addEventListener('click', () => { scatta.blur(); contesto.foto('virtualp') })
  gira.addEventListener('click', () => { gira.blur(); contesto.registra(!registra.attivo) })
  via.addEventListener('click', () => { via.blur(); mostra(registra.conferma()) })
  addEventListener('beforeunload', e => { if (registra.attivo) e.preventDefault() })

  // le schede del database compaiono in tabella se chi presenta ha chiesto di vederle
  const dopo = (nome, a, r) => { const tavola = document.getElementById('ricerca'); if (nome !== 'interroga_scavo' || !a.mostra || !r.righe || !tavola) return {}; mostraTabella(tavola, a.titolo || a.scheda, r); return { sullo_schermo: true } }
  const comuni = { api, funzioni, esegui: (n, a) => esegui(contesto, n, a), sente: f => registra.sente(f), azioni: (n, a) => azioni.chiedi(n, a), dopo, lingua: () => lingua, dove: posto, contesto: async () => String(await contesto.sapere?.() ?? ''), stato: s => {
    if (typeof s === 'object') return avviso(s.errore ?? s.nota, s.errore ? 10000 : 5000)
    stato.textContent = STATI[s] ?? s; barra.dataset.stato = s
    if (s === 'fermo') { premute.clear(); acceso(false) }
    disegna()
  } }
  const motori = { voce: new Jarvis({ ...comuni, modello: () => modello }), live: new JarvisLive({ ...comuni, voce: () => voceSua, situazione: () => contesto.situazione?.() ?? '', fermaVisita }) }
  const jarvis = () => (modello === 'live' ? motori.live : motori.voce) // la voce si cambia solo da spento
  function disegna() {
    const acceso = jarvis().acceso, live = modello === 'live'
    avvio.textContent = acceso ? 'Ferma Jarvis' : 'Jarvis'
    parla.hidden = !acceso || live || modo !== 'tasto'
    come.textContent = modo === 'tasto' ? 'Microfono: a tasto' : 'Microfono: sempre'
    quale.textContent = MODELLI[modello] ?? MODELLI['gpt-realtime-2.1']
    scelte.hidden = !!perche; scelte.setAttribute('aria-expanded', String(aperte)); scelte.textContent = aperte ? 'Chiudi opzioni' : 'Opzioni'
    quale.hidden = parlaIn.hidden = chiede.hidden = !!perche || !aperte // chiuse non coprono la scena
    come.hidden = quale.hidden || live; conVoce.hidden = quale.hidden || !live; conVoce.textContent = `Voce: ${VOCI[voceSua] ?? VOCI.vesper}`
    parlaIn.textContent = LINGUE[lingua] ?? LINGUE.it
    chiede.textContent = conferme ? 'Chiede conferma' : 'Esegue subito'
    parlaIn.disabled = quale.disabled = conVoce.disabled = acceso
  }
  // la prima volta si dice che cosa parte e a chi, e non parte niente
  function permesso(quale, testo) {
    if (!conFinestra || perche) { avviso(perche || 'Jarvis non risponde: riapri la presentazione dal programma.', 10000); return false }
    if (leggi(quale, '') === 'si') return true
    tieni(quale, 'si'); avviso(testo, 15000); return false
  }
  function accendi() {
    if (jarvis().acceso || !permesso('jarvis-avvisato', AVVISO) || (modello === 'live' && !permesso('jarvis-avvisato-live', AVVISO_LIVE))) return
    acceso(true); jarvis().avvia(modo)
  }
  const premi = chi => { premute.add(chi); jarvis().premi() }
  const lascia = chi => { if (premute.delete(chi) && !premute.size) jarvis().lascia() }

  avvio.addEventListener('click', () => { avvio.blur(); jarvis().acceso ? jarvis().ferma() : accendi() })
  scelte.addEventListener('click', () => { scelte.blur(); aperte = !aperte; disegna() })
  come.addEventListener('click', () => { come.blur(); modo = modo === 'tasto' ? 'sempre' : 'tasto'; tieni('jarvis-modo', modo); premute.clear(); jarvis().modo(modo); disegna() })
  quale.addEventListener('click', () => { quale.blur(); const m = Object.keys(MODELLI); modello = m[(m.indexOf(modello) + 1) % m.length]; tieni('jarvis-modello', modello); disegna() })
  conVoce.addEventListener('click', () => { conVoce.blur(); const v = Object.keys(VOCI); voceSua = v[(v.indexOf(voceSua) + 1) % v.length]; tieni('jarvis-voce', voceSua); disegna() })
  parlaIn.addEventListener('click', () => { parlaIn.blur(); const l = Object.keys(LINGUE); lingua = l[(l.indexOf(lingua) + 1) % l.length]; tieni('jarvis-lingua', lingua); disegna() })
  chiede.addEventListener('click', () => { chiede.blur(); conferme = !conferme; tieni('jarvis-conferme', conferme ? 'si' : 'no'); disegna() })
  parla.addEventListener('pointerdown', e => { if (e.pointerType) { parla.setPointerCapture?.(e.pointerId); premi('mouse') } })
  for (const fine of ['pointerup', 'pointercancel', 'lostpointercapture']) parla.addEventListener(fine, () => lascia('mouse'))
  addEventListener('blur', () => { premute.clear(); jarvis().lascia() })
  addEventListener('pagehide', () => jarvis().ferma())

  api('GET', 'jarvis').then(r => { perche = r.disponibile ? '' : r.perche; conFinestra = true; (document.getElementById('comandi') ?? document.body.lastElementChild).after(barra, carta); disegna() }).catch(() => {}) // senza server: niente Jarvis
  return {
    get motore() { return jarvis() }, get continuo() { return modello === 'live' }, get lingua() { return lingua },
    // Jarvis parla, o ascolta una domanda col tasto: ciò che si sente non è per il pubblico
    get parla() { return barra.dataset.stato === 'parla' },
    get occupato() { return barra.dataset.stato === 'parla' || (modo === 'tasto' && barra.dataset.stato === 'ti ascolto') },
    permessoTraduci: () => permesso('jarvis-avvisato-traduci', AVVISO_TRADUCI),
    sveglia() { if (!jarvis().acceso && (modello === 'live' || modo === 'sempre')) accendi() }, // chiamato per nome: col tasto non servirebbe
    tasto(k) { // Invio conferma ed Esc rifiuta la richiesta sullo schermo
      if (carta.hidden || (k !== 'enter' && k !== 'escape')) return false
      if (azioni.inAttesa) k === 'enter' ? conferma(true) : azioni.annulla()
      return true // mentre lavora Esc non deve portare via dalla presentazione: per fermare c'è "Ferma"
    },
    giu(e) { // tasto J
      if (!conFinestra || e.repeat) return
      if (!jarvis().acceso) return accendi()
      modo === 'tasto' && modello !== 'live' ? premi('tasto') : jarvis().ferma()
    },
    su() { lascia('tasto') },
    mano(si) { si ? (premute.has('mano') || (parla.classList.add('indicata'), premi('mano'))) : lascia('mano') },
  }
}
