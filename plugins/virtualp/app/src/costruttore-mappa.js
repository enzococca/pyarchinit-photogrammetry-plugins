// Nel costruttore, tutto ciò che sta su una mappa: inquadratura delle tappe, luoghi vicini, ortofoto
import { crea } from './archivio.js'
import { apri, bottone, foto, spunta, voce } from './costruttore-scene.js'
import { carica, immagine, unico } from './importa.js'
import { angoliAMano, centro, leggiOrtofoto, SENZA_SISTEMA } from './ortofoto.js'
import { vicini } from './ricerche.js'

const KM = 111.32
const ampiezza = t => (t.box ? Math.round((t.box[3] - t.box[1]) * KM * 10) / 10 : '')
// la riga che si legge nel riquadro dei luoghi: serve anche a riconoscere le tappe rimaste uguali
export const rigaTappa = t => (t.per_esteso ? t.nome : `${t.nome} | ${t.lat}, ${t.lon}`)
export const elencoTappe = (q, s) => crea('div', { className: 'tappe' }, ...s.tappe.map(t => voce(t, t.nome, crea('small', { textContent: t.per_esteso ?? `${t.lat}, ${t.lon}` }),
  !t.confine && crea('label', {}, 'Quanto territorio si vede (chilometri)', crea('input', { type: 'number', min: 0.1, max: 2000, step: 'any', value: ampiezza(t), placeholder: 'Da vicino', onchange: e => { const km = +e.target.value; if (km > 0) { const d = km / 2 / KM, l = d / Math.cos((t.lat * Math.PI) / 180); t.box = [t.lon - l, t.lat - d, t.lon + l, t.lat + d] } else delete t.box; q.rifai() } })),
  s.luoghi?.length > 0 && spunta('Mostra i luoghi vicini', 'Compaiono da soli quando arrivi qui', !!t.intorno, v => { if (v) t.intorno = true; else delete t.intorno; q.rifai() }))))

// serve una tappa abbastanza larga da vederli: se non c'è, si mette prima dell'ultima
function mostrali(s) {
  if (s.tappe.some(t => t.intorno)) return
  const larghi = s.luoghi, qui = s.tappe.at(-1), vede = t => t.box && !t.confine && larghi.some(l => l.lon > t.box[0] && l.lon < t.box[2] && l.lat > t.box[1] && l.lat < t.box[3]), pronta = s.tappe.findLast(vede); if (pronta) { pronta.intorno = true; return }
  const lon = [...larghi, ...(qui ? [qui] : [])].map(l => l.lon), lat = [...larghi, ...(qui ? [qui] : [])].map(l => l.lat), m = Math.max(0.01, (Math.max(...lat) - Math.min(...lat)) * 0.25, (Math.max(...lon) - Math.min(...lon)) * 0.25), box = [Math.min(...lon) - m, Math.min(...lat) - m, Math.max(...lon) + m, Math.max(...lat) + m]
  s.tappe.splice(Math.max(0, s.tappe.length - 1), 0, { nome: 'I dintorni', lat: +((box[1] + box[3]) / 2).toFixed(6), lon: +((box[0] + box[2]) / 2).toFixed(6), box, intorno: true })
}
export function luoghiVicini(q, s) {
  const luoghi = s.luoghi ?? [], qui = s.tappe.at(-1), metti = (...nuovi) => { s.luoghi = [...luoghi, ...nuovi]; mostrali(s); q.rifai() }
  const nuovo = q.cercaLuoghi('', ([l]) => { if (!l) return; const n = { titolo: l.nome, testo: '', lat: l.lat, lon: l.lon }; apri(n); metti(n) }, 1)
  const doppi = luoghi.filter(l => luoghi.some(x => x !== l && Math.hypot(x.lat - l.lat, x.lon - l.lon) < 0.0002)).map(l => l.titolo || 'Senza nome')
  return crea('fieldset', { className: 'luoghi' }, crea('legend', { textContent: `Luoghi vicini${luoghi.length ? ` (${luoghi.length})` : ''}` }), crea('p', { textContent: 'Segnaposti con testo e foto. Si aprono indicandoli, o chiedendo "cosa c\'è intorno?".' }), doppi.length > 0 && crea('p', { className: 'male', textContent: `Stessa posizione per ${doppi.join(', ')}: si accavallano. Correggi "Dove si trova".` }),
    ...luoghi.map(l => { const dove = q.cercaLuoghi(`${l.titolo || 'Luogo'} | ${l.lat}, ${l.lon}`, ([p]) => { if (p) { l.lat = p.lat; l.lon = p.lon; q.rifai() } }, 1)
      return voce(l, l.titolo || 'Senza nome', q.campo('Nome', l, 'titolo', { allaFine: q.tutto }), q.campo('Testo', l, 'testo', { lungo: true, allaFine: q.disegna }), foto(q, l, 'foto'), q.campo('Fonte', l, 'fonte', { segnaposto: 'Autore della foto o del testo', allaFine: q.disegna }), crea('label', {}, 'Dove si trova', ...dove),
        spunta('Compare solo da vicino', 'Per non accavallarlo agli altri', !!l.da, v => { if (v) l.da = 14; else delete l.da; q.rifai() }), bottone('Togli questo luogo', () => { luoghi.splice(luoghi.indexOf(l), 1); if (!luoghi.length) { delete s.luoghi; s.tappe.forEach(t => delete t.intorno) } q.rifai() })) }),
    crea('label', {}, 'Aggiungi un luogo', ...nuovo),
    qui && bottone('Proponi i luoghi da Wikipedia', () => q.occupato(async dillo => {
      dillo('Cerco i luoghi vicini…'); const trovati = (await vicini(qui, 10000).catch(() => { throw new Error('Wikipedia non risponde: controlla la connessione.') })).filter(v => !luoghi.some(l => l.titolo === v.titolo)).slice(0, 8); if (!trovati.length) throw new Error(`Wikipedia non descrive altri luoghi entro dieci chilometri da ${qui.nome}.`)
      const nuovi = []; for (const v of trovati) { let f; if (v.foto) { dillo(`Copio la foto di ${v.titolo}…`); f = await fetch(v.foto).then(r => (r.ok ? r.blob() : null)).then(b => b && immagine(q.id, new File([b], `${v.titolo}.jpg`, { type: b.type }))).catch(() => null) } nuovi.push({ titolo: v.titolo, testo: v.testo, lat: v.lat, lon: v.lon, ...(f && { foto: f.file }), fonte: `Da Wikipedia, CC BY-SA: ${v.pagina}` }) }
      metti(...nuovi)
    })))
}

