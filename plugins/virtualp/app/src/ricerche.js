// Jarvis cerca fuori dal progetto: web e archivi (con OpenAI, dal server del plugin), immagini libere (Wikimedia Commons), luoghi vicini (Wikipedia)
import { api, crea } from './archivio.js'
import { iniziali } from './raccolta.js'
export const cercaWeb = d => api('POST', 'jarvis/cerca', d).catch(e => ({ errore: e.message }))

const chiedi = async (host, p) => { const r = await fetch(`https://${host}/w/api.php?${new URLSearchParams({ format: 'json', formatversion: '2', origin: '*', ...p })}`, { signal: AbortSignal.timeout(12000) }); if (!r.ok) throw new Error(String(r.status)); return r.json() }
const nudo = h => new DOMParser().parseFromString(String(h ?? ''), 'text/html').body.textContent.replace(/\s+/g, ' ').trim()
export async function immagini(cosa, quante = 6) {
  let parole = cosa.trim().split(/\s+/).slice(0, 8)
  try {
    for (let giro = 0; giro < 3 && parole.length; giro++, parole = parole.slice(0, -1)) { // se è troppo preciso si allarga
      const d = await chiedi('commons.wikimedia.org', { action: 'query', generator: 'search', gsrsearch: `filetype:bitmap ${parole.join(' ')}`, gsrnamespace: '6', gsrlimit: String(quante), prop: 'imageinfo', iiprop: 'url|extmetadata', iiurlwidth: '1280' })
      const v = (d.query?.pages ?? []).sort((a, b) => a.index - b.index).filter(p => p.imageinfo?.[0]?.thumburl).map(p => { const i = p.imageinfo[0], m = i.extmetadata ?? {}; return { titolo: p.title.replace(/^File:|\.\w+$/g, '').replaceAll('_', ' '), url: i.thumburl, pagina: i.descriptionurl, autore: nudo(m.Artist?.value).slice(0, 80) || 'autore non indicato', licenza: m.LicenseShortName?.value ?? '', descrizione: nudo(m.ImageDescription?.value).slice(0, 240) } })
      if (v.length) return { cercato: parole.join(' '), immagini: v }
    }
    return { errore: `Non trovo immagini libere di "${cosa}"` }
  } catch { return { errore: 'L\'archivio delle immagini non risponde: controlla la connessione' } }
}
export async function vicini({ lat, lon }, raggio) {
  const d = await chiedi('it.wikipedia.org', { action: 'query', generator: 'geosearch', ggscoord: `${lat}|${lon}`, ggsradius: String(Math.round(Math.min(10000, Math.max(200, raggio)))), ggslimit: '14', prop: 'extracts|pageimages|coordinates|info', inprop: 'url', exintro: '1', explaintext: '1', exsentences: '3', exlimit: '14', piprop: 'thumbnail', pithumbsize: '640', pilimit: '14', colimit: '14' })
  return (d.query?.pages ?? []).filter(p => p.coordinates?.[0]).sort((a, b) => a.index - b.index).map(p => ({ titolo: p.title, testo: (p.extract ?? '').length > 420 ? p.extract.slice(0, 420).replace(/\s\S*$/, '…') : p.extract ?? '', foto: p.thumbnail?.source, pagina: p.fullurl, lat: p.coordinates[0].lat, lon: p.coordinates[0].lon }))
}

