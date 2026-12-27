// I comandi di Jarvis sullo schermo: avvio, modo del microfono, modello, tasto J, dito sul pulsante.
import { crea } from './archivio.js'
import { Azioni, puoConfermare, riassunto } from './azioni.js'
import { Jarvis } from './jarvis.js'
import { esegui, funzioni } from './jarvis-funzioni.js'
import { Registra } from './registra.js'

const STATI = { collego: 'Mi collego…', ascolto: 'Jarvis ascolta', 'ti ascolto': 'Ti ascolto', pensa: 'Ci penso…', parla: 'Jarvis parla', fermo: '' }
const LINGUE = { it: 'Risponde in italiano', en: 'Risponde in inglese', es: 'Risponde in spagnolo', fr: 'Risponde in francese', de: 'Risponde in tedesco', ar: 'Risponde in arabo' }
const MODELLI = { 'gpt-realtime-2.1': 'Voce completa', 'gpt-realtime-2.1-mini': 'Voce economica' }
const AVVISO = 'Jarvis manda a OpenAI l’audio della stanza e i dati del progetto così come sono (nomi, testi, documenti), e si paga a consumo sulla tua chiave. Premi di nuovo per avviarlo.'
const leggi = (k, altro) => { try { return localStorage.getItem(k) ?? altro } catch { return altro } }
const tieni = (k, v) => { try { localStorage.setItem(k, v) } catch {} }

export function comandiJarvis({ api, contesto, avviso, acceso }) {
  let lingua = leggi('jarvis-lingua', 'it'), conferme = leggi('jarvis-conferme', 'no') === 'si'
  let modo = leggi('jarvis-modo', 'tasto'), modello = leggi('jarvis-modello', 'gpt-realtime-2.1'), perche = '', conFinestra = false, aperte = false
  const premute = new Set() // cosa tiene premuto: 'tasto', 'mouse', 'mano'
  const stato = crea('p', { id: 'jarvis-stato', role: 'status' })
  const bottone = (id, testo, hit = 'comando') => { const b = crea('button', { id, textContent: testo }); b.dataset.hit = hit; return b }
  const avvio = bottone('jarvis-avvio', 'Jarvis'), parla = bottone('jarvis-parla', 'Tieni per parlare', 'tieni'), come = bottone('jarvis-modo', ''), quale = bottone('jarvis-modello', ''), parlaIn = bottone('jarvis-lingua', ''), chiede = bottone('jarvis-conferme', '')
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
    jarvis.di(`Esito dell’azione «${nome}»: ${JSON.stringify(r)}`)
  } })
  const conferma = fidato => { if (puoConfermare(performance.now() - aperta, fidato)) azioni.conferma() }
  si.addEventListener('click', e => { si.blur(); conferma(e.isTrusted) })
  no.addEventListener('click', () => { no.blur(); azioni.annulla() })
  ferma.addEventListener('click', () => { ferma.blur(); azioni.ferma() })

  const barra = crea('div', { id: 'jarvis' }, stato, via, parla, come, quale, parlaIn, chiede, scelte, scatta, gira, avvio)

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

  const jarvis = new Jarvis({ api, funzioni: funzioni(), esegui: (n, a) => esegui(contesto, n, a), modello: () => modello, sente: f => registra.sente(f), azioni: (n, a) => azioni.chiedi(n, a), lingua: () => lingua, stato: s => {
    if (typeof s === 'object') return avviso(s.errore, 10000)
    stato.textContent = STATI[s] ?? s; barra.dataset.stato = s
    if (s === 'fermo') { premute.clear(); acceso(false) }
    disegna()
  } })
  function disegna() {
    avvio.textContent = jarvis.acceso ? 'Ferma Jarvis' : 'Jarvis'
    parla.hidden = !jarvis.acceso || modo !== 'tasto'
    come.textContent = modo === 'tasto' ? 'Microfono: a tasto' : 'Microfono: sempre'
    quale.textContent = MODELLI[modello] ?? MODELLI['gpt-realtime-2.1']
    scelte.hidden = !!perche; scelte.setAttribute('aria-expanded', String(aperte)); scelte.textContent = aperte ? 'Chiudi opzioni' : 'Opzioni'
    come.hidden = quale.hidden = parlaIn.hidden = chiede.hidden = !!perche || !aperte // chiuse non coprono la scena
    parlaIn.textContent = LINGUE[lingua] ?? LINGUE.it
    chiede.textContent = conferme ? 'Chiede conferma' : 'Esegue subito'
    parlaIn.disabled = jarvis.acceso
    quale.disabled = jarvis.acceso
  }
  function accendi() {
    if (jarvis.acceso) return
    if (perche) return avviso(perche, 10000)
    if (leggi('jarvis-avvisato', '') !== 'si') { tieni('jarvis-avvisato', 'si'); return avviso(AVVISO, 15000) }
    acceso(true); jarvis.avvia(modo)
  }
  const premi = chi => { premute.add(chi); jarvis.premi() }
  const lascia = chi => { if (premute.delete(chi) && !premute.size) jarvis.lascia() }

  avvio.addEventListener('click', () => { avvio.blur(); jarvis.acceso ? jarvis.ferma() : accendi() })
  scelte.addEventListener('click', () => { scelte.blur(); aperte = !aperte; disegna() })
  come.addEventListener('click', () => { come.blur(); modo = modo === 'tasto' ? 'sempre' : 'tasto'; tieni('jarvis-modo', modo); premute.clear(); jarvis.modo(modo); disegna() })
  quale.addEventListener('click', () => { quale.blur(); modello = Object.keys(MODELLI)[+(modello === 'gpt-realtime-2.1')]; tieni('jarvis-modello', modello); disegna() })
  parlaIn.addEventListener('click', () => { parlaIn.blur(); const l = Object.keys(LINGUE); lingua = l[(l.indexOf(lingua) + 1) % l.length]; tieni('jarvis-lingua', lingua); disegna() })
  chiede.addEventListener('click', () => { chiede.blur(); conferme = !conferme; tieni('jarvis-conferme', conferme ? 'si' : 'no'); disegna() })
  parla.addEventListener('pointerdown', e => { if (e.pointerType) { parla.setPointerCapture?.(e.pointerId); premi('mouse') } })
  for (const fine of ['pointerup', 'pointercancel', 'lostpointercapture']) parla.addEventListener(fine, () => lascia('mouse'))
  addEventListener('blur', () => { premute.clear(); jarvis.lascia() })
  addEventListener('pagehide', () => jarvis.ferma())

  api('GET', 'jarvis').then(r => { perche = r.disponibile ? '' : r.perche; conFinestra = true; document.getElementById('comandi').after(barra, carta); disegna() }).catch(() => {}) // senza server: niente Jarvis
  return {
    jarvis,
    tasto(k) { // Invio conferma ed Esc rifiuta la richiesta sullo schermo
      if (carta.hidden || (k !== 'enter' && k !== 'escape')) return false
      if (azioni.inAttesa) k === 'enter' ? conferma(true) : azioni.annulla()
      return true // mentre lavora Esc non deve portare via dalla presentazione: per fermare c'è "Ferma"
    },
    giu(e) { // tasto J
      if (!conFinestra || e.repeat) return
      if (!jarvis.acceso) return accendi()
      modo === 'tasto' ? premi('tasto') : jarvis.ferma()
    },
    su() { lascia('tasto') },
    mano(si) { si ? (premute.has('mano') || (parla.classList.add('indicata'), premi('mano'))) : lascia('mano') },
  }
}
