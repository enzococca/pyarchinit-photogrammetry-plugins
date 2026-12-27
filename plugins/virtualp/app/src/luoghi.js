// Le tappe di una discesa sulla mappa, dal generale al particolare. Senza browser: provato in test/mappa.test.js
import { api } from './archivio.js'
// "Nome | 43.46, 11.04", oppure solo le coordinate, vale senza cercare
export function coordinate(riga) {
  const m = String(riga).match(/^(?:(.*?)\s*\|\s*)?(-?\d{1,2}(?:\.\d+)?)\s*[,; ]\s*(-?\d{1,3}(?:\.\d+)?)\s*$/); if (!m || Math.abs(m[2]) > 85 || Math.abs(m[3]) > 180) return null
  return { nome: m[1]?.trim() || 'Il punto', lat: +m[2], lon: +m[3] }
}
const dentro = (a, b) => !a?.box || !b || (b.lon >= a.box[0] - 0.5 && b.lon <= a.box[2] + 0.5 && b.lat >= a.box[1] - 0.5 && b.lat <= a.box[3] + 0.5)
// fuori dalla tappa prima vale solo un luogo che si chiama proprio così ("la nostra torre" non è un nome, e finirebbe chissà dove)
const parole = t => t.toLowerCase().normalize('NFD').replace(/[^a-z0-9]+/g, ' ').trim(), stesso = (a, b) => parole(a.split(',')[0]) === parole(b ?? '')
const trova = (q, vicino) => api('GET', `luoghi?q=${encodeURIComponent(q)}${vicino ? `&vicino=${vicino.join(',')}` : ''}`)
export async function trovaTappe(nomi, cerca = trova, note = new Map()) { // note: tappe già pronte, da tenere come sono
  const tappe = [], mancanti = []
  for (const riga of nomi.map(n => String(n).trim()).filter(Boolean).slice(0, 8)) {
    if (note.has(riga)) { tappe.push(note.get(riga)); continue }
    const c = coordinate(riga); if (c) { tappe.push(c); continue }
    const prima = tappe.findLast(t => t.box), chiesto = riga.split('|')[0].trim()
    try {
      let l = await cerca(chiesto, prima?.box)
      // un nome comune può stare altrove: si riprova dicendo dentro che cosa
      if (prima && !dentro(prima, l)) { const m = await cerca(`${chiesto}, ${prima.nome}`, prima.box).catch(() => null); if (m && dentro(prima, m)) l = m; else if (!stesso(chiesto, l.nome)) throw new Error(`Non trovo "${chiesto}"`) }
      tappe.push({ ...l, nome: chiesto.split(',')[0].trim() || l.nome })
    } catch (e) { mancanti.push(chiesto); if (!/Non trovo/.test(e.message)) return { tappe, mancanti, errore: e.message } }
  }
  return { tappe, mancanti }
}
// quanto da vicino e con quale inclinazione si guarda una tappa
export const inclina = zoom => (zoom < 6 ? 0 : zoom < 9 ? 30 : zoom < 13 ? 48 : zoom < 15.5 ? 56 : 62)
export const vicinanza = t => { // solo per i punti; le aree si inquadrano intere
  if (!t.box) return 17
  const lato = Math.max((t.box[2] - t.box[0]) * Math.cos((t.lat * Math.PI) / 180), t.box[3] - t.box[1]) * 111320; return lato < 400 ? 17.2 : null
}
