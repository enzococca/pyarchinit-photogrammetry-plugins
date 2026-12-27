// La raccolta: foto, reperti, piante, persone e pubblicazioni della presentazione, da far vedere a richiesta in qualunque momento.
// deck.raccolta: [{genere, titolo, testo, anno, autore, file, copertina, link, parole}]. Senza browser: provato in test/raccolta.test.js
import { BOZZE } from './bozze.js'
import { pulita } from './comandi-voce.js'

export const GENERI = { foto: 'Foto dello scavo', reperti: 'Reperti', piante: 'Piante e rilievi', persone: 'Persone', pubblicazioni: 'Pubblicazioni e relazioni' }
// i nomi cambiano con l'ambito della presentazione, le chiavi no
export const generi = ambito => ({ ...GENERI, ...BOZZE[ambito]?.generi })
const VUOTE = new Set('il lo la i gli le l un uno una di del della dei delle dello degli a al alla ai alle da dal dalla in nel nella nei con su sul sulla per tra fra e o che chi foto fotografia fotografie immagine immagini mostra mostrami vedere vedi fammi reperto reperti pianta piante persona persone pubblicazione pubblicazioni scavo'.split(' '))
const radice = p => (p.length > 4 && !/\d/.test(p) ? p.replace(/[aeiou]+$/, '') : p)
const parole = t => pulita(String(t ?? '')).normalize('NFD').replace(/[\u0300-\u036f]/g, '').split(' ').filter(p => p && !VUOTE.has(p)).map(radice)
const PDF = /\.pdf$/i

// niente parole: tutto il genere. Con le parole restano solo le voci che ne hanno di più
export function trovaVoci(lista, { genere, cosa } = {}, quante = 12, ambito) {
  const nomi = generi(ambito)
  const del = (lista ?? []).filter(v => !Object.hasOwn(GENERI, genere) || v.genere === genere), chieste = [...new Set(parole(cosa))]
  if (!chieste.length) return { voci: del.slice(0, quante), tutte: del.length }
  const voti = del.map(v => { const t = new Set(parole(v.titolo)), r = new Set(parole([v.testo, v.anno, v.autore, v.parole, nomi[v.genere]].join(' '))); return { v, n: chieste.filter(p => t.has(p) || r.has(p)).length, forza: chieste.filter(p => t.has(p)).length } })
  const max = Math.max(0, ...voti.map(x => x.n)); if (!max) return { voci: [], tutte: 0 }
  const buone = voti.filter(x => x.n === max).sort((a, b) => b.forza - a.forza).map(x => x.v); return { voci: buone.slice(0, quante), tutte: buone.length }
}
export const datiVoce = v => ({ titolo: v.titolo, testo: v.testo || undefined, anno: v.anno || undefined, autore: v.autore || undefined, ...(PDF.test(v.file ?? '') && { documento: 'si può aprire' }), ...(v.genere === 'persone' && !v.file && { foto: 'non c\'è nella raccolta' }) })
// come una scena in più, per le ricerche nel progetto
export function comeScena(lista, ambito) { return lista?.length ? { titolo: 'Raccolta', tipo: 'raccolta', note: '', voci: lista.map(v => ({ titolo: v.titolo, dati: { nella_raccolta: generi(ambito)[v.genere], ...datiVoce(v) } })) } : null }
export function indice(lista, ambito) { return Object.entries(generi(ambito)).map(([k, nome]) => { const v = (lista ?? []).filter(x => x.genere === k); return v.length ? `${nome} (genere "${k}", ${v.length}): ${v.map(x => x.titolo).join('; ')}` : '' }).filter(Boolean).join('\n') }
export const iniziali = nome => String(nome).replace(/^(dott|dr|prof|h\.?e)\S*\s+/i, '').split(/\s+/).filter(Boolean).map(p => p[0]).filter((_, i, a) => i === 0 || i === a.length - 1).join('').toUpperCase()
