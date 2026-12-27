// Dall'ortofoto ai quattro angoli in latitudine e longitudine. I calcoli non usano il browser: provati in test/ortofoto.test.js
const UTM = (zona, sud, datum) => `+proj=utm +zone=${zona}${sud ? ' +south' : ''} ${datum} +units=m +no_defs`
const W = '+datum=WGS84', E = '+ellps=GRS80 +towgs84=0,0,0,0,0,0,0', ED = '+ellps=intl +towgs84=-87,-98,-121,0,0,0,0'
const ROMA = lon => `+proj=tmerc +lat_0=0 +lon_0=${lon} +k=0.9996 +x_0=${lon === 9 ? 1500000 : 2520000} +y_0=0 +ellps=intl +towgs84=-104.1,-49.1,-9.9,0.971,-2.917,0.714,-11.68 +units=m +no_defs`
// i sistemi che si incontrano davvero: UTM WGS84 nel mondo, ETRS89 ed ED50 in Europa, RDN2008 e Gauss-Boaga in Italia
export function sistema(epsg) {
  const n = +epsg
  if (n === 4326 || n === 4258 || n === 6706) return '+proj=longlat +datum=WGS84 +no_defs'
  if (n === 3857 || n === 900913) return '+proj=merc +a=6378137 +b=6378137 +lat_ts=0 +lon_0=0 +x_0=0 +y_0=0 +k=1 +units=m +nadgrids=@null +no_defs'
  if (n > 32600 && n <= 32660) return UTM(n - 32600, false, W); if (n > 32700 && n <= 32760) return UTM(n - 32700, true, W)
  if (n >= 25828 && n <= 25838) return UTM(n - 25800, false, E); if (n >= 23028 && n <= 23038) return UTM(n - 23000, false, ED)
  if (n >= 7791 && n <= 7793) return UTM(n - 7759, false, E); if (n >= 6707 && n <= 6709) return UTM(n - 6675, false, E)
  if (n === 3003) return ROMA(9); if (n === 3004) return ROMA(15)
  return null
}
// world file: sei numeri, il centro del primo pixel
export function daWorldFile(testo) { const n = testo.trim().split(/\s+/).map(t => +t.replace(',', '.')); if (n.length < 6 || n.slice(0, 6).some(x => !Number.isFinite(x))) throw new Error('Il file con la posizione non si legge: servono sei numeri.'); const [a, d, b, e, c, f] = n; return [a, b, c - a / 2 - b / 2, d, e, f - d / 2 - e / 2] }
// trasformazione [a, b, c, d, e, f]: x = a·colonna + b·riga + c, y = d·colonna + e·riga + f. inGradi(x, y) -> [lon, lat]
export function angoli(t, larga, alta, inGradi) {
  const a = [[0, 0], [larga, 0], [larga, alta], [0, alta]].map(([i, j]) => inGradi(t[0] * i + t[1] * j + t[2], t[3] * i + t[4] * j + t[5]).map(v => +v.toFixed(8)))
  if (a.some(([lon, lat]) => !(Math.abs(lon) <= 180) || !(Math.abs(lat) <= 85))) throw new Error('La posizione dell\'ortofoto non torna: controlla il sistema di coordinate.')
  return a
}
// senza coordinate: centro, larghezza in metri, rotazione in gradi (oraria)
export function angoliAMano({ lat, lon, larga, gira = 0 }, proporzione) {
  const w = larga / 2, h = larga / proporzione / 2, r = (gira * Math.PI) / 180, m = 111320
  return [[-w, h], [w, h], [w, -h], [-w, -h]].map(([x, y]) => { const e = x * Math.cos(r) + y * Math.sin(r), n = -x * Math.sin(r) + y * Math.cos(r); return [+(lon + e / (m * Math.cos((lat * Math.PI) / 180))).toFixed(8), +(lat + n / m).toFixed(8)] })
}
export const centro = a => ({ lon: a.reduce((s, p) => s + p[0], 0) / 4, lat: a.reduce((s, p) => s + p[1], 0) / 4 })

