// Le funzioni con cui Jarvis guarda e muove la presentazione. Senza browser: provate in test/jarvis-funzioni.test.js
// contesto: { titoli(), indice(), tipo(), scena(), comando([nome, valore]) } - i comandi sono quelli della voce.
const testo = { type: 'string' }, numero = { type: 'integer' }, si = { type: 'boolean' }
const tra = (...v) => ({ type: 'string', enum: v })
const fn = (name, description, properties = {}, required = Object.keys(properties)) => ({ type: 'function', name, description, parameters: { type: 'object', properties, required } })
const NOME = { nome: { type: 'string', description: 'sigla (USM 7), numero o definizione dell’unità' } }

export function funzioni() {
  return [
    fn('cosa_vedi', 'Cosa c’è adesso sullo schermo: scena, unità, fasi, allegato e pagina aperti, dati di un grafico, eventi, misure, appunti di chi presenta.'),
    fn('mostra_unita', 'Indica un’unità stratigrafica e ne apre la scheda; restituisce i suoi dati.', NOME),
    fn('isola', 'Lascia in vista solo l’unità.', NOME), fn('togli', 'Nasconde l’unità.', NOME),
    fn('mostra_tutto', 'Rimette in vista tutte le unità.'),
    fn('smonta', 'Smonta (aperto) o rimonta il monumento.', { aperto: si }),
    fn('ricostruisci', 'Ricostruisce il monumento unità dopo unità.'),
    fn('fase', 'Mostra solo una fase (numero da 1, nell’ordine di cosa_vedi); senza numero tutte.', { numero }, []),
    fn('vista', 'Cambia il punto di vista.', { da: tra('alto', 'basso', 'fronte', 'lato', 'retro') }),
    fn('gira', 'Fa girare il modello, o lo ferma.', { verso: tra('destra', 'sinistra', 'stop') }),
    fn('grandezza', 'Ingrandisce (piu=true) o rimpicciolisce.', { piu: si }),
    fn('ripristina', 'Rimette tutto com’era all’inizio della scena.'),
    fn('cambia_scena', 'Va a un’altra scena (numero da 1) o avanti/indietro.', { numero, passo: tra('avanti', 'indietro') }, []),
    fn('apri_allegato', 'Apre un allegato (foto, video, pdf) di un’unità, o di quella indicata.', { nome: testo, tipo: tra('foto', 'video', 'pdf') }, []),
    fn('chiudi_allegato', 'Chiude l’allegato aperto.'),
    fn('video', 'Comanda il video aperto.', { azione: tra('avvia', 'pausa', 'capo') }),
    fn('pagina', 'Va a una pagina del documento aperto.', { numero }),
    fn('capoverso', 'Evidenzia un capoverso della pagina (numero da 1).', { numero }),
    fn('testo_pagina', 'Il testo della pagina del documento aperto.'),
    fn('segnalibro', 'Va a un segnalibro dei documenti, per titolo.', { titolo: testo }),
    fn('entra', 'Porta chi presenta dentro il modello, o fuori.', { dentro: si }),
    fn('cammina', 'Dentro il modello fa un passo.', { verso: tra('avanti', 'indietro', 'destra', 'sinistra') }),
    fn('apri_immagine', 'Nelle scene di immagini ne apre una, per titolo.', { titolo: testo }),
    fn('punto', 'Nelle scene di immagini va a una nota, per titolo.', { titolo: testo }),
    fn('chiudi_immagine', 'Nelle scene di immagini chiude quella aperta.'),
    fn('strato', 'Quando il modello ha i resti e la ricostruzione (strato in cosa_vedi): come è oggi, solo ricostruito, tutti e due, o ricostruzione in trasparenza.', { quale: tra('oggi', 'ricostruita', 'insieme', 'trasparente') }),
    fn('misura', 'Misura il modello o un’unità e restituisce i valori; "via" toglie le misure.', { cosa: tra('modello', 'tutto', 'altezza', 'perimetro', 'area', 'volume', 'via'), nome: { type: 'string', description: 'l’unità da misurare; senza, tutto il modello' } }, ['cosa']),
    fn('indica_dato', 'In un grafico, una linea del tempo o un confronto indica una voce, per titolo.', { titolo: testo }),
    fn('tabella', 'In un grafico mostra i numeri in tabella, o torna al grafico.', { si }),
    fn('foto', 'Salva un’immagine di quello che si vede: della presentazione (virtualp) o della vista aperta nel programma.', { di: tra('virtualp', 'programma') }),
    fn('registra', 'Avvia (si=true) o ferma e salva la registrazione della presentazione con le voci.', { si }),
  ]
}