let sospesa = null // un'ortofoto che aspetta il codice del suo sistema di coordinate
export function ortofoto(q, s) {
  const foto = s.ortofoto ?? [], qui = s.tappe.at(-1)
  const aggiungi = (files, epsg) => q.occupato(async dillo => {
    dillo('Leggo l\'ortofoto…'); let o
    try { o = await leggiOrtofoto(files, epsg) } catch (e) { sospesa = e.tipo === SENZA_SISTEMA ? { s, files, perche: e.message } : null; q.tutto(); throw e }
    sospesa = null; const mano = !o.angoli && { lat: qui?.lat ?? 42, lon: qui?.lon ?? 12.5, larga: 200, gira: 0, proporzione: o.proporzione }, file = `immagini/orto-${unico()}.webp`; dillo('Copio l\'ortofoto…'); await carica(q.id, file, o.blob)
    const n = { file, nome: o.nome, angoli: o.angoli ?? angoliAMano(mano, o.proporzione), ...(mano && { mano }) }; if (mano) apri(n); s.ortofoto = [...foto, n]
    // la mappa deve arrivare fin lì: se non c'è una tappa vicina se ne aggiunge una
    const c = centro(n.angoli); if (!mano && !s.tappe.some(t => Math.hypot(t.lat - c.lat, t.lon - c.lon) < 0.02)) s.tappe.push({ nome: 'Ortofoto', lat: +c.lat.toFixed(6), lon: +c.lon.toFixed(6) }); q.rifai()
    if (mano) setTimeout(() => q.avviso('L\'immagine non ha una posizione: sistemala tu con centro, larghezza e rotazione.'), 50)
  })
  const numero = (o, nome, chiave, altro) => crea('label', {}, nome, crea('input', { type: 'number', step: 'any', value: o.mano[chiave], ...altro, onchange: e => { const v = +e.target.value; if (!Number.isFinite(v) || (chiave === 'larga' && v <= 0)) return; o.mano[chiave] = v; o.angoli = angoliAMano(o.mano, o.mano.proporzione); q.rifai() } }))
  let codice
  return crea('fieldset', { className: 'ortofoto' }, crea('legend', { textContent: `Ortofoto${foto.length ? ` (${foto.length})` : ''}` }), crea('p', { textContent: 'Da drone o da satellite, stesa sulla mappa. Un GeoTIFF va a posto da solo; un\'immagine qualsiasi la sistemi tu.' }),
    ...foto.map((o, n) => voce(o, o.nome || o.file.split('/').at(-1).replace(/\.\w+$/, ''), crea('img', { className: 'orto', src: q.url(o.file), alt: '' }), q.campo('Nome', o, 'nome', { allaFine: q.tutto }),
      ...(o.mano ? [numero(o, 'Centro, latitudine', 'lat'), numero(o, 'Centro, longitudine', 'lon'), numero(o, 'Larghezza in metri', 'larga', { min: 1 }), numero(o, 'Rotazione in gradi', 'gira')] : []), bottone('Togli l\'ortofoto', () => { foto.splice(n, 1); if (!foto.length) delete s.ortofoto; q.rifai() }))),
    ...(sospesa?.s === s ? [crea('p', { className: 'male', textContent: sospesa.perche }), crea('label', {}, 'Codice EPSG', codice = crea('input', { inputMode: 'numeric', placeholder: '32632' })), bottone('Continua', () => aggiungi(sospesa.files, +codice.value.replace(/\D/g, '')))] : []),
    bottone('Aggiungi un\'ortofoto', async () => { const f = await q.scegliFile({ accept: '.tif,.tiff,.png,.jpg,.jpeg,.webp,.tfw,.jgw,.pgw,.wld', multiple: true }); if (f.length) aggiungi(f) }), crea('small', { textContent: 'Con un\'immagine normale scegli insieme anche il file .jgw o .pgw, se ce l\'hai.' }))
}
