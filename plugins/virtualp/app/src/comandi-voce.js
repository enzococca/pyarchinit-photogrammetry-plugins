// Dalle parole ai comandi. Senza browser e senza microfono: provato in test/voce.test.js
export const CHIAVE = 'computer'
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
const ENTRA = [[['entra', 'entra dentro', 'entra nel modello', 'portami dentro'], ['entra', true]]]
// dentro il modello "avanti" e "indietro" sono passi; per le slide resta "prossima slide"
const DENTRO = [
  [['esci', 'esci fuori', 'esci dal modello', 'torna fuori'], ['entra', false]],
  [['avanti', 'vai avanti', 'cammina', 'cammina avanti'], ['cammina', [0, 1]]], [['indietro', 'torna indietro', 'vai indietro'], ['cammina', [0, -1]]],
  [['a destra', 'vai a destra', 'destra'], ['cammina', [1, 0]]], [['a sinistra', 'vai a sinistra', 'sinistra'], ['cammina', [-1, 0]]],
  [['sali', 'vai su', 'piano di sopra', 'sali al piano di sopra'], ['sali', 1]], [['scendi', 'vai giù', 'piano di sotto', 'scendi al piano di sotto'], ['sali', -1]],
  [['girati', 'voltati'], ['volta', Math.PI]], [['guarda a destra', 'gira a destra'], ['volta', Math.PI / 4]], [['guarda a sinistra', 'gira a sinistra'], ['volta', -Math.PI / 4]],
]
const CHIEDI = [[['cos è questo', 'cos è questa', 'che cos è', 'che cosa è', 'cosa è questo', 'cosa è questa', 'mostra la scheda'], ['chiedi']]]
const MEDIA = [
  [['mostra le foto', 'mostra la foto', 'mostra foto', 'apri le foto', 'apri la foto', 'mostra gli allegati', 'apri gli allegati'], ['media', 0]],
  [['mostra il video', 'apri il video', 'avvia il video', 'fai partire il video'], ['video', 'avvia']], [['mostra il documento', 'apri il documento'], ['media', 'pdf']],
  [['prossima foto', 'foto successiva', 'altra foto'], ['media', '+1']], [['foto precedente'], ['media', '-1']],
  [['chiudi la foto', 'chiudi le foto', 'chiudi foto', 'chiudi il video'], ['media', null]],
]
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
const IMMAGINI = [
  [['mostra tutte', 'apri tutte', 'mostra tutto', 'apri tutto'], ['tutte', true]], [['chiudi tutte', 'chiudi tutto'], ['tutte', false]],
  [['apri', 'apri questa', 'apri questo'], ['apri', null]], [['chiudi', 'chiudi questa'], ['chiudi']],
  [['prossimo punto', 'punto successivo', 'prossima nota', 'nota successiva'], ['punto', '+1']], [['punto precedente', 'nota precedente'], ['punto', '-1']],
  [['togli il punto', 'chiudi il punto', 'togli la nota', 'chiudi la nota'], ['punto', null]],
]

// Le frasi possibili adesso: quelle generali, quelle della scena e i nomi delle cose che contiene.
// scena: {tipo, nomi: {immagini: [], punti: [{titolo, dove: [immagine, punto]}], unita: [{sigla, definizione}]}}
export function frasario(titoli, scena) {
  const f = new Map(), metti = (frasi, azione) => { for (const x of [frasi].flat()) { const p = pulita(x); if (p && !f.has(p)) f.set(p, azione) } }
  const nomi = scena?.nomi, pezzi = scena?.tipo === 'modello' || scena?.tipo === 'pianta'
  const q = nomi?.visore
  if (q?.tipo === 'pdf') for (let i = 1; i <= Math.max(q.pagine, 25); i++) {
    if (i <= Math.min(q.pagine, 200)) metti([`pagina ${inLettere(i)}`, `vai a pagina ${inLettere(i)}`, `vai alla pagina ${inLettere(i)}`], ['pagina', i])
    if (i <= 25) metti([`capoverso ${inLettere(i)}`, `paragrafo ${inLettere(i)}`, `vai al capoverso ${inLettere(i)}`], ['capoverso', i])
  }
  nomi?.segnalibri?.forEach(s => metti([`mostra ${s.titolo}`, `vai a ${s.titolo}`, `apri ${s.titolo}`], ['segnalibro', s.dove]))
  for (const [frasi, azione] of [...(q ? RIQUADRO : []), ...(q?.tipo === 'video' ? FILMATO : []), ...(q?.tipo === 'pdf' ? CARTE : []), ...(nomi?.dentro ? DENTRO : []), ...OVUNQUE, ...(pezzi ? [...MODELLO, ...CHIEDI, ...(nomi?.media ? MEDIA : []), ...(nomi?.entra && !nomi.dentro ? ENTRA : [])] : IMMAGINI)]) metti(frasi, azione)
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
    if (u.definizione) metti([`mostra ${u.definizione}`, `indica ${u.definizione}`], ['scheda', i])
    else if (!n) metti([`mostra ${u.sigla}`], ['scheda', i])
  })
  return f
}

// Frase sentita -> {azione, frase} | {chiamato: true} (parola chiave senza comando chiaro) | null
// modo 'parola': serve "computer" davanti. modo 'diretto': la frase intera dev'essere un comando.
export function capisci(sentito, frasi, modo) {
  let t = ` ${pulita(sentito.replaceAll('[unk]', ' ·'))} `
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
