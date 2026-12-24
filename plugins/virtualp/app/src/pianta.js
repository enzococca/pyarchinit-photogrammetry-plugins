// Piante per periodo e fase: GeoJSON (da QGIS / pyArchInit) -> unità con poligoni e fasi. Senza browser: provato in test/pianta.test.js
const COLORI = ['#d9a35f', '#cf6f4c', '#8f9b6a', '#5f9fb8', '#b07fb5', '#d3c25a', '#7f8fd0', '#c98a9b', '#6fb39a', '#b59674']
const campo = (p, ...nomi) => { for (const n of nomi) { const v = p[n]; if (v !== undefined && v !== null && String(v).trim() && !/^(null|none)$/i.test(String(v).trim())) return String(v).trim() } return '' }
const num = (a, b) => a.localeCompare(b, 'it', { numeric: true })
// "[['Copre', '12', '1', 'Sito'], ...]", come li scrive pyArchInit
export const leggiRapporti = t => [...String(t ?? '').matchAll(/\[\s*(['"])(.+?)\1\s*,\s*(['"])(.*?)\3/g)].map(m => [m[2], m[4]]).filter(r => r[1])
const DOPO = /^(copre|taglia|riempie|si appoggia)/i, PRIMA = /^(coperto|tagliato|riempito|gli si appoggia)/i

// files: [{nome, dati}]. Se un file non dice periodo e fase, vale il nome del file.
export function leggiPiante(files) {
  const unita = new Map(), fasi = new Map(); let gradi = null
  for (const { nome: file, dati } of files) {
    if (!Array.isArray(dati?.features)) throw new Error(`"${file}" non è un GeoJSON. In QGIS: tasto destro sul layer, Esporta, Salva elementi come, formato GeoJSON.`)
    for (const f of dati.features) {
      const g = f.geometry, poligoni = g?.type === 'Polygon' ? [g.coordinates] : g?.type === 'MultiPolygon' ? g.coordinates : []
      if (!poligoni.length) continue
      const p = f.properties ?? {}, us = campo(p, 'us_s', 'us', 'US', 'usm_s', 'nome', 'name', 'id') || String(f.id ?? unita.size + 1), area = campo(p, 'area_s', 'area')
      const periodo = campo(p, 'periodo_iniziale', 'periodo', 'period'), fase = campo(p, 'fase_iniziale', 'fase', 'phase')
      const id = periodo || fase ? `${periodo}|${fase}` : `file|${file}`
      if (!fasi.has(id)) fasi.set(id, { id, nome: periodo || fase ? [periodo && `Periodo ${periodo}`, fase && `fase ${fase}`].filter(Boolean).join(', ') : file, datazione: '' })
      fasi.get(id).datazione ||= campo(p, 'cron_iniziale', 'datazione_estesa')
      const nome = `${area ? `${area}.` : ''}${us}`, chiave = `${nome}|${id}`
      if (!unita.has(chiave)) {
        const tipo = campo(p, 'unita_tipo', 'unita_tipo_s') || 'US'
        unita.set(chiave, { nome, us, area, sigla: /^\d/.test(us) ? `${tipo} ${us}` : us, tipo, fase: id, definizione: campo(p, 'd_interpretativa', 'd_stratigrafica', 'definizione', 'tipo_us_s'),
          descrizione: campo(p, 'descrizione', 'interpretazione', 'description'), rapporti: leggiRapporti(p.rapporti), poligoni: [] })
      }
      const punto = c => { if (gradi === null) gradi = Math.abs(c[0]) <= 180 && Math.abs(c[1]) <= 90 && !/(3857|326\d\d|327\d\d|67\d\d|300[34])/.test(JSON.stringify(dati.crs ?? '')); return [c[0], c[1]] }
      unita.get(chiave).poligoni.push(...poligoni.map(a => a.map(r => r.map(punto))).filter(a => a[0]?.length > 3))
    }
  }
  const tutte = [...unita.values()].filter(u => u.poligoni.length)
  if (!tutte.length) throw new Error('Non ci sono poligoni da mostrare: servono le aree delle US, non punti o linee.')
  const nomi = new Set(); for (const u of tutte) { const b = u.nome; for (let n = 2; nomi.has(u.nome); n++) u.nome = `${b} (${n})`; nomi.add(u.nome) } // la stessa US disegnata in due fasi

  // in metri, attorno al centro
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity
  const ogni = fn => { for (const u of tutte) for (const a of u.poligoni) for (const r of a) for (const c of r) fn(c) }
  ogni(c => { x0 = Math.min(x0, c[0]); x1 = Math.max(x1, c[0]); y0 = Math.min(y0, c[1]); y1 = Math.max(y1, c[1]) })
  // coordinate piccole possono anche essere metri di un rilievo locale: gradi solo se l'area sarebbe minuscola
  const geo = gradi && x1 - x0 < 0.2 && y1 - y0 < 0.2, cx = (x0 + x1) / 2, cy = (y0 + y1) / 2, ky = geo ? 110574 : 1, kx = geo ? 111320 * Math.cos((cy * Math.PI) / 180) : 1
  ogni(c => { c[0] = +((c[0] - cx) * kx).toFixed(3); c[1] = +((c[1] - cy) * ky).toFixed(3) })
  return { unita: tutte, fasi: ordinaFasi([...fasi.values()].filter(f => tutte.some(u => u.fase === f.id)), tutte).map((f, i) => ({ ...f, colore: COLORI[i % COLORI.length] })) }
}

// Dalla più antica alla più recente. Il numero del periodo può crescere o calare nel tempo: lo dicono i rapporti stratigrafici.
function ordinaFasi(fasi, unita) {
  fasi.sort((a, b) => num(a.id, b.id))
  const posto = new Map(fasi.map((f, i) => [f.id, i])); let voti = 0
  for (const u of unita) for (const [r, altra] of u.rapporti) {
    const v = unita.find(q => q.us === altra && q.area === u.area) ?? unita.find(q => q.us === altra); if (!v) continue
    const verso = DOPO.test(r) ? 1 : PRIMA.test(r) ? -1 : 0
    voti += verso * Math.sign(posto.get(u.fase) - posto.get(v.fase))
  }
  return voti < 0 ? fasi.reverse() : fasi
}

// pianta.json -> le unità come le vuole la scena, con i testi riscritti nel costruttore
export function unitaDellaPianta(p, scena) {
  const ordine = scena.inverti ? [...p.fasi].reverse() : p.fasi, fasi = new Map(ordine.map((f, i) => [f.id, { ...f, nome: scena.nomiFasi?.[f.id] || f.nome, ordine: i }]))
  const sigla = (us, area) => (p.unita.find(q => q.us === us && q.area === area) ?? p.unita.find(q => q.us === us))?.sigla ?? us
  return p.unita.map(u => {
    const rapporti = {}; for (const [r, altra] of u.rapporti ?? []) (rapporti[r] ??= []).push(sigla(altra, u.area))
    return { ...u, id: u.nome, volume: null, ipotesi: false, rapporti, fase: fasi.get(u.fase) ?? null, ...Object.fromEntries(Object.entries(scena.schede?.[u.nome] ?? {}).filter(([, v]) => v)) }
  })
}

// Di quale unità è questo file? Lo dice il nome della cartella o del file: "USM 7/foto.jpg", "1.USM7_dettaglio.jpg", "US 12 (3).jpg".
export function abbina(percorso, unita) {
  const pezzi = percorso.split('/'), norma = t => t.toLowerCase().replace(/\.[a-z0-9]{2,4}$/, '')
  for (const pezzo of pezzi.reverse()) {
    const t = norma(pezzo)
    const esatta = unita.filter(u => t.startsWith(u.nome.toLowerCase()) && !/^[a-z0-9]/.test(t.slice(u.nome.length))).sort((a, b) => b.nome.length - a.nome.length)[0]; if (esatta) return esatta.nome
    const m = t.match(/(?:^|[^a-z])(usm|usvs|usvn|usv|usr|us)[ ._-]*(\d+)/i); if (!m) continue
    const con = unita.filter(u => (String(u.sigla).match(/\d+/)?.[0]) === String(+m[2])), stesso = con.filter(u => u.tipo.toLowerCase() === m[1])
    const s = stesso.length ? stesso : con; if (s.length === 1) return s[0].nome
  }
  return null
}
