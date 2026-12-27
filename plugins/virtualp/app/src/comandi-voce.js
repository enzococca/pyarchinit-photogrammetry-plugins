// Dalle parole ai comandi. Senza browser e senza microfono: provato in test/voce.test.js
import { LINGUE } from './lingue.js'
export const CHIAVE = 'computer', JARVIS = 'jarvis' // "Jarvis, smonta" vale come "Computer, smonta"
const UNITA = ['zero', 'uno', 'due', 'tre', 'quattro', 'cinque', 'sei', 'sette', 'otto', 'nove', 'dieci', 'undici', 'dodici', 'tredici', 'quattordici', 'quindici', 'sedici', 'diciassette', 'diciotto', 'diciannove']
const DECINE = ['', '', 'venti', 'trenta', 'quaranta', 'cinquanta', 'sessanta', 'settanta', 'ottanta', 'novanta']
export function inLettere(n) {
  if (n < 20) return UNITA[n]
  if (n < 100) { const d = DECINE[Math.floor(n / 10)], u = n % 10; return u ? (u === 1 || u === 8 ? d.slice(0, -1) : d) + UNITA[u] : d }
  if (n < 1000) return (n < 200 ? '' : UNITA[Math.floor(n / 100)]) + 'cento' + (n % 100 ? inLettere(n % 100) : '')
  return String(n).split('').map(c => UNITA[+c]).join(' ') // i numeri lunghi si dicono cifra per cifra
}
export const pulita = t => String(t ?? '').toLowerCase().replace(/[’']/g, ' ').replace(/\d+/g, n => ` ${inLettere(+n)} `).replace(/[^a-zàèéìíòóùú ]+/g, ' ').replace(/\s+/g, ' ').trim()

const ORDINALI = ['prima', 'seconda', 'terza', 'quarta', 'quinta', 'sesta', 'settima', 'ottava', 'nona', 'decima']
// Ogni azione ha più modi di dirla. L'azione è [nome, valore].
const OVUNQUE = [
  [['avanti', 'prossima slide', 'slide successiva', 'scena successiva', 'vai avanti'], ['scena', '+1']],
  [['indietro', 'torna indietro', 'slide precedente', 'scena precedente', 'torna alla slide precedente'], ['scena', '-1']],
  [['torna all inizio', 'ricomincia'], ['scena', 0]], [['ultima slide', 'ultima scena'], ['scena', -1]],
  [['nascondi i pulsanti', 'nascondi pulsanti'], ['pulsanti', false]], [['mostra i pulsanti', 'mostra pulsanti'], ['pulsanti', true]],
  [['ingrandisci', 'più grande', 'ingrandisci questo', 'ingrandisci questa'], ['grandezza', 1]], [['più piccolo', 'più piccola', 'riduci'], ['grandezza', -1]],
  [['nascondimi', 'nascondi la persona', 'togli la persona'], ['persona', 'nascosta']], [['mettimi in piccolo', 'fammi piccolo', 'fammi piccola', 'mettimi in basso'], ['persona', 'piccola']], [['figura intera', 'fammi vedere', 'torna grande', 'mostra la persona'], ['persona', 'intera']],
  [['cosa posso dire', 'mostra le frasi', 'aiuto'], ['frasi', true]], [['nascondi le frasi', 'chiudi le frasi'], ['frasi', false]],
  ...Object.entries(LINGUE).map(([k, l]) => [[`traduci in ${l}`, `sottotitoli in ${l}`], ['traduci', k]]), [['togli i sottotitoli', 'smetti di tradurre'], ['traduci', null]], [['ferma la visita', 'interrompi la visita'], ['visita', false]],
  [['azzera', 'resetta', 'ripristina', 'rimetti a posto'], ['azzera']],
]
const MODELLO = [
  [['smonta', 'esplodi', 'smonta tutto', 'apri il modello', 'separa i pezzi'], ['smonta', 1]], [['rimonta', 'chiudi il modello', 'rimonta tutto', 'unisci i pezzi'], ['smonta', 0]],
  [['ricostruisci', 'costruisci', 'ricostruisci per fasi'], ['costruisci']],
  [['gira', 'ruota', 'fallo girare', 'falla girare'], ['ruota', 1]], [['gira al contrario'], ['ruota', -1]], [['ferma', 'fermati', 'stop', 'basta'], ['ruota', 0]],
  [['vista dall alto', 'vista alta'], ['vista', 'alto']], [['vista dal basso', 'vista bassa'], ['vista', 'basso']], [['vista frontale', 'vista di fronte'], ['vista', 'fronte']], [['vista di lato', 'vista laterale'], ['vista', 'lato']], [['vista da dietro'], ['vista', 'retro']],
  [['isola', 'isola questo', 'isola questa', 'solo questo', 'solo questa'], ['isola']], [['togli', 'togli questo', 'togli questa', 'nascondi questo', 'nascondi questa'], ['togli']],
  [['mostra tutto', 'fai vedere tutto'], ['mostra']], [['chiudi', 'chiudi la scheda'], ['scheda', null]],
]
// originale e ricostruzione nella stessa scena
const STRATI = [
  [['com è oggi', 'com è adesso', 'solo l originale', 'mostra l originale', 'mostra i resti'], ['strato', 'oggi']], [['ricostruita', 'solo la ricostruzione', 'mostra la ricostruzione', 'com era', 'com era prima'], ['strato', 'ricostruita']],
  [['insieme', 'tutti e due', 'mostra tutti e due', 'originale e ricostruzione', 'mostra originale e ricostruzione'], ['strato', 'insieme']], [['in trasparenza', 'ricostruzione in trasparenza', 'mostra in trasparenza'], ['strato', 'trasparente']],
]
const ENTRA = [[['entra', 'entra dentro', 'entra nel modello', 'portami dentro'], ['entra', true]]]
// dentro il modello "avanti" e "indietro" sono passi; per le slide resta "prossima slide"
const DENTRO = [
  [['esci', 'esci fuori', 'esci dal modello', 'torna fuori'], ['entra', false]],
  [['avanti', 'vai avanti', 'cammina', 'cammina avanti'], ['cammina', [0, 1]]], [['indietro', 'torna indietro', 'vai indietro'], ['cammina', [0, -1]]],
  [['a destra', 'vai a destra', 'destra'], ['cammina', [1, 0]]], [['a sinistra', 'vai a sinistra', 'sinistra'], ['cammina', [-1, 0]]],
  [['sali', 'vai su', 'piano di sopra', 'sali al piano di sopra'], ['sali', 1]], [['scendi', 'vai giù', 'piano di sotto', 'scendi al piano di sotto'], ['sali', -1]],
  [['girati', 'voltati'], ['volta', Math.PI]], [['guarda a destra', 'gira a destra'], ['volta', Math.PI / 4]], [['guarda a sinistra', 'gira a sinistra'], ['volta', -Math.PI / 4]],
]
const MISURE = [
  [['misura la distanza', 'misura una distanza', 'misura tra due punti', 'prendi una misura'], ['misura', 'distanza']], [['traccia un area', 'disegna un area', 'misura un contorno'], ['misura', 'traccia']],
  [['misura questo', 'misura questa', 'quanto misura', 'mostra le misure'], ['misura', 'tutto']], [['misura l altezza', 'quanto è alto', 'quanto è alta'], ['misura', 'altezza']],
  [['misura il perimetro', 'mostra il perimetro'], ['misura', 'perimetro']], [['misura l area', 'mostra l area', 'misura la superficie'], ['misura', 'area']], [['misura il volume', 'mostra il volume'], ['misura', 'volume']],
  [['misura tutto', 'misura il modello', 'misura tutto il modello'], ['misura', 'modello']],
]
const MISURANDO = [
  [['togli le misure', 'nascondi le misure', 'cancella le misure', 'fine misure'], ['misura', 'via']],
]
const A_PUNTI = [[['segna il punto', 'segna qui', 'segna'], ['misura', 'segna']], [['chiudi l area', 'chiudi il contorno'], ['misura', 'chiudi']], [['togli il punto', 'togli l ultimo punto'], ['misura', 'annulla']]]
const CHIEDI = [[['cos è questo', 'cos è questa', 'che cos è', 'che cosa è', 'cosa è questo', 'cosa è questa', 'mostra la scheda'], ['chiedi']]]
const MEDIA = [
  [['mostra le foto', 'mostra la foto', 'mostra foto', 'apri le foto', 'apri la foto', 'mostra gli allegati', 'apri gli allegati'], ['media', 0]],
  [['mostra il video', 'apri il video', 'avvia il video', 'fai partire il video'], ['video', 'avvia']], [['mostra il documento', 'apri il documento'], ['media', 'pdf']],
  [['prossima foto', 'foto successiva', 'altra foto'], ['media', '+1']], [['foto precedente'], ['media', '-1']],
  [['chiudi la foto', 'chiudi le foto', 'chiudi foto', 'chiudi il video'], ['media', null]],
]
// la torre del codice
const CODICE = [
  [['mostra il codice', 'fammi vedere il codice', 'apri il codice'], ['codice', true]], [['nascondi il codice', 'chiudi il codice', 'senza codice'], ['codice', false]],
  [['segui il percorso', 'inizia il percorso', 'mostra il percorso', 'il viaggio di una unità', 'fai partire il percorso'], ['percorso', true]], [['fine percorso', 'esci dal percorso', 'chiudi il percorso'], ['percorso', false]],
]
const PASSI = [[['avanti', 'prossimo passo', 'passo successivo', 'e poi', 'vai avanti'], ['passo', 1]], [['indietro', 'passo precedente', 'torna indietro', 'passo prima'], ['passo', -1]]]
// con un allegato aperto; vengono prima delle altre: "ingrandisci" e "ferma" valgono per lui
const RIQUADRO = [
  [['ingrandisci', 'più grande', 'a tutto schermo'], ['riquadro', true]], [['riduci', 'più piccolo', 'in piccolo', 'mettilo in piccolo'], ['riquadro', false]],
  [['chiudi', 'chiudi il documento', 'chiudi l allegato'], ['media', null]], [['altro allegato', 'prossimo allegato'], ['media', '+1']],
]
const FILMATO = [[['pausa', 'ferma', 'ferma il video', 'metti in pausa', 'stop'], ['video', 'pausa']], [['riparti', 'riprendi', 'continua il video', 'fai ripartire il video'], ['video', 'avvia']], [['da capo', 'ricomincia il video', 'riavvia il video'], ['video', 'capo']]]
const CARTE = [
  [['prossima pagina', 'pagina successiva', 'pagina dopo', 'volta pagina'], ['pagina', '+1']], [['pagina precedente', 'pagina prima'], ['pagina', '-1']],
  [['prossimo capoverso', 'capoverso successivo', 'prossimo paragrafo', 'paragrafo successivo'], ['capoverso', '+1']], [['capoverso precedente', 'paragrafo precedente'], ['capoverso', '-1']],
  [['tutta la pagina', 'pagina intera'], ['capoverso', null]],
  [['leggi', 'leggi ad alta voce', 'leggimi', 'leggi il capoverso', 'leggi la pagina'], ['leggi', true]],
  [['smetti di leggere', 'basta leggere', 'ferma la lettura', 'silenzio', 'stop', 'basta'], ['leggi', false]],
]
const MAPPA = [
  [['più vicino', 'avanti', 'vai avanti', 'avvicinati', 'prossima tappa', 'scendi'], ['tappa', '+1']], [['più lontano', 'indietro', 'torna indietro', 'allontanati', 'tappa precedente', 'sali'], ['tappa', '-1']],
  [['cosa c è intorno', 'mostra i dintorni', 'intorno', 'che cosa c è qui intorno'], ['intorno']], [['satellite', 'vista satellite', 'mostra il satellite'], ['satellite', true]], [['mostra la mappa', 'togli il satellite'], ['satellite', false]],
  [['gira', 'gira intorno', 'gira la mappa'], ['ruota', 1]], [['gira al contrario'], ['ruota', -1]], [['ferma', 'fermati', 'stop', 'basta'], ['ruota', 0]], [['vista dall alto'], ['vista', 'alto']], [['vista inclinata', 'vista frontale'], ['vista', 'fronte']], [['chiudi', 'chiudi la scheda'], ['scheda', null]],
]
// grafici, linea del tempo, confronto: cose da indicare una alla volta
const DATI = [[['prossimo dato', 'dato successivo'], ['voce', '+1']], [['dato precedente'], ['voce', '-1']], [['mostra la tabella', 'tabella', 'mostra i numeri'], ['tabella', true]], [['mostra il grafico', 'grafico', 'torna al grafico'], ['tabella', false]], [['chiudi', 'mostra tutto'], ['chiudi']]]
const TEMPO = [[['avanti', 'vai avanti', 'prossimo evento', 'evento successivo', 'e poi'], ['voce', '+1']], [['indietro', 'torna indietro', 'evento precedente'], ['voce', '-1']], [['chiudi', 'mostra tutto', 'tutta la linea del tempo'], ['chiudi']]]
const CONFRONTO = [[['prima', 'mostra il prima', 'com era', 'com era prima'], ['taglio', 100]], [['dopo', 'mostra il dopo', 'com è adesso', 'com è diventato'], ['taglio', 0]], [['metà', 'metà e metà', 'confronta', 'mostra il confronto'], ['taglio', 50]]]
const IMMAGINI = [
  [['mostra tutte', 'apri tutte', 'mostra tutto', 'apri tutto'], ['tutte', true]], [['chiudi tutte', 'chiudi tutto'], ['tutte', false]],
  [['apri', 'apri questa', 'apri questo'], ['apri', null]], [['chiudi', 'chiudi questa'], ['chiudi']],
  [['prossimo punto', 'punto successivo', 'prossima nota', 'nota successiva'], ['punto', '+1']], [['punto precedente', 'nota precedente'], ['punto', '-1']],
  [['togli il punto', 'chiudi il punto', 'togli la nota', 'chiudi la nota'], ['punto', null]],
]

// Le frasi possibili adesso: quelle generali, quelle della scena e i nomi delle cose che contiene.
// scena: {tipo, nomi: {immagini: [], punti: [{titolo, dove: [immagine, punto]}], unita: [{sigla, definizione}]}}
const aVoce = t => t.replace(/ stratigrafici$/i, '') // parola che il riconoscitore non conosce
export function frasario(titoli, scena) {
  const f = new Map(), metti = (frasi, azione) => { for (const x of [frasi].flat()) { const p = pulita(x); if (p && !f.has(p)) f.set(p, azione) } }
  const nomi = scena?.nomi, pezzi = scena?.tipo === 'modello' || scena?.tipo === 'pianta'
  const q = nomi?.visore
  if (q?.tipo === 'pdf') for (let i = 1; i <= Math.max(q.pagine, 25); i++) {
    if (i <= Math.min(q.pagine, 200)) metti([`pagina ${inLettere(i)}`, `vai a pagina ${inLettere(i)}`, `vai alla pagina ${inLettere(i)}`], ['pagina', i])
    if (i <= 25) metti([`capoverso ${inLettere(i)}`, `paragrafo ${inLettere(i)}`, `vai al capoverso ${inLettere(i)}`], ['capoverso', i])
  }
  nomi?.segnalibri?.forEach(s => metti([`mostra ${s.titolo}`, `vai a ${s.titolo}`, `apri ${s.titolo}`], ['segnalibro', s.dove]))
  for (const [frasi, azione] of [...(nomi?.strati ? STRATI : []), ...(nomi?.codice ? CODICE : []), ...(nomi?.codice?.passo ? PASSI : []), ...(q ? RIQUADRO : []), ...(q?.tipo === 'video' ? FILMATO : []), ...(q?.tipo === 'pdf' ? CARTE : []), ...(nomi?.dentro ? DENTRO : []), ...(nomi?.tappe ? [...MAPPA, ...(nomi.mappa?.modello ? [[['apri il modello', 'mostra il modello', 'solo la torre', 'solo il modello'], ['modello']]] : []), ...(nomi.mappa?.libera ? [[['chiudi la mappa', 'esci dalla mappa', 'torna alla presentazione'], ['mappa', false]]] : [])] : []), ...(nomi?.tempo ? TEMPO : nomi?.confronto ? CONFRONTO : nomi?.voci ? DATI : []), ...(nomi?.filmato ? [...FILMATO, ...MEDIA.filter(([, a]) => a[0] === 'video')] : []), ...OVUNQUE, ...(pezzi ? [...(nomi?.misure?.modo ? A_PUNTI : []), ...(nomi?.misure?.attive ? MISURANDO : []), ...(nomi?.misure ? MISURE : []), ...MODELLO, ...CHIEDI, ...(nomi?.media ? MEDIA : []), ...(nomi?.entra && !nomi.dentro ? ENTRA : [])] : scena?.tipo === 'scheda' || nomi?.tappe || nomi?.voci ? [] : IMMAGINI)]) metti(frasi, azione)
  nomi?.tappe?.forEach((t, i) => metti([`mostra ${t}`, `vai a ${t}`, `torna a ${t}`, t], ['tappa', i])); nomi?.segni?.forEach((s, i) => metti([`mostra ${s.titolo}`, `vai a ${s.titolo}`], ['segno', i]))
  nomi?.voci?.forEach((x, i) => { metti([`mostra ${x.titolo}`, `indica ${x.titolo}`, `vai a ${x.titolo}`, ...(nomi.tempo ? [`evento ${inLettere(i + 1)}`] : nomi.confronto ? [x.titolo] : [`dato ${inLettere(i + 1)}`])], ['voce', i]) })
  nomi?.campi?.forEach(c => metti([c.titolo, aVoce(c.titolo)].flatMap(t => [`mostra ${t}`, `indica ${t}`, t]), ['campo', c.chiave]))
  nomi?.pagine?.forEach((t, i) => metti([t, aVoce(t)].flatMap(t => [`apri ${t}`, `scheda ${t}`]), ['linguetta', i]))
  nomi?.piani?.forEach((t, i) => metti([t, `vai al ${t}`, `sali al ${t}`, `scendi al ${t}`], ['piano', i]))
  nomi?.fasi?.forEach((t, i) => metti([`mostra ${t}`, t, `fase ${inLettere(i + 1)}`, `mostra fase ${inLettere(i + 1)}`, `mostra la fase ${inLettere(i + 1)}`], ['fase', i]))
  if (nomi?.fasi?.length) metti(['tutte le fasi', 'mostra tutte le fasi'], ['fase', null])
  titoli.forEach((t, i) => {
    const n = inLettere(i + 1)
    metti([`slide ${n}`, `scena ${n}`, `vai alla slide ${n}`, `torna alla slide ${n}`, `vai alla scena ${n}`, `torna alla scena ${n}`], ['scena', i])
    if (ORDINALI[i]) metti([`${ORDINALI[i]} slide`, `${ORDINALI[i]} scena`, `torna alla ${ORDINALI[i]} slide`], ['scena', i])
    if (t) metti([`vai a ${t}`, `torna a ${t}`], ['scena', i])
  })
  scena?.nomi?.immagini?.forEach((t, i) => { if (t) metti([`apri ${t}`, `mostra ${t}`], ['apri', i]); metti([`apri immagine ${inLettere(i + 1)}`, `immagine ${inLettere(i + 1)}`], ['apri', i]) })
  // "punto due" vale per l'immagine aperta; il titolo della nota la trova ovunque sia
  const punti = scena?.nomi?.punti ?? []
  for (let i = 0; i < Math.max(0, ...punti.map(p => p.dove[1] + 1)); i++) metti([`punto ${inLettere(i + 1)}`, `nota ${inLettere(i + 1)}`], ['punto', i])
  for (const p of punti) if (p.titolo) metti([`mostra ${p.titolo}`, `indica ${p.titolo}`], ['punto', p.dove])
  scena?.nomi?.unita?.forEach((u, i) => {
    const n = String(u.sigla).match(/\d+/)?.[0]
    if (n) metti([`unità ${n}`, `mostra unità ${n}`, `mostra livello ${n}`], ['scheda', i])
    if (u.codice) metti([`mostra ${u.sigla}`, `indica ${u.sigla}`, ...(u.voce ? [`mostra ${u.voce}`, `indica ${u.voce}`] : [])], ['scheda', i])
    if (u.definizione) metti([`mostra ${u.definizione}`, `indica ${u.definizione}`], ['scheda', i])
    else if (!n) metti([`mostra ${u.sigla}`], ['scheda', i])
  })
  return f
}

// Le frasi da mostrare a chi presenta: poche, solo quelle che valgono adesso. [[gruppo, [frasi]]]
export function suggerimenti(titoli, scena, indice = 0) {
  const n = scena?.nomi ?? {}, q = n.visore, pezzi = scena?.tipo === 'modello' || scena?.tipo === 'pianta', g = []
  if (q?.tipo === 'video') g.push(['Video aperto', ['pausa', 'riparti', 'da capo', 'ingrandisci', 'riduci', 'chiudi']])
  if (q?.tipo === 'pdf') g.push(['Documento aperto', ['leggi', 'smetti di leggere', 'prossima pagina', 'pagina uno', 'capoverso due', 'prossimo capoverso', 'tutta la pagina', 'ingrandisci', 'riduci', 'chiudi']])
  if (q?.tipo === 'foto') g.push(['Foto aperta', ['prossima foto', 'ingrandisci', 'riduci', 'chiudi']])
  if (n.codice) g.push(n.codice.passo ? ['Percorso', ['avanti', 'indietro', n.codice.mostrato ? 'nascondi il codice' : 'mostra il codice', 'fine percorso']] : ['Codice', ['segui il percorso', n.codice.mostrato ? 'nascondi il codice' : 'mostra il codice']])
  if (n.dentro) g.push(['Dentro il modello', ['avanti', 'indietro', 'a destra', 'a sinistra', 'guarda a destra', 'girati', ...(n.piani?.length > 1 ? ['sali', 'scendi', 'primo piano'] : []), 'esci']])
  if (pezzi) {
    g.push([scena.tipo === 'pianta' ? 'Pianta' : 'Modello', ['smonta', 'rimonta', ...(n.dentro ? [] : [...(n.entra ? ['entra'] : []), 'ricostruisci', 'gira', ...(q?.tipo === 'video' ? [] : ['ferma']), 'vista dall\'alto', 'vista frontale']), 'azzera']])
    if (n.strati) g.push(['Originale e ricostruzione', ['com\'è oggi', 'ricostruita', 'insieme', 'in trasparenza']])
    g.push(['Mentre indichi un pezzo', ['cos\'è questo', 'isola questo', 'togli questo', 'mostra tutto', ...(n.media ? ['mostra le foto', 'avvia il video', 'apri il documento'] : [])]])
    if (n.misure) g.push(['Misure', [...(n.misure.modo ? ['segna il punto', ...(n.misure.modo === 'traccia' ? ['chiudi l\'area'] : []), 'togli il punto'] : []), ...(n.misure.attive ? ['togli le misure'] : []), 'misura la distanza', 'traccia un\'area', 'misura questo', ...(n.misure.modo ? [] : ['misura il perimetro', 'misura l\'altezza']), 'misura il modello']])
    if (n.segnalibri?.length) g.push(['Segnalibri', n.segnalibri.slice(0, 5).map(s => `mostra ${s.titolo}`)])
    if (n.codice) g.push(['Chiama un pannello', n.unita.filter(u => u.codice?.righe && !u.ipotesi && u.livello > 1).slice(2, 40).filter((_, i) => i % 4 === 0).slice(0, 6).map(u => `mostra ${(u.voce ?? u.sigla).toLowerCase()}`)])
    if (n.fasi?.length > 1) g.push([n.codice ? 'Piani' : 'Fasi', [...n.fasi.slice(0, n.codice ? 7 : 5).map((t, i) => (n.codice ? `mostra ${t.toLowerCase()}` : `fase ${inLettere(i + 1)}`)), n.codice ? 'mostra tutto' : 'tutte le fasi']])
    const u = n.unita?.find(u => /\d/.test(u.sigla)); if (u) g.push(['Per nome', [`unità ${inLettere(+u.sigla.match(/\d+/)[0])}`, ...(u.definizione ? [`mostra ${u.definizione}`] : [])]])
  } else if (n.tappe) {
    g.push(['Mappa', ['più vicino', 'più lontano', 'cosa c\'è intorno', 'satellite', 'mostra la mappa', 'gira', 'ferma', 'vista dall\'alto', 'apri il modello', 'chiudi la mappa']])
    if (n.tappe.length) g.push(['Tappe', n.tappe.map(t => `mostra ${t}`)]); if (n.segni.length) g.push(['Qui intorno', n.segni.slice(0, 7).map(s => `mostra ${s.titolo}`)])
  } else if (n.voci) {
    const primi = n.voci.slice(0, 5).map(x => `mostra ${x.titolo}`)
    if (n.tempo) g.push(['Linea del tempo', ['avanti', 'indietro', 'evento due', 'mostra tutto']], ['Eventi', primi]); else if (n.confronto) g.push(['Confronto', ['prima', 'dopo', 'metà e metà', ...primi]]); else g.push(['Grafico', [n.dati?.tabella ? 'mostra il grafico' : 'mostra la tabella', 'prossimo dato', 'mostra tutto']], ['Dati', primi])
  } else if (scena?.tipo === 'scheda') {
    g.push(['Campi', n.campi.slice(0, 7).map(c => `mostra ${aVoce(c.titolo).toLowerCase()}`)])
    if (n.pagine.length) g.push(['Linguette', n.pagine.map(t => `apri ${aVoce(t).toLowerCase()}`)])
  } else {
    if (n.filmato) g.push(['Video', ['avvia il video', 'pausa', 'riparti', 'da capo']])
    g.push(['Immagini', ['mostra tutte', 'chiudi tutte', ...(n.immagini?.filter(Boolean).slice(0, 3).map(t => `apri ${t}`) ?? []), 'ingrandisci', 'chiudi']])
    if (n.punti?.length) g.push(['Note', ['prossimo punto', 'punto uno', ...n.punti.filter(p => p.titolo).slice(0, 2).map(p => `mostra ${p.titolo}`)]])
  }
  g.push(['Chi presenta', ['mettimi in piccolo', 'nascondimi', 'figura intera']])
  if (titoli.length > 1) g.push(['Cambiare scena', [...(indice < titoli.length - 1 ? ['prossima slide'] : []), ...(indice > 0 ? ['slide precedente'] : []), `vai alla slide ${inLettere(indice ? 1 : 2)}`]])
  // si mostra solo ciò che verrebbe capito davvero
  const vere = frasario(titoli, scena), viste = new Set()
  return g.map(([t, f]) => [t, f.filter(x => vere.has(pulita(x)) && !viste.has(pulita(x)) && viste.add(pulita(x)))]).filter(x => x[1].length)
}

// Frase sentita -> {azione, frase} | {chiamato: true} (parola chiave senza comando chiaro) | null
// modo 'parola': serve "computer" davanti. modo 'diretto': la frase intera dev'essere un comando.
export function capisci(sentito, frasi, modo) {
  let t = ` ${pulita(sentito.replaceAll('[unk]', ' ·'))} `.replaceAll(` ${JARVIS} `, ` ${CHIAVE} `)
  const k = t.lastIndexOf(` ${CHIAVE} `), chiamato = k >= 0
  if (chiamato) t = t.slice(k + CHIAVE.length + 1)
  else if (modo === 'parola' || /\[unk\]/.test(sentito)) return null
  t = t.trim()
  if (!t) return chiamato ? { chiamato: true } : null
  if (frasi.has(t)) return { azione: frasi.get(t), frase: t }
  if (!chiamato) return null
  // dopo la parola chiave si perdona qualche parola persa o di troppo
  const dette = t.split(' '); let meglio = null, voto = 0.7
  for (const [f, azione] of frasi) {
    const parole = f.split(' '), comuni = parole.filter(p => dette.includes(p)).length, v = (2 * comuni) / (parole.length + dette.length)
    if (comuni > 1 && v > voto) { voto = v; meglio = { azione, frase: f } }
  }
  return meglio ?? { chiamato: true }
}