const piatto = t => String(t ?? '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '')
const trova = (voci, cercato, ...campi) => { const t = piatto(cercato); return t ? voci.findIndex(v => campi.some(c => piatto(v[c]) === t)) : -1 }
const PASSI = { avanti: [0, 1], indietro: [0, -1], destra: [1, 0], sinistra: [-1, 0] }
const manca = errore => ({ errore })

async function manda(contesto, nome, v) {
  const t = await contesto.comando(v === undefined ? [nome] : [nome, v])
  return typeof t === 'string' && t ? { nota: t } : { fatto: true }
}
function unita(contesto, nome) {
  const u = contesto.scena()?.nomi?.unita
  if (!u) return manca('Questa scena non ha unità: cambia scena.')
  const i = trova(u, nome, 'sigla', 'nome', 'definizione')
  return i < 0 ? manca(`Non c’è «${nome}» in questa scena. Ci sono: ${u.map(x => x.sigla).join(', ')}`) : { i, u: u[i] }
}
const scheda = u => ({ sigla: u.sigla, definizione: u.definizione, descrizione: u.descrizione, fase: u.fase?.nome ?? null, volume_m3: u.volume, ipotesi: u.ipotesi, rapporti: u.rapporti, allegati: (u.media ?? []).map(m => m.titolo || m.file) })

const AZIONI = {
  cosa_vedi(c) {
    const s = c.scena(), n = s?.nomi ?? {}, q = s?.visore, u = (s?.info ?? s?.attiva)?.unita
    return { scena: c.titoli()[c.indice()], numero: c.indice() + 1, scene: c.titoli(), tipo: c.tipo(),
      unita: n.unita?.map(x => ({ sigla: x.sigla, definizione: x.definizione, fase: x.fase?.nome ?? null })), fasi: n.fasi,
      indicata: u?.sigla ?? null, immagini: n.immagini, note: n.punti?.map(p => p.titolo), segnalibri: n.segnalibri?.map(x => x.titolo), dentro_il_modello: n.dentro, strato: s?.strato || undefined, misure: s?.metro?.dati || undefined, voci: n.voci?.map(v => v.dati), voce_indicata: s?.datoScelto?.titolo, appunti: c.appunti?.() || undefined,
      allegato: q?.aperto ? { tipo: q.tipo, titolo: q.m?.titolo ?? '', ...(q.doc ? { pagina: q.doc.n, pagine: q.doc.pagine } : {}) } : null }
  },
  async mostra_unita(c, { nome }) { const t = unita(c, nome); if (t.errore) return t; await manda(c, 'scheda', t.i); return { unita: scheda(t.u) } },
  async isola(c, { nome }) { const t = unita(c, nome); if (t.errore) return t; await manda(c, 'scheda', t.i); return manda(c, 'isola') },
  async togli(c, { nome }) { const t = unita(c, nome); if (t.errore) return t; await manda(c, 'scheda', t.i); return manda(c, 'togli') },
  mostra_tutto: c => manda(c, 'mostra'),
  smonta: (c, { aperto }) => manda(c, 'smonta', aperto ? 1 : 0),
  ricostruisci: c => manda(c, 'costruisci'),
  fase: (c, { numero }) => manda(c, 'fase', numero ? numero - 1 : null),
  vista: (c, { da }) => manda(c, 'vista', da),
  gira: (c, { verso }) => manda(c, 'ruota', { destra: 1, sinistra: -1, stop: 0 }[verso] ?? 0),
  grandezza: (c, { piu }) => manda(c, 'grandezza', piu ? 1 : -1),
  ripristina: c => manda(c, 'azzera'),
  cambia_scena: (c, { numero, passo }) => manda(c, 'scena', numero ? numero - 1 : passo === 'indietro' ? '-1' : '+1'),
  async apri_allegato(c, { nome, tipo }) {
    if (nome) {
      const t = unita(c, nome)
      if (t.errore) return t
      if (!t.u.media?.length) return manca(`${t.u.sigla} non ha allegati`)
      await manda(c, 'scheda', t.i)
    }
    return manda(c, 'media', tipo === 'foto' || !tipo ? 0 : tipo)
  },
  chiudi_allegato: c => manda(c, 'media', null),
  video: (c, { azione }) => manda(c, 'video', azione),
  pagina: (c, { numero }) => manda(c, 'pagina', numero),
  capoverso: (c, { numero }) => manda(c, 'capoverso', numero),
  async testo_pagina(c) {
    const d = c.scena()?.visore?.aperto ? c.scena().visore.doc : null
    if (!d) return manca('Non c’è un documento aperto')
    await d.pronto
    return d.voci.length ? { pagina: d.n, testo: d.voci.map(v => v.testo).join('\n\n') } : manca('In questa pagina non c’è testo: forse è una scansione')
  },
  segnalibro(c, { titolo }) {
    const s = c.scena()?.nomi?.segnalibri ?? [], i = trova(s, titolo, 'titolo')
    return i < 0 ? manca(`Segnalibro non trovato. Ci sono: ${s.map(x => x.titolo).join(', ') || 'nessuno'}`) : manda(c, 'segnalibro', s[i].dove)
  },
  entra: (c, { dentro }) => manda(c, 'entra', !!dentro),
  cammina: (c, { verso }) => manda(c, 'cammina', PASSI[verso] ?? [0, 0]),
  apri_immagine(c, { titolo }) {
    const v = c.scena()?.nomi?.immagini ?? [], i = v.findIndex(x => piatto(x) === piatto(titolo))
    return i < 0 ? manca(`Immagine non trovata. Ci sono: ${v.join(', ') || 'nessuna'}`) : manda(c, 'apri', i)
  },
  punto(c, { titolo }) {
    const p = c.scena()?.nomi?.punti ?? [], i = trova(p, titolo, 'titolo')
    return i < 0 ? manca(`Nota non trovata. Ci sono: ${p.map(x => x.titolo).join(', ') || 'nessuna'}`) : manda(c, 'punto', p[i].dove)
  },
  chiudi_immagine: c => manda(c, 'chiudi'),
  strato: (c, { quale }) => (c.scena()?.strato ? manda(c, 'strato', quale) : manca('Qui non ci sono i resti insieme alla ricostruzione: nel costruttore si accende con «Materiali veri».')),
  async misura(c, { cosa, nome }) {
    if (!c.scena()?.metro) return manca('In questa scena non c’è un modello da misurare')
    if (nome && cosa !== 'via') { const t = unita(c, nome); if (t.errore) return t; await manda(c, 'scheda', t.i) }
    const r = await manda(c, 'misura', !nome && cosa !== 'via' ? 'modello' : cosa === 'modello' ? 'tutto' : cosa), misure = c.scena().metro.dati
    return cosa !== 'via' && misure && !r.nota ? { misure } : r
  },
  indica_dato(c, { titolo }) {
    const v = c.scena()?.nomi?.voci ?? [], i = trova(v, titolo, 'titolo')
    return i < 0 ? manca(`Voce non trovata. Ci sono: ${v.map(x => x.titolo).join(', ') || 'nessuna'}`) : manda(c, 'voce', i)
  },
  tabella: (c, { si }) => manda(c, 'tabella', !!si),
  foto: (c, { di }) => c.foto(di === 'programma' ? 'programma' : 'virtualp'),
  registra: (c, { si }) => c.registra(!!si),
}

export async function esegui(contesto, nome, args = {}) {
  if (!Object.hasOwn(AZIONI, nome)) return manca(`Funzione sconosciuta: ${nome}`)
  try { return await AZIONI[nome](contesto, args ?? {}) } catch (e) { return manca(e.message) }
}
