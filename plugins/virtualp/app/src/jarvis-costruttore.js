// Jarvis nel costruttore: crea e cambia le scene a voce. Le modifiche sono funzioni pure, provate in test/costruttore.test.js
import { FORME, leggiTabella } from './tabella.js'
const testo = d => ({ type: 'string', description: d }), numero = d => ({ type: 'number', description: d })
export const CERCA_WEB = { type: 'function', name: 'cerca_web', description: 'Cerca informazioni fuori dal progetto: sul web o in archivi e riviste di archeologia e beni culturali. Da usare quando chiedono di cercare, di approfondire, confronti, storia di un luogo, notizie, o fatti precisi che il progetto non contiene. Dura qualche secondo.', parameters: { type: 'object', properties: { domanda: testo('Che cosa cercare, in una frase completa con luogo e argomento'), dove: { type: 'string', enum: ['web', 'archivi'], description: 'archivi: solo cataloghi, musei, riviste ed enciclopedie, per dati scientifici. web: tutto il resto' }, solo_voce: { type: 'boolean', description: 'Di norma false: i punti trovati compaiono sullo schermo con le fonti. true soltanto se chiedono di non mostrare nulla' } }, required: ['domanda', 'dove', 'solo_voce'], additionalProperties: false } }
export const COSTRUISCE = [
  { type: 'function', name: 'componi', description: 'Costruisce la presentazione: crea, modifica, sposta, duplica, elimina e apre le scene. Più operazioni si fanno in ordine in una sola chiamata. Compila solo i campi che servono.', parameters: { type: 'object', properties: { operazioni: { type: 'array', minItems: 1, maxItems: 30, items: { type: 'object', properties: {
    fai: { type: 'string', enum: ['crea', 'modifica', 'sposta', 'duplica', 'elimina', 'apri', 'nota', 'pezzo', 'titolo_presentazione'], description: 'crea: nuova scena in fondo, o dopo "scena". nota: aggiunge una nota da indicare su un\'immagine. pezzo: cambia nome, definizione o descrizione di un pezzo del modello o della pianta.' },
    scena: numero('Numero della scena, da 1. Vuoto per quella aperta; per crea è la scena dopo cui inserirla'), tipo: { type: 'string', enum: ['testo', 'schermate', 'mappa', 'grafico', 'tempo'], description: 'Per crea. grafico: numeri da una tabella. tempo: linea del tempo con eventi datati. mappa: scena geografica a tappe, dal generale al particolare. testo: slide scritta, con titolo e righe. schermate: scena vuota dove chi presenta metterà le immagini' },
    tabella: testo('Per i grafici: righe separate da a capo, colonne da punto e virgola, prima riga i titoli, decimali con la virgola. Esempio: Periodo;US\nBronzo;12\nFerro;20. Solo numeri che ti hanno detto o trovati nei dati'), forma: { type: 'string', enum: ['colonne', 'barre', 'linee', 'numeri'], description: 'Per i grafici. linee: andamento nel tempo. barre: nomi lunghi o classifiche. numeri: poche cifre in grande' }, unita: testo('Per i grafici: unità di misura'), fonte: testo('Per i grafici: da dove vengono i numeri'),
    eventi: { type: 'array', items: { type: 'object', properties: { data: testo('Per esempio 2200 a.C., XV secolo, 15/06/2018'), titolo: testo('Breve'), testo: testo('Una o due frasi') }, required: ['data', 'titolo'], additionalProperties: false }, description: 'Per la linea del tempo, in ordine di data: tutti gli eventi, anche quando la modifichi' },
    tappe: { type: 'array', items: { type: 'string' }, description: 'Per le mappe: nomi di luoghi veri, dal più grande al più piccolo, per esempio Toscana, San Gimignano, Torre Grossa' },
    titolo: testo('Titolo della scena, della nota, o nuovo nome del pezzo'), righe: { type: 'array', items: { type: 'string' }, description: 'Righe della slide di testo: da 2 a 5, massimo 12 parole ciascuna' }, appunti: testo('Appunti della scena: non si vedono in presentazione, Jarvis li usa per raccontarla'), posto: { type: 'string', enum: ['sinistra', 'destra', 'centro'] },
    a: numero('Per sposta: nuova posizione, da 1'), immagine: numero('Per nota, nelle scene di schermate: quale immagine, da 1'), x: numero('Per nota: percento da sinistra'), y: numero('Per nota: percento dall\'alto'), testo: testo('Testo della nota'), pezzo: testo('Nome o sigla del pezzo'), definizione: testo('Definizione del pezzo'), descrizione: testo('Descrizione del pezzo') }, required: ['fai'], additionalProperties: false } } }, required: ['operazioni'], additionalProperties: false } },
  { type: 'function', name: 'guarda', description: 'La presentazione com\'è adesso: tutte le scene con testi e note, e le immagini della scena aperta. Usalo prima di mettere note su un\'immagine o se ti chiedono che cosa c\'è.', parameters: { type: 'object', properties: {}, additionalProperties: false } },
  { type: 'function', name: 'annulla', description: 'Annulla l\'ultima modifica fatta.', parameters: { type: 'object', properties: {}, additionalProperties: false } },
  { type: 'function', name: 'cerca_nel_progetto', description: 'Cerca nei dati delle scene: unità, rapporti, descrizioni, documenti allegati.', parameters: { type: 'object', properties: { domanda: { type: 'string' } }, required: ['domanda'], additionalProperties: false } },
  { ...CERCA_WEB, parameters: { ...CERCA_WEB.parameters, properties: { ...CERCA_WEB.parameters.properties, solo_voce: { type: 'boolean', description: 'Sempre true' } } } },
]
const taglia = (t, n) => { t = String(t ?? '').trim(); return t.length > n ? `${t.slice(0, n - 1)}…` : t }
const eventi = v => (v ?? []).filter(e => e?.titolo?.trim() || e?.data?.trim()).slice(0, 30).map(e => ({ data: taglia(e.data, 40), titolo: taglia(e.titolo, 90), testo: taglia(e.testo, 600) }))
const POSTI = ['sinistra', 'destra', 'centro']
// cambia dati sul posto. unita(nome) -> nome interno del pezzo, o {errore}. Restituisce {apri} o {errore}
export function applica(dati, o, { aperta = 0, pezzo } = {}) {
  const n = o.scena ? Math.round(o.scena) - 1 : aperta, s = dati.scene[n], manca = { errore: `Non c'è la scena ${n + 1}: sono ${dati.scene.length}` }
  const righe = o.righe?.map(r => taglia(r, 160)).filter(Boolean).slice(0, 7)
  if (o.fai === 'titolo_presentazione') { if (!o.titolo?.trim()) return { errore: 'Manca il titolo' }; dati.titolo = taglia(o.titolo, 120); return { apri: aperta } }
  if (o.fai === 'crea') {
    const dove = o.scena ? Math.min(dati.scene.length, Math.max(0, Math.round(o.scena))) : dati.scene.length, base = { titolo: taglia(o.titolo, 120), ...(o.appunti && { appunti: taglia(o.appunti, 2000) }) }
    if (o.tipo === 'mappa' && !o.trovate?.length) return { errore: 'Servono i luoghi della mappa: non li trovo' }
    const lato = ['sinistra', 'destra', 'centro'].includes(o.posto) ? o.posto : 'destra'
    if (o.tipo === 'grafico') { const t = leggiTabella(o.tabella); if (t.errore) return { errore: t.errore }; dati.scene.splice(dove, 0, { tipo: 'grafico', ...base, tabella: o.tabella, forma: FORME[o.forma] ? o.forma : 'colonne', unita: taglia(o.unita, 20), fonte: taglia(o.fonte, 160), posto: lato }); return { apri: dove } }
    if (o.tipo === 'tempo') { const e = eventi(o.eventi); if (!e.length) return { errore: 'Servono gli eventi, con data e titolo' }; dati.scene.splice(dove, 0, { tipo: 'tempo', ...base, eventi: e, posto: o.posto ? lato : 'sinistra' }); return { apri: dove } }
    dati.scene.splice(dove, 0, o.tipo === 'mappa' ? { tipo: 'mappa', ...base, tappe: o.trovate, posto: ['sinistra', 'destra'].includes(o.posto) ? o.posto : 'centro' } : o.tipo === 'schermate' ? { tipo: 'schermate', ...base, schermate: [] } : { tipo: 'slide', ...base, righe: righe ?? [], posto: POSTI.includes(o.posto) ? o.posto : 'destra' }); return { apri: dove }
  }
  if (!s) return manca
  if (o.fai === 'apri') return { apri: n }
  if (o.fai === 'elimina') { dati.scene.splice(n, 1); return { apri: Math.max(0, Math.min(aperta, dati.scene.length - 1)) } }
  if (o.fai === 'duplica') { dati.scene.splice(n + 1, 0, structuredClone(s)); return { apri: n + 1 } }
  if (o.fai === 'sposta') { const a = Math.round(o.a) - 1; if (!(a >= 0 && a < dati.scene.length)) return { errore: `La posizione va da 1 a ${dati.scene.length}` }; dati.scene.splice(a, 0, ...dati.scene.splice(n, 1)); return { apri: a } }
  if (o.fai === 'nota') {
    const v = s.tipo === 'slide' ? s.file && s : s.tipo === 'schermate' ? s.schermate[(Math.round(o.immagine) || 1) - 1] : null; if (!v) return { errore: 'Le note si mettono sulle immagini, e qui non c\'è quell\'immagine' }
    const p = k => Math.min(100, Math.max(0, Math.round(+o[k] * 10) / 10)); if (![p('x'), p('y')].every(Number.isFinite)) return { errore: 'Serve il punto, x e y in percento: guarda prima l\'immagine' }
    ;(v.punti ??= []).push({ x: p('x'), y: p('y'), titolo: taglia(o.titolo, 80), testo: taglia(o.testo, 400) }); return { apri: n }
  }
  if (o.fai === 'pezzo') {
    if (s.tipo !== 'modello' && s.tipo !== 'pianta') return { errore: 'In questa scena non ci sono pezzi' }
    const u = pezzo?.(s, o.pezzo ?? '') ?? { errore: 'Pezzo non trovato' }; if (u.errore) return u
    const nuovi = Object.fromEntries([['sigla', o.titolo], ['definizione', o.definizione], ['descrizione', o.descrizione]].filter(([, v]) => v?.trim()).map(([k, v]) => [k, taglia(v, 2000)])); if (!Object.keys(nuovi).length) return { errore: 'Non è chiaro che cosa cambiare' }
    s.schede = { ...s.schede, [u.nome]: { ...s.schede?.[u.nome], ...nuovi } }; return { apri: n }
  }
  if (o.fai === 'modifica') {
    let fatto = false; const metti = (k, v) => { s[k] = v; fatto = true }
    if (o.tabella || o.forma || o.unita !== undefined || o.fonte !== undefined) { if (s.tipo !== 'grafico') return { errore: 'Questa scena non è un grafico' }; if (o.tabella) { const t = leggiTabella(o.tabella); if (t.errore) return { errore: t.errore }; metti('tabella', o.tabella) } if (FORME[o.forma]) metti('forma', o.forma); if (o.unita !== undefined) metti('unita', taglia(o.unita, 20)); if (o.fonte !== undefined) metti('fonte', taglia(o.fonte, 160)) }
    if (o.eventi?.length) { if (s.tipo !== 'tempo') return { errore: 'Questa scena non è una linea del tempo' }; const nuovi = eventi(o.eventi); if (!nuovi.length) return { errore: 'Servono gli eventi, con data e titolo' }; metti('eventi', nuovi.map(e => { const v = s.eventi?.find(x => x.titolo === e.titolo); return v?.file ? { ...e, file: v.file } : e })) }
    if (o.trovate?.length) { if (s.tipo !== 'mappa') return { errore: 'I luoghi stanno solo nelle mappe' }; metti('tappe', o.trovate) }
    if (o.titolo !== undefined) metti('titolo', taglia(o.titolo, 120)); if (o.appunti !== undefined) { if (o.appunti.trim()) s.appunti = taglia(o.appunti, 2000); else delete s.appunti; fatto = true }
    if (righe) { if (!s.righe) return { errore: 'Le righe ci sono solo nelle slide di testo' }; metti('righe', righe) }
    if (POSTI.includes(o.posto)) { if (s.tipo === 'schermate' || (s.tipo === 'scheda' && o.posto === 'centro')) return { errore: 'Questa scena non si sposta così' }; metti('posto', o.posto) }
    return fatto ? { apri: n } : { errore: 'Non è chiaro che cosa cambiare' }
  }
  return { errore: 'Operazione sconosciuta' }
}
// bella copia: scrivi(slide) -> slide riviste. Se qualcosa non torna si tengono i testi di partenza
export async function rivedi(operazioni, scrivi) {
  const quali = operazioni.filter(o => (o.fai === 'crea' || o.fai === 'modifica') && (o.righe?.length || o.appunti?.trim())); if (!quali.length) return operazioni
  const nuove = await scrivi(quali.map(o => ({ titolo: o.titolo ?? '', righe: o.righe ?? [], appunti: o.appunti ?? '' }))).catch(() => null); if (nuove?.length !== quali.length) return operazioni
  return operazioni.map(o => { const n = nuove[quali.indexOf(o)]; return n ? { ...o, ...(o.fai === 'crea' && n.titolo?.trim() && { titolo: n.titolo }), ...(o.righe?.length && n.righe?.length && { righe: n.righe }), ...(o.appunti?.trim() && n.appunti?.trim() && { appunti: n.appunti }) } : o })
}
const TIPI = { schermate: 'immagini intorno a chi parla', modello: 'modello 3D', pianta: 'pianta a fasi', mappa: 'mappa a tappe', grafico: 'grafico', tempo: 'linea del tempo', confronto: 'confronto prima e dopo' }
export const riassunto = dati => dati.scene.map((s, i) => ({ scena: i + 1, tipo: s.righe ? 'slide di testo' : s.tipo === 'slide' ? 'slide con immagine' : TIPI[s.tipo], titolo: s.titolo, righe: s.righe, tabella: s.tabella, forma: s.forma, eventi: s.eventi?.map(e => ({ data: e.data, titolo: e.titolo, testo: e.testo })), tappe: s.tappe?.map(t => t.nome), posto: s.posto, appunti: s.appunti, note: s.punti?.length ? s.punti.map(p => p.titolo) : undefined, immagini: s.schermate?.map(v => ({ titolo: v.titolo, testo: v.testo, note: v.punti?.map(p => p.titolo) })) }))
// ciò che Jarvis sa della presentazione quando comincia la conversazione
export const contestoCostruttore = (dati, aperta) => `"${dati.titolo}". Scena aperta: ${dati.scene.length ? aperta + 1 : 'nessuna'}.\n${taglia(JSON.stringify(riassunto(dati)), 14000)}`
