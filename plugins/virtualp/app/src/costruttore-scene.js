// I pannelli del costruttore per grafici, linee del tempo, confronti, video e scelta dei pezzi. q: gli attrezzi di costruttore.js
import { crea } from './archivio.js'
import { immagine } from './importa.js'
import { unitaDellaScena } from './modello-dati.js'
import { pezziDi, raddrizza } from './modello-importa.js'
import { anno, FORME, leggiTabella } from './tabella.js'

const aperti = new WeakSet() // le voci aperte restano aperte quando il pannello si ridisegna
export const voce = (o, titolo, ...dentro) => crea('details', { open: aperti.has(o), ontoggle: e => { if (e.target.open) aperti.add(o); else aperti.delete(o) } }, crea('summary', { textContent: titolo }), ...dentro)
export const apri = o => aperti.add(o)
export const spunta = (testo, spiega, vero, fn) => crea('label', { className: 'voce' }, crea('input', { type: 'checkbox', checked: vero, onchange: e => fn(e.target.checked) }), crea('span', {}, crea('b', { textContent: testo }), spiega && crea('small', { textContent: spiega })))
export const bottone = (testo, onclick, altro = {}) => crea('button', { textContent: testo, onclick, ...altro })
// una foto da mettere, cambiare o togliere in un campo di o
export const foto = (q, o, chiave = 'file', dopo) => crea('div', { className: 'una-foto' }, o[chiave] && crea('img', { src: /^https:/.test(o[chiave]) ? o[chiave] : q.url(o[chiave]), alt: '' }), crea('div', { className: 'riga' },
  bottone(o[chiave] ? 'Cambia la foto' : 'Metti la foto', async () => { const [f] = await q.scegliFile({ accept: 'image/*' }); if (f) await q.occupato(async dillo => { dillo('Copio l\'immagine…'); const m = await immagine(q.id, f); o[chiave] = m.file; dopo?.(m); q.rifai() }) }), o[chiave] && bottone('Togli', () => { delete o[chiave]; q.rifai() })))
const LATI = [['sinistra', 'Sinistra'], ['destra', 'Destra'], ['centro', 'Grande']]

export function pannelloGrafico(q, s) {
  const esito = crea('p', { role: 'status' }), dillo = () => { const t = leggiTabella(s.tabella); esito.classList.toggle('male', !!t.errore); esito.textContent = t.errore ? `${t.errore}.` : `${t.etichette.length} righe, ${t.serie.length === 1 ? 'una serie' : `${t.serie.length} serie`}${t.nota ? `: ${t.nota}` : ''}.${s.forma === 'colonne' && t.etichette.some(e => e.length > 14) ? ' I nomi sono lunghi: si leggono meglio con le barre orizzontali.' : ''}` }; dillo()
  const forma = crea('select', { onchange: () => { s.forma = forma.value; q.rifai() } }, ...Object.entries(FORME).map(([k, t]) => crea('option', { value: k, textContent: t }))); forma.value = s.forma
  const tabella = q.campo('Tabella: incollala da Excel, o scrivila', s, 'tabella', { lungo: true, segnaposto: 'Periodo;US\nBronzo;12\nFerro;20', dopo: dillo, allaFine: q.disegna }), area = tabella.querySelector('textarea'); area.rows = 9; area.classList.add('tabella-scritta'); area.spellcheck = false
  return [tabella, esito, bottone('Apri un CSV', async () => { const [f] = await q.scegliFile({ accept: '.csv,.tsv,.txt,text/csv' }); if (f) { s.tabella = await f.text(); q.rifai() } }), crea('p', { textContent: 'Prima colonna i nomi, poi una colonna di numeri per ogni serie. Un file Excel: seleziona le celle, copia e incolla qui.' }),
    crea('label', { className: 'tendina' }, 'Forma', forma), q.campo('Unità di misura', s, 'unita', { segnaposto: 'Es. %, m², reperti', allaFine: q.disegna }), q.campo('Fonte dei numeri', s, 'fonte', { segnaposto: 'Si legge sotto il grafico', allaFine: q.disegna }), crea('label', {}, 'Dove sta il grafico'), q.posti(s, LATI)]
}

export function pannelloTempo(q, s) {
  const sposta = (n, a) => { s.eventi.splice(a, 0, ...s.eventi.splice(n, 1)); q.rifai() }, date = s.eventi.map(e => anno(e.data)), illeggibili = s.proporzione && s.eventi.filter((_, i) => date[i] === null)
  return [...s.eventi.map((e, n) => voce(e, [e.data, e.titolo || 'Evento senza titolo'].filter(Boolean).join(' · '), q.campo('Data', e, 'data', { segnaposto: 'Es. 2200 a.C., XV secolo, 15/06/2018', allaFine: q.tutto }), q.campo('Titolo', e, 'titolo', { allaFine: q.tutto }), q.campo('Testo', e, 'testo', { lungo: true, allaFine: q.disegna }), foto(q, e),
    crea('div', { className: 'riga' }, bottone('Su', () => sposta(n, n - 1), { disabled: !n }), bottone('Giù', () => sposta(n, n + 1), { disabled: n === s.eventi.length - 1 }), bottone('Elimina', () => { s.eventi.splice(n, 1); q.rifai() })))),
    bottone('Aggiungi un evento', () => { const e = { data: '', titolo: '', testo: '' }; s.eventi.push(e); apri(e); q.rifai() }),
    s.eventi.length > 1 && bottone('Metti in ordine di data', () => { const v = s.eventi.map((e, i) => [e, date[i]]); s.eventi = v.sort((a, b) => (a[1] ?? Infinity) - (b[1] ?? Infinity) || 0).map(x => x[0]); q.rifai() }),
    spunta('Distanze in proporzione agli anni', 'Altrimenti gli eventi stanno a distanza regolare', !!s.proporzione, v => { if (v) s.proporzione = true; else delete s.proporzione; q.rifai() }), illeggibili?.length > 0 && crea('p', { className: 'male', textContent: `Non capisco la data di "${illeggibili[0].titolo || illeggibili[0].data || 'un evento'}": finché manca, le distanze restano regolari.` }),
    crea('label', {}, 'Dove sta la scheda dell\'evento'), q.posti(s, [['sinistra', 'Sinistra'], ['centro', 'Centro'], ['destra', 'Destra']])].filter(Boolean)
}

