// File scelti dalla persona -> file della presentazione
import { api } from './archivio.js'
import { abbina, leggiPiante } from './pianta.js'
import { PDF, VIDEO } from './media.js'
import { RISORSE_PDF, pdfjs as caricaPdf } from './documento.js'

const pulito = nome => nome.normalize('NFC').replace(/\.[^.]+$/, '').replace(/[^\p{L}\p{N} _-]+/gu, '-').trim().slice(0, 60) || 'immagine'
export const unico = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 6)
const inBlob = (tela, tipo, q) => new Promise((ok, no) => tela.toBlob(b => (b ? ok(b) : no(new Error('Immagine non leggibile'))), tipo, q))

export async function immagine(id, file) {
  const est = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp', 'image/gif': 'gif' }[file.type]
  const bmp = await createImageBitmap(file).catch(() => { throw new Error(`"${file.name}" non è un'immagine leggibile. Usa PNG, JPG, WebP o GIF.`) })
  let corpo = file, e = est
  if (!est || (est !== 'gif' && Math.max(bmp.width, bmp.height) > 2600)) { // le foto enormi rallentano la presentazione
    const k = Math.min(1, 2400 / Math.max(bmp.width, bmp.height)), tela = Object.assign(document.createElement('canvas'), { width: bmp.width * k, height: bmp.height * k })
    tela.getContext('2d').drawImage(bmp, 0, 0, tela.width, tela.height)
    corpo = await inBlob(tela, 'image/webp', 0.9); e = corpo.type === 'image/webp' ? 'webp' : 'png'
  }
  const percorso = `immagini/${pulito(file.name || 'incollata')}-${unico()}.${e}`
  await carica(id, percorso, corpo)
  return { file: percorso, titolo: file.name && file.name !== 'image.png' ? pulito(file.name).replace(/[-_]+/g, ' ') : '', proporzione: bmp.width / bmp.height }
}

export const carica = (id, percorso, corpo) => api('PUT', `presentazioni/${id}/${percorso.split('/').map(encodeURIComponent).join('/')}`, corpo instanceof Blob ? corpo : new Blob([corpo]))

export async function filmato(id, f) {
  if (!VIDEO.test(f.name)) throw new Error('Questo formato video non si vede nel browser: esportalo in MP4 (H.264).')
  const file = `immagini/${pulito(f.name)}-${unico()}.${f.name.split('.').pop().toLowerCase()}`; await carica(id, file, f); return { file, titolo: pulito(f.name).replace(/[-_]+/g, ' ') }
}

// la prima pagina di un PDF come copertina. sorgente: File o indirizzo
export async function copertina(id, sorgente) {
  const pdfjs = await caricaPdf(), compito = pdfjs.getDocument({ ...(typeof sorgente === 'string' ? { url: sorgente } : { data: await sorgente.arrayBuffer() }), ...RISORSE_PDF })
  try {
    const pagina = await (await compito.promise).getPage(1), v = pagina.getViewport({ scale: 1 }), vista = pagina.getViewport({ scale: 700 / Math.max(v.width, v.height) }), tela = Object.assign(document.createElement('canvas'), { width: Math.round(vista.width), height: Math.round(vista.height) })
    await pagina.render({ canvas: tela, viewport: vista }).promise; const b = await inBlob(tela, 'image/webp', 0.86), file = `immagini/copertina-${unico()}.${b.type === 'image/webp' ? 'webp' : 'png'}`; await carica(id, file, b); return file
  } finally { compito.destroy() }
}

// PowerPoint o PDF: ogni pagina diventa una slide. avanza(testo) racconta a che punto siamo.
export async function slide(id, file, avanza) {
  const nome = file.name.toLowerCase()
  if (!/\.(pptx?|odp|pdf)$/.test(nome)) throw new Error('Scegli un file PowerPoint (.pptx) o PDF.')
  avanza(nome.endsWith('.pdf') ? 'Apro il PDF…' : 'Converto le slide con LibreOffice…')
  const dati = nome.endsWith('.pdf') ? await file.arrayBuffer() : await api('POST', 'pdf', file)
  const pdfjs = await caricaPdf()
  const compito = pdfjs.getDocument({ data: dati, ...RISORSE_PDF }), pdf = await compito.promise.catch(() => { throw new Error('Questo PDF non si apre: forse è protetto o rovinato.') })
  const scene = [], serie = unico()
  try {
    for (let n = 1; n <= pdf.numPages; n++) {
      avanza(`Importo la slide ${n} di ${pdf.numPages}…`)
      const pagina = await pdf.getPage(n), v1 = pagina.getViewport({ scale: 1 }), vista = pagina.getViewport({ scale: 1920 / Math.max(v1.width, v1.height) })
      const tela = Object.assign(document.createElement('canvas'), { width: Math.round(vista.width), height: Math.round(vista.height) })
      await pagina.render({ canvas: tela, viewport: vista }).promise
      const percorso = `immagini/slide-${serie}-${String(n).padStart(3, '0')}.webp`
      const blob = await inBlob(tela, 'image/webp', 0.92), vero = blob.type === 'image/webp' ? percorso : percorso.replace('.webp', '.png')
      await carica(id, vero, blob)
      scene.push({ tipo: 'slide', titolo: titolo(await pagina.getTextContent()) || `Slide ${n}`, file: vero, posto: 'destra', punti: [] })
      tela.width = 0; pagina.cleanup()
    }
  } finally { compito.destroy() }
  return scene
}

