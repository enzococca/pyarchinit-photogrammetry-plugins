// File scelti dalla persona -> file della presentazione
import { api } from './archivio.js'

const pulito = nome => nome.normalize('NFC').replace(/\.[^.]+$/, '').replace(/[^\p{L}\p{N} _-]+/gu, '-').trim().slice(0, 60) || 'immagine'
const unico = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 6)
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

const carica = (id, percorso, corpo) => api('PUT', `presentazioni/${id}/${percorso.split('/').map(encodeURIComponent).join('/')}`, corpo instanceof Blob ? corpo : new Blob([corpo]))

// PowerPoint o PDF: ogni pagina diventa una slide. avanza(testo) racconta a che punto siamo.
export async function slide(id, file, avanza) {
  const nome = file.name.toLowerCase()
  if (!/\.(pptx?|odp|pdf)$/.test(nome)) throw new Error('Scegli un file PowerPoint (.pptx) o PDF.')
  avanza(nome.endsWith('.pdf') ? 'Apro il PDF…' : 'Converto le slide con LibreOffice…')
  const dati = nome.endsWith('.pdf') ? await file.arrayBuffer() : await api('POST', 'pdf', file)
  const pdfjs = await import('pdfjs-dist')
  pdfjs.GlobalWorkerOptions.workerSrc = (await import('pdfjs-dist/build/pdf.worker.min.mjs?url')).default
  const compito = pdfjs.getDocument({ data: dati }), pdf = await compito.promise.catch(() => { throw new Error('Questo PDF non si apre: forse è protetto o rovinato.') })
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
  return { progetto, parti: nomi, titolo: cartella.replace(/[-_]+/g, ' '), conSchede: !!em }
}
