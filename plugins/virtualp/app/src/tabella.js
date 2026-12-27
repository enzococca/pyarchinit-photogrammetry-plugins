// Tabelle incollate da Excel, Fogli o un CSV -> dati per i grafici; date scritte a mano -> anni. Senza browser: provato in test/tabella.test.js
export const MASSIMO_SERIE = 8, MASSIMO_RIGHE = 40
export const FORME = { colonne: 'Colonne', barre: 'Barre orizzontali', linee: 'Linee', numeri: 'Numeri grandi' }

function righeCsv(testo, sep) { // le virgolette proteggono separatori e a capo
  const righe = [[]]; let campo = '', dentro = false
  for (let i = 0; i < testo.length; i++) {
    const c = testo[i]
    if (dentro) { if (c !== '"') campo += c; else if (testo[i + 1] === '"') { campo += '"'; i++ } else dentro = false }
    else if (c === '"' && !campo) dentro = true
    else if (c === sep) { righe.at(-1).push(campo.trim()); campo = '' }
    else if (c === '\n') { righe.at(-1).push(campo.trim()); campo = ''; righe.push([]) }
    else campo += c
  }
  righe.at(-1).push(campo.trim()); return righe.filter(r => r.some(Boolean))
}
const nudo = t => String(t ?? '').replace(/[€$£%\s\u00a0']/g, '')
const NUMERO = /^[+-]?(\d+([.,]\d+)*|[.,]\d+)$/
// un solo modo di scrivere i decimali per tutta la tabella: "1.234,5" all'italiana, "1,234.5" all'inglese
function lettore(celle, sep) {
  const n = celle.map(nudo).filter(t => NUMERO.test(t)), migliaia = s => n.filter(t => t.includes(s)).every(t => new RegExp(`^[+-]?[1-9]\\d{0,2}(\\${s}\\d{3})+$`).test(t)), ha = s => n.some(t => t.includes(s))
  const inglese = n.some(t => /,\d+.*\./.test(t)) || (ha(',') && !ha('.') && sep === ',' ) || (ha('.') && !ha(',') && !migliaia('.'))
  return t => { const p = nudo(t); if (!NUMERO.test(p)) return null; const v = +(inglese ? p.replaceAll(',', '') : p.replaceAll('.', '').replace(',', '.')); return Number.isFinite(v) ? v : null }
}
// -> {intestazione, etichette, serie: [{nome, valori}]} oppure {errore}
export function leggiTabella(testo) {
  const t = String(testo ?? '').replace(/\r\n?/g, '\n').replace(/^\ufeff/, '').trim(); if (!t) return { errore: 'La tabella è vuota' }
  const prima = t.split('\n')[0], sep = prima.includes('\t') ? '\t' : prima.includes(';') ? ';' : prima.includes('|') ? '|' : ','
  const righe = righeCsv(t, sep), larga = Math.max(...righe.map(r => r.length)); if (larga < 2) return { errore: 'Servono almeno due colonne: i nomi e i valori' }
  const numero = lettore(righe.flatMap(r => r.slice(1)), sep), titoli = righe[0].slice(1).every(c => numero(c) === null) ? righe.shift() : null
  if (!righe.length) return { errore: 'Sotto i titoli non ci sono righe' }
  const serie = [...Array(larga - 1).keys()].map(i => ({ nome: titoli?.[i + 1] || (larga === 2 ? 'Valore' : `Serie ${i + 1}`), valori: righe.map(r => numero(r[i + 1])) })).filter(s => s.valori.some(v => v !== null))
  if (!serie.length) return { errore: 'Nella tabella non trovo numeri' }
  const nota = [serie.length > MASSIMO_SERIE && `uso le prime ${MASSIMO_SERIE} colonne di numeri su ${serie.length}`, righe.length > MASSIMO_RIGHE && `uso le prime ${MASSIMO_RIGHE} righe su ${righe.length}`].filter(Boolean).join('; ')
  return { intestazione: titoli?.[0] ?? '', etichette: righe.slice(0, MASSIMO_RIGHE).map(r => r[0] || '-'), serie: serie.slice(0, MASSIMO_SERIE).map(s => ({ ...s, valori: s.valori.slice(0, MASSIMO_RIGHE) })), ...(nota && { nota }) }
}
export const scrivi = (n, unita = '') => (n === null || n === undefined ? 'nessun dato' : `${n.toLocaleString('it-IT', { maximumFractionDigits: Math.abs(n) < 10 ? 2 : 1, useGrouping: 'always' })}${unita ? (unita === '%' ? '%' : ` ${unita}`) : ''}`)
// tacche rotonde che comprendono lo zero (le linee possono farne a meno)
export function tacche(min, max, quante = 5, zero = true) {
  if (zero) { min = Math.min(0, min); max = Math.max(0, max) } if (min === max) max = min + 1
  const grezzo = (max - min) / quante, dieci = 10 ** Math.floor(Math.log10(grezzo)), passo = [1, 2, 2.5, 5, 10].map(k => k * dieci).find(p => p >= grezzo - 1e-12)
  const da = Math.floor(min / passo + 1e-9), a = Math.ceil(max / passo - 1e-9); return [...Array(a - da + 1).keys()].map(i => +((da + i) * passo).toPrecision(12))
}

// "2200 a.C.", "III millennio a.C.", "79", "15/06/2018", "giugno 2018", "XV secolo" -> anno, o null
const ROMANI = { i: 1, v: 5, x: 10, l: 50, c: 100, d: 500, m: 1000 }
const romano = t => [...t].reduce((s, c, i, a) => s + (ROMANI[c] < (ROMANI[a[i + 1]] ?? 0) ? -ROMANI[c] : ROMANI[c]), 0)
export function anno(testo) {
  const t = String(testo ?? '').toLowerCase().trim(), avanti = /\ba\.? ?c\b|\bb\.? ?c/.test(t)
  const era = t.match(/\b([ivxlcdm]+|\d{1,2})[°º]? ?(sec|mill)/); if (era) { const n = /\d/.test(era[1]) ? +era[1] : romano(era[1]), l = era[2] === 'sec' ? 100 : 1000; return avanti ? -(n - 0.5) * l : (n - 0.5) * l }
  const g = t.match(/\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b/); if (g) return +g[3] + (Math.min(12, +g[2]) - 1) / 12 + Math.min(31, +g[1]) / 372
  const iso = t.match(/\b(\d{4})-(\d{2})(?:-(\d{2}))?\b/); if (iso && +iso[2] <= 12) return +iso[1] + (+iso[2] - 1) / 12 + (+(iso[3] ?? 0)) / 372
  const mese = ['gen', 'feb', 'mar', 'apr', 'mag', 'giu', 'lug', 'ago', 'set', 'ott', 'nov', 'dic'].findIndex(m => new RegExp(`\\b${m}[a-z]*\\b`).test(t)), n = t.match(/\d+(?!.*\d{3})/g)
  const a = (t.match(/\d{3,}/) ?? n ?? [])[0]; if (a === undefined) return null
  return avanti ? -a : +a + (mese > 0 ? mese / 12 : 0)
}
// posizioni da 0 a 1: regolari, oppure in proporzione agli anni se si leggono tutti
export function posizioni(eventi, proporzione) {
  const n = eventi.length, regolari = eventi.map((_, i) => (n < 2 ? 0.5 : i / (n - 1))); if (!proporzione || n < 2) return regolari
  const a = eventi.map(e => anno(e.data)); if (a.some(x => x === null)) return regolari
  const min = Math.min(...a), max = Math.max(...a); return max > min ? a.map(x => (x - min) / (max - min)) : regolari
}