const inBlob = tela => new Promise((ok, no) => tela.toBlob(b => (b ? ok(b) : no(new Error('Ortofoto non leggibile'))), 'image/webp', 0.88))
export const SENZA_SISTEMA = 'senza-sistema'
// files: un GeoTIFF, oppure un'immagine con il suo world file. epsg: solo se il file non lo dice. -> {blob, angoli?, proporzione, nome}
export async function leggiOrtofoto(files, epsg, massimo = 3000) {
  const proj4 = (await import('proj4')).default, foto = files.find(f => /\.(tiff?|png|jpe?g|webp)$/i.test(f.name)), mondo = files.find(f => /\.(tfw|jgw|pgw|wld|tifw|jpgw|pngw)$/i.test(f.name)); if (!foto) throw new Error('Scegli un GeoTIFF, oppure un\'immagine con il suo file .jgw, .pgw o .tfw.')
  const nome = foto.name.replace(/\.[^.]+$/, ''), manca = () => Object.assign(new Error('Il file non dice in quale sistema di coordinate è: scrivi il codice EPSG, per esempio 32632.'), { tipo: SENZA_SISTEMA })
  const inGradi = codice => { const s = sistema(codice); if (!s) throw Object.assign(new Error(`Non conosco il sistema di coordinate EPSG ${codice}. Riesporta l'ortofoto in WGS84 (EPSG 4326) o in UTM WGS84.`), { tipo: SENZA_SISTEMA }); const p = proj4(s, '+proj=longlat +datum=WGS84 +no_defs'); return (x, y) => p.forward([x, y]) }
  const tela = document.createElement('canvas'); let t = mondo && daWorldFile(await mondo.text()), larga, alta
  if (/\.tiff?$/i.test(foto.name)) {
    const { fromBlob } = await import('geotiff'), tif = await fromBlob(foto), intera = await tif.getImage(); larga = intera.getWidth(); alta = intera.getHeight()
    const dir = intera.fileDirectory, chiavi = intera.getGeoKeys?.() ?? {}, codice = chiavi.ProjectedCSTypeGeoKey ?? chiavi.GeographicTypeGeoKey; if (codice && codice !== 32767) epsg = codice
    if (!t) { const m = await dir.loadValue?.('ModelTransformation').catch(() => null); if (m) t = [m[0], m[1], m[3], m[4], m[5], m[7]]; else try { const [x, y] = intera.getOrigin(), [rx, ry] = intera.getResolution(); t = [rx, 0, x, 0, ry, y] } catch { t = null } }
    // si legge la copia ridotta più adatta: un'ortofoto può pesare gigabyte
    let img = intera; for (let i = 1; i < await tif.getImageCount(); i++) { const p = await tif.getImage(i); if (p.getWidth() < img.getWidth() && Math.max(p.getWidth(), p.getHeight()) >= Math.min(massimo, Math.max(larga, alta)) * 0.7 && Math.abs(p.getWidth() / p.getHeight() / (larga / alta) - 1) < 0.02 && p.getSamplesPerPixel() === intera.getSamplesPerPixel()) img = p }
    const k = Math.min(1, massimo / Math.max(img.getWidth(), img.getHeight())), w = Math.round(img.getWidth() * k), h = Math.round(img.getHeight() * k), n = img.getSamplesPerPixel()
    const bande = await img.readRasters({ width: w, height: h, resampleMethod: 'bilinear' }), vuoto = intera.getGDALNoData?.(), alfa = n === 4 || n === 2 ? bande[n - 1] : null, colori = n >= 3 ? [0, 1, 2] : [0, 0, 0]
    let min = 0, max = 255
    if (!(bande[0] instanceof Uint8Array || bande[0] instanceof Uint8ClampedArray)) { min = Infinity; max = -Infinity; for (const c of new Set(colori)) for (const v of bande[c]) if (v !== vuoto && Number.isFinite(v)) { if (v < min) min = v; if (v > max) max = v } if (!(max > min)) max = min + 1 }
    tela.width = w; tela.height = h; const x = tela.getContext('2d'), px = x.createImageData(w, h)
    for (let i = 0; i < w * h; i++) { let nulla = vuoto !== null && vuoto !== undefined; for (let c = 0; c < 3; c++) { const v = bande[colori[c]][i]; if (v !== vuoto) nulla = false; px.data[i * 4 + c] = ((v - min) / (max - min)) * 255 } px.data[i * 4 + 3] = nulla ? 0 : alfa ? (alfa[i] ? 255 : 0) : 255 }
    x.putImageData(px, 0, 0)
  } else {
    const b = await createImageBitmap(foto).catch(() => { throw new Error('Questa immagine non si legge.') }); larga = b.width; alta = b.height
    const k = Math.min(1, massimo / Math.max(larga, alta)); tela.width = Math.round(larga * k); tela.height = Math.round(alta * k); tela.getContext('2d').drawImage(b, 0, 0, tela.width, tela.height)
  }
  let quattro = null; if (t) { if (!epsg) throw manca(); quattro = angoli(t, larga, alta, inGradi(epsg)) }
  const blob = await inBlob(tela); tela.width = 0; return { blob, angoli: quattro, proporzione: larga / alta, nome }
}