const link = (testo, url) => (/^https?:\/\//.test(url ?? '') ? crea('a', { textContent: testo, href: url, target: '_blank', rel: 'noopener noreferrer' }) : crea('span', { textContent: testo }))
const testata = (dove, titolo) => { const chiudi = crea('button', { textContent: 'Chiudi', onclick: () => { dove.hidden = true } }); chiudi.dataset.hit = 'comando'; return crea('header', {}, crea('h2', { textContent: titolo.replace(/^./, l => l.toUpperCase()) }), chiudi) }
export function mostraRisposta(dove, titolo, r) {
  dove.classList.remove('galleria'); dove.ariaLabel = 'Risultato della ricerca'
  dove.replaceChildren(testata(dove, r.titolo || titolo), r.punti.length ? crea('ul', {}, ...r.punti.map(p => crea('li', { textContent: p }))) : crea('p', { textContent: r.risposta }),
    crea('ol', { className: 'fonti' }, ...r.fonti.map(f => crea('li', {}, link(f.titolo, f.url), crea('small', { textContent: ` ${f.sito}` })))))
  dove.hidden = false; dove.scrollTop = 0
}
export function mostraImmagini(dove, titolo, lista) {
  dove.classList.add('galleria'); dove.ariaLabel = 'Immagini trovate'
  dove.replaceChildren(testata(dove, titolo), crea('div', { className: 'foto-trovate' }, ...lista.map(i => {
    const b = crea('button', { ariaLabel: `Ingrandisci: ${i.titolo}`, onclick: () => { const era = f.classList.contains('intera'); dove.querySelectorAll('.intera').forEach(x => x.classList.remove('intera')); f.classList.toggle('intera', !era); b.blur(); if (!era) f.scrollIntoView({ block: 'nearest' }) } }, crea('img', { src: i.url, alt: i.titolo, crossOrigin: 'anonymous' })); b.dataset.hit = 'comando'
    const f = crea('figure', {}, b, crea('figcaption', {}, crea('b', { textContent: i.titolo }), crea('small', {}, `${i.autore}, ${i.licenza}, `, link('Wikimedia Commons', i.pagina)))); return f
  })))
  if (lista.length === 1) dove.querySelector('figure').classList.add('intera')
  dove.hidden = false; dove.scrollTop = 0
}
// foto, persone e pubblicazioni della presentazione. apri(voce): apre il documento
export function mostraRaccolta(dove, titolo, lista, url, apri) {
  const elenco = lista.every(v => v.genere === 'persone' || v.genere === 'pubblicazioni')
  dove.classList.add('galleria'); dove.ariaLabel = titolo
  dove.replaceChildren(testata(dove, titolo), crea('div', { className: `foto-trovate${elenco ? ' elenco' : ''}` }, ...lista.map(v => {
    const pdf = /\.pdf$/i.test(v.file ?? ''), foto = pdf ? v.copertina : v.file
    const b = crea('button', { ariaLabel: `Ingrandisci: ${v.titolo}`, onclick: () => { const era = f.classList.contains('intera'); dove.querySelectorAll('.intera').forEach(x => x.classList.remove('intera')); f.classList.toggle('intera', !era); b.blur(); if (!era) dove.scrollTop = 0 } }, foto ? crea('img', { src: url(foto), alt: v.titolo }) : crea('span', { className: 'iniziali', textContent: v.genere === 'persone' ? iniziali(v.titolo) : v.anno || '…' })); b.dataset.hit = 'comando'
    const leggi = pdf && crea('button', { className: 'apri', textContent: 'Apri il documento', onclick: () => { leggi.blur(); apri(v) } }); if (leggi) leggi.dataset.hit = 'comando'
    const f = crea('figure', { className: pdf ? 'carta' : v.genere === 'persone' ? 'volto' : '' }, b, crea('figcaption', {}, crea('b', { textContent: v.titolo }), crea('small', {}, [v.testo, [v.autore, v.anno].filter(Boolean).join(', ')].filter(Boolean).join(' · '), ...(v.link ? [' ', link('Fonte', v.link)] : []))), ...(leggi ? [leggi] : [])); return f
  })))
  if (lista.length === 1) dove.querySelector('figure').classList.add('intera')
  dove.hidden = false; dove.scrollTop = 0
}

// le schede del database, chieste con interroga_scavo
const NOMI = { us: 'US', d_stratigrafica: 'Definizione', d_interpretativa: 'Interpretazione', unita_tipo: 'Tipo', periodo_iniziale: 'Periodo', fase_iniziale: 'Fase', numero_inventario: 'Inventario', tipo_reperto: 'Reperto', datazione_reperto: 'Datazione', datazione_estesa: 'Datazione', totale_frammenti: 'Frammenti', qty: 'Quantità', form: 'Forma', ware: 'Classe', fabric: 'Impasto', quante: 'Quante', id_number: 'Numero' }
const nome = c => NOMI[c] ?? c.replace(/^somma_/, 'somma ').replaceAll('_', ' ').replace(/^./, l => l.toUpperCase())
export function mostraTabella(dove, titolo, r) {
  const righe = r.righe.slice(0, 12), colonne = [...new Set(righe.flatMap(x => Object.keys(x)))].slice(0, 6), chiudi = crea('button', { textContent: 'Chiudi', onclick: () => { dove.hidden = true } }); chiudi.dataset.hit = 'comando'
  const tutte = r.gruppi ?? r.totale, cella = v => crea('td', { className: typeof v === 'number' ? 'numero' : '', textContent: v === undefined ? '' : String(v).slice(0, 90) })
  dove.replaceChildren(crea('header', {}, crea('h2', { textContent: titolo.replace(/^./, l => l.toUpperCase()) }), chiudi), righe.length ? crea('table', {}, crea('tr', {}, ...colonne.map(c => crea('th', { textContent: nome(c) }))), ...righe.map(x => crea('tr', {}, ...colonne.map(c => cella(x[c]))))) : crea('p', { textContent: 'Nessuna scheda' }), ...(tutte > righe.length ? [crea("p", { textContent: `Prime ${righe.length} di ${tutte}` })] : []))
  dove.hidden = false
}