function titolo({ items }) { // la riga scritta più in grande
  const scritte = items.filter(i => i.str?.trim()), max = Math.max(0, ...scritte.map(i => i.height))
  return scritte.filter(i => i.height > max * 0.95).map(i => i.str.trim()).join(' ').replace(/\s+/g, ' ').slice(0, 80)
}

// Cartella di pyarchinit-photogrammetry (em.json + EM/proxies/*.glb) o una cartella qualsiasi di .glb
export async function modello(id, files, avanza) {
  const voci = [...files].map(f => ({ f, p: f.webkitRelativePath || f.name })).filter(v => !v.p.split('/').some(s => s.startsWith('.')))
  let glb = voci.filter(v => /(^|\/)proxies\/[^/]+\.glb$/i.test(v.p))
  if (!glb.length) glb = voci.filter(v => /\.glb$/i.test(v.p))
  if (!glb.length) throw new Error('In questa cartella non ci sono file .glb. Serve una parte per file, come le esporta blender-em in EM/proxies.')
  const nomi = glb.map(v => v.f.name.replace(/\.glb$/i, ''))
  if (new Set(nomi).size < nomi.length) throw new Error('Ci sono file .glb con lo stesso nome in cartelle diverse. Scegli direttamente la cartella delle parti.')
  const em = voci.filter(v => /em\.json$/i.test(v.p) && !/recon\.em\.json$/i.test(v.p)).sort((a, b) => a.p.split('/').length - b.p.split('/').length)[0]
  const cartella = voci[0].p.includes('/') ? voci[0].p.split('/')[0] : 'modello', progetto = `modelli/${pulito(cartella)}-${unico()}`
  if (em) await carica(id, `${progetto}/em.json`, em.f)
  for (const [i, v] of glb.entries()) { avanza(`Copio la parte ${i + 1} di ${glb.length}…`); await carica(id, `${progetto}/EM/proxies/${nomi[i]}.glb`, v.f) }
  const foto = voci.filter(v => v.f.type.startsWith('image/') && !/textures?\//i.test(v.p) || VIDEO.test(v.f.name) || PDF.test(v.f.name)).map(v => v.f)
  return { progetto, parti: nomi, titolo: cartella.replace(/[-_]+/g, ' '), conSchede: !!em, foto }
}

// Piante per fase: uno o più GeoJSON con i poligoni delle US, oppure un'immagine per ogni fase
export async function piante(id, files, avanza) {
  const vettori = files.filter(f => /\.(geo)?json$/i.test(f.name)), foto = files.filter(f => f.type.startsWith('image/'))
  if (!vettori.length && !foto.length) throw new Error('Scegli dei file GeoJSON (da QGIS: Esporta, Salva elementi come, GeoJSON) o un\'immagine per ogni fase.')
  if (vettori.length && foto.length) throw new Error('Scegli solo GeoJSON o solo immagini: insieme non si sovrappongono.')
  let dati
  if (vettori.length) {
    avanza('Leggo i poligoni…')
    dati = leggiPiante(await Promise.all(vettori.map(async f => ({ nome: pulito(f.name).replace(/_+/g, ' '), dati: await f.text().then(JSON.parse).catch(() => null) }))))
  } else {
    dati = { unita: [], fasi: [] }
    for (const [i, f] of foto.sort((a, b) => a.name.localeCompare(b.name, 'it', { numeric: true })).entries()) {
      avanza(`Copio la pianta ${i + 1} di ${foto.length}…`)
      const m = await immagine(id, f), fase = `fase-${i + 1}`
      dati.fasi.push({ id: fase, nome: m.titolo || `Fase ${i + 1}`, colore: '#d9a35f' }); dati.unita.push({ nome: fase, sigla: m.titolo || `Fase ${i + 1}`, tipo: '', definizione: '', descrizione: '', fase, rapporti: [], immagine: m.file })
    }
  }
  const progetto = `modelli/pianta-${unico()}`
  await carica(id, `${progetto}/pianta.json`, new Blob([JSON.stringify(dati)]))
  return { progetto, titolo: 'Pianta per fasi', unita: dati.unita.length, fasi: dati.fasi.length }
}

// Foto e video da allegare. unita: per riconoscere da soli a chi appartengono; a: l'unità già scelta. -> {media: {nome: [...]}, senza: [nomi dei file]}
export async function allegati(id, files, unita, a, avanza) {
  const media = {}, senza = [], buoni = files.filter(f => f.type.startsWith('image/') || VIDEO.test(f.name) || PDF.test(f.name))
  const altri = files.filter(f => f.type.startsWith('video/') && !VIDEO.test(f.name)); if (altri.length && !buoni.length) throw new Error('Questo formato video non si vede nel browser: esportalo in MP4 (H.264).')
  for (const [i, f] of buoni.entries()) {
    const chi = a ?? abbina(f.webkitRelativePath || f.name, unita); if (!chi) { senza.push(f.name); continue }
    avanza(`Copio l'allegato ${i + 1} di ${buoni.length}…`)
    let m
    if (VIDEO.test(f.name) || PDF.test(f.name)) { const est = f.name.split('.').pop().toLowerCase(), file = `immagini/${pulito(f.name)}-${unico()}.${est}`; await carica(id, file, f); m = { file, titolo: pulito(f.name).replace(/[-_]+/g, ' ') } }
    else { const q = await immagine(id, f); m = { file: q.file, titolo: q.titolo } }
    ;(media[chi] ??= []).push(m)
  }
  return { media, senza }
}