export function pannelloConfronto(q, s) {
  const parte = (chiave, nome) => [crea('h2', { textContent: nome }), foto(q, s[chiave] ??= {}, 'file', m => { s[chiave].titolo ||= nome }), q.campo('Etichetta', s[chiave], 'titolo', { segnaposto: nome, allaFine: q.disegna }), q.campo('Testo per Jarvis', s[chiave], 'testo', { segnaposto: 'Che cosa si vede' })]
  return [...parte('prima', 'Prima'), crea('hr'), ...parte('dopo', 'Dopo'), bottone('Scambia le due immagini', () => { [s.prima, s.dopo] = [s.dopo, s.prima]; q.rifai() }), crea('p', { textContent: 'Funziona se le due immagini hanno la stessa inquadratura.' }), crea('label', {}, 'Dove sta il confronto'), q.posti(s, LATI)]
}

export const pannelloVideo = (q, s) => [spunta('Parte da solo', 'Quando arrivi alla scena', !!s.subito, v => { if (v) s.subito = true; else delete s.subito; q.rifai() }), spunta('Ricomincia da capo', '', !!s.ripeti, v => { if (v) s.ripeti = true; else delete s.ripeti; q.rifai() }), spunta('Senza audio', '', !!s.muto, v => { if (v) s.muto = true; else delete s.muto; q.rifai() })]

// quali pezzi del modello mostrare in questa scena
export function sceltaPezzi(q, s) {
  const dove = crea('div', { className: 'pezzi' }); let tempo
  Promise.all([pezziDi(q.id, s.progetto).catch(() => null), fetch(q.url(`${s.progetto}/em.json`)).then(r => (r.ok ? r.json() : null)).catch(() => null)]).then(([tutti, em]) => {
    if (!tutti?.length || tutti.length < 2) { if (s.unico && tutti?.length) dove.append(gira()); return }
    const unita = unitaDellaScena(em, { parti: tutti, schede: Object.assign({}, ...q.scene().filter(x => x.progetto === s.progetto).map(x => x.schede), s.schede) }).unita, scelti = new Set(s.parti ?? tutti), conta = crea('p', { role: 'status' }), lista = crea('div', { className: 'elenco-pezzi' }), cerca = crea('input', { placeholder: 'Cerca un pezzo', oninput: () => { const t = cerca.value.toLowerCase(); righe.forEach(([, r, testo]) => { r.hidden = !testo.includes(t) }) } })
    const dillo = () => { conta.textContent = `${scelti.size} su ${tutti.length} in questa scena.` }
    const salva = subito => { if (!scelti.size) { conta.textContent = 'Scegli almeno un pezzo.'; return } s.parti = tutti.filter(n => scelti.has(n)); dillo(); q.cambiato(); clearTimeout(tempo); tempo = setTimeout(q.disegna, subito ? 0 : 900) }
    const righe = unita.map(u => { const c = crea('input', { type: 'checkbox', checked: scelti.has(u.nome), onchange: () => { if (c.checked) scelti.add(u.nome); else scelti.delete(u.nome); salva() } }), testo = [u.sigla, u.definizione].filter(Boolean).join(', '); return [u, crea('label', { className: 'voce' }, c, crea('span', { textContent: testo })), testo.toLowerCase(), c] })
    const solo = (nomi, piu) => { if (!piu) scelti.clear(); nomi.forEach(n => scelti.add(n)); righe.forEach(([u, , , c]) => { c.checked = scelti.has(u.nome) }); salva(true) }
    const gruppi = k => { const m = new Map(); for (const u of unita) { const g = k(u); if (g) m.set(g, [...(m.get(g) ?? []), u.nome]) } return m.size > 1 ? [...m] : [] }
    lista.append(...righe.map(r => r[1])); dillo()
    dove.append(crea('details', { open: aperti.has(s), ontoggle: e => { if (e.target.open) aperti.add(s); else aperti.delete(s) } }, crea('summary', { textContent: `Pezzi da mostrare (${scelti.size} su ${tutti.length})` }), conta,
      crea('div', { className: 'riga' }, bottone('Tutti', () => solo(tutti)), ...gruppi(u => u.tipo).map(([t, n]) => bottone(`Solo ${t} (${n.length})`, () => solo(n))), ...gruppi(u => u.fase?.nome).slice(0, 12).map(([t, n]) => bottone(`${t} (${n.length})`, () => solo(n))), bottone('Nessuno', () => { scelti.clear(); righe.forEach(r => { r[3].checked = false }); conta.textContent = 'Scegli almeno un pezzo.' })), cerca, lista),
    crea('p', { textContent: 'Per mostrare lo stesso modello in due modi, duplica la scena e scegli altri pezzi.' }), ...(s.unico ? [gira()] : []))
  })
  const gira = () => bottone('Raddrizza il modello (un quarto di giro)', () => q.occupato(async dillo => { const tutti = await pezziDi(q.id, s.progetto); s.progetto = await raddrizza(q.id, s.progetto, tutti, dillo); q.rifai() }))
  return dove
}
