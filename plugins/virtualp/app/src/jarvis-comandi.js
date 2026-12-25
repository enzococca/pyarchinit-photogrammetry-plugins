// I comandi di Jarvis sullo schermo: avvio, modo del microfono, modello, tasto J, dito sul pulsante.
import { crea } from './archivio.js'
import { Jarvis } from './jarvis.js'
import { esegui, funzioni } from './jarvis-funzioni.js'
import { Registra } from './registra.js'

const STATI = { collego: 'Mi collego…', ascolto: 'Jarvis ascolta', 'ti ascolto': 'Ti ascolto', pensa: 'Ci penso…', parla: 'Jarvis parla', fermo: '' }
const MODELLI = { 'gpt-realtime-2.1': 'Voce completa', 'gpt-realtime-2.1-mini': 'Voce economica' }
const AVVISO = 'Jarvis manda a OpenAI l’audio della stanza e i dati del progetto così come sono (nomi, testi, documenti), e si paga a consumo sulla tua chiave. Premi di nuovo per avviarlo.'
const leggi = (k, altro) => { try { return localStorage.getItem(k) ?? altro } catch { return altro } }
const tieni = (k, v) => { try { localStorage.setItem(k, v) } catch {} }

export function comandiJarvis({ api, contesto, avviso, acceso }) {
  let modo = leggi('jarvis-modo', 'tasto'), modello = leggi('jarvis-modello', 'gpt-realtime-2.1'), perche = '', conFinestra = false
  const premute = new Set() // cosa tiene premuto: 'tasto', 'mouse', 'mano'
  const stato = crea('p', { id: 'jarvis-stato', role: 'status' })
  const bottone = (id, testo, hit = 'comando') => { const b = crea('button', { id, textContent: testo }); b.dataset.hit = hit; return b }
  const avvio = bottone('jarvis-avvio', 'Jarvis'), parla = bottone('jarvis-parla', 'Tieni per parlare', 'tieni'), come = bottone('jarvis-modo', ''), quale = bottone('jarvis-modello', '')
  const scatta = bottone('jarvis-foto', 'Foto'), gira = bottone('jarvis-registra', 'Registra'), via = bottone('jarvis-via', 'Avvia')
  via.hidden = true
  const barra = crea('div', { id: 'jarvis' }, stato, via, parla, scatta, gira, come, quale, avvio)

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

  const jarvis = new Jarvis({ api, funzioni: funzioni(), esegui: (n, a) => esegui(contesto, n, a), modello: () => modello, sente: f => registra.sente(f), stato: s => {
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
    come.hidden = quale.hidden = !!perche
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
  come.addEventListener('click', () => { come.blur(); modo = modo === 'tasto' ? 'sempre' : 'tasto'; tieni('jarvis-modo', modo); premute.clear(); jarvis.modo(modo); disegna() })
  quale.addEventListener('click', () => { quale.blur(); modello = Object.keys(MODELLI)[+(modello === 'gpt-realtime-2.1')]; tieni('jarvis-modello', modello); disegna() })
  parla.addEventListener('pointerdown', e => { if (e.pointerType) { parla.setPointerCapture?.(e.pointerId); premi('mouse') } })
  for (const fine of ['pointerup', 'pointercancel', 'lostpointercapture']) parla.addEventListener(fine, () => lascia('mouse'))
  addEventListener('blur', () => { premute.clear(); jarvis.lascia() })
  addEventListener('pagehide', () => jarvis.ferma())

  api('GET', 'jarvis').then(r => { perche = r.disponibile ? '' : r.perche; conFinestra = true; document.getElementById('comandi').after(barra); disegna() }).catch(() => {}) // senza server: niente Jarvis
  return {
    jarvis,
    giu(e) { // tasto J
      if (!conFinestra || e.repeat) return
      if (!jarvis.acceso) return accendi()
      modo === 'tasto' ? premi('tasto') : jarvis.ferma()
    },
    su() { lascia('tasto') },
    mano(si) { si ? (premute.has('mano') || (parla.classList.add('indicata'), premi('mano'))) : lascia('mano') },
  }
}
