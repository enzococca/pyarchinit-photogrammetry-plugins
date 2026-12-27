// Gli occhi di Jarvis: la schermata com'è adesso, in immagine e in testo. Mai la webcam, né la figura di chi presenta dentro il modello.
const MASSIMO = 180000 // il canale non porta messaggi più grandi
const VISIBILI = ['#titolo', '#fasi:not([hidden])', '#schermate', '#scheda.aperta', '#media.aperto', '#documento.aperto', '#misure', '#ricerca:not([hidden])', '.segno-mappa']

export function jpeg(sorgente, w, h, lati = [1280, 1024, 768, 512]) {
  const c = document.createElement('canvas'), x = c.getContext('2d')
  for (const lato of lati) {
    const k = Math.min(1, lato / Math.max(w, h)); c.width = Math.max(1, Math.round(w * k)); c.height = Math.max(1, Math.round(h * k))
    x.fillStyle = '#fff'; x.fillRect(0, 0, c.width, c.height); x.drawImage(sorgente, 0, 0, c.width, c.height)
    const d = c.toDataURL('image/jpeg', 0.78); if (d.length < MASSIMO) return d
  }
  return null
}
const misura = e => [e.naturalWidth || e.videoWidth || e.width, e.naturalHeight || e.videoHeight || e.height]
const nelVivo = e => { const r = e.getBoundingClientRect(); return r.width > 40 && r.height > 40 && r.right > 0 && r.bottom > 0 && r.left < innerWidth && r.top < innerHeight && !e.closest('.chiusa') && getComputedStyle(e).visibility !== 'hidden' ? r : null }

// pannelli e scritte: sfondo dei riquadri, poi ogni parola al suo posto
function disegnaTesti(g) {
  for (const e of document.querySelectorAll('.catena.aperta, .tabella, .lavagna, .carta-grafico, .carta-tempo:not([hidden]), .evento :is(b, span), #ricerca:not([hidden]), #misure div:not([hidden]), #scheda.aperta, #media.aperto, #media.aperto pre, #documento.aperto')) { const r = e.getBoundingClientRect(); g.fillStyle = '#0b1c26'; g.fillRect(r.left, r.top, r.width, r.height) }
  for (const s of VISIBILI) for (const radice of document.querySelectorAll(s)) {
    const giro = document.createTreeWalker(radice, NodeFilter.SHOW_TEXT), zona = document.createRange()
    for (let n = giro.nextNode(); n; n = giro.nextNode()) {
      const e = n.parentElement, stile = getComputedStyle(e); if (!n.data.trim() || stile.visibility === 'hidden' || +stile.opacity < 0.1) continue
      g.font = `${stile.fontWeight} ${stile.fontSize} ${stile.fontFamily}`; g.fillStyle = stile.color; g.textBaseline = 'middle'
      for (const p of n.data.matchAll(/\S+/g)) { zona.setStart(n, p.index); zona.setEnd(n, p.index + p[0].length); const r = zona.getBoundingClientRect(); if (r.width) g.fillText(p[0], r.left, r.top + r.height / 2) }
    }
  }
}

export async function schermata(scena, visore = scena?.visore) {
  const figure = [...document.querySelectorAll('#schermate :is(img, video), #scheda.aperta img, #ricerca:not([hidden]) img, #media.aperto :is(img, video, canvas), #documento.aperto :is(img, video, canvas)')].map(e => ({ e, r: nelVivo(e) })).filter(f => f.r && misura(f.e)[0])
  await Promise.all(figure.map(f => f.e.decode?.().catch(() => {})))
  const tela = document.createElement('canvas'), k = Math.min(1, 1600 / innerWidth), g = tela.getContext('2d')
  tela.width = Math.round(innerWidth * k); tela.height = Math.round(innerHeight * k); g.scale(k, k)
  g.fillStyle = getComputedStyle(document.body).backgroundColor.replace(/^rgba\(0, 0, 0, 0\)$/, '#0b1418'); g.fillRect(0, 0, innerWidth, innerHeight)
  scena?.fotografa?.(c => g.drawImage(c, 0, 0, innerWidth, innerHeight))
  for (const p of document.querySelectorAll('#misure path')) if (p.style.display !== 'none') { const s = getComputedStyle(p), via = new Path2D(p.getAttribute('d')); g.lineWidth = 2.5; if (s.fill !== 'none') { g.globalAlpha = +s.fillOpacity; g.fillStyle = s.fill; g.fill(via); g.globalAlpha = 1 } if (s.stroke !== 'none') { g.strokeStyle = s.stroke; g.stroke(via) } }
  disegnaTesti(g)
  for (const svg of document.querySelectorAll('#schermate svg.grafico')) { // le forme del grafico; le scritte ci sono già
    const r = svg.getBoundingClientRect(); if (!r.width) continue; const c = svg.cloneNode(true); c.querySelectorAll('text, .fascia, .mirino, .nodo').forEach(e => e.remove()); c.setAttribute('width', r.width); c.setAttribute('height', r.height); c.setAttribute('xmlns', 'http://www.w3.org/2000/svg'); c.querySelectorAll('.griglia, .base').forEach(e => e.setAttribute('stroke', '#5c7078'))
    const i = new Image(); i.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(new XMLSerializer().serializeToString(c))}`; try { await i.decode(); g.drawImage(i, r.left, r.top, r.width, r.height) } catch {}
  }
  for (const e of document.querySelectorAll('#schermate .evento > i')) { const r = e.getBoundingClientRect(); g.fillStyle = '#f0b35e'; g.beginPath(); g.arc(r.left + r.width / 2, r.top + r.height / 2, r.width / 2, 0, 7); g.fill() }
  for (const { e, r } of figure) {
    const taglio = e.classList.contains('sopra') ? parseFloat(getComputedStyle(e).getPropertyValue('--taglio')) / 100 : 1, [w, h] = misura(e), k = Math.max(r.width / w, r.height / h), copre = getComputedStyle(e).objectFit === 'cover'
    g.save(); g.beginPath(); g.rect(r.left, r.top, r.width * taglio, r.height); g.clip(); copre ? g.drawImage(e, r.left + (r.width - w * k) / 2, r.top + (r.height - h * k) / 2, w * k, h * k) : g.drawImage(e, r.left, r.top, r.width, r.height); g.restore()
  }
  g.lineWidth = 4; g.strokeStyle = '#ff7a00' // ciò che è scelto o indicato, come lo vede il pubblico
  for (const e of document.querySelectorAll('#schermate :is(.scelto:not(g), .detta, .indicata:not(.fascia)), :is(#media, #documento).aperto .scelto')) { const r = e.getBoundingClientRect(); if (r.width) g.strokeRect(r.left, r.top, r.width, r.height) }
  const immagini = [jpeg(tela, tela.width, tela.height)]
  // la figura più grande anche da sola, così le scritte piccole si leggono
  const prima = figure.sort((a, b) => b.r.width * b.r.height - a.r.width * a.r.height)[0]
  if (prima) immagini.push(jpeg(prima.e, ...misura(prima.e), [1600, 1280, 1024, 768]))
  const testo = VISIBILI.flatMap(s => [...document.querySelectorAll(s)]).map(e => e.innerText?.trim()).filter(Boolean).join('\n\n'), pagina = visore?.doc
  return { testo: testo.slice(0, 5000), documento: pagina?.voci?.length ? { pagina: pagina.n, di: pagina.pagine, scelto: pagina.scelto, capoversi: pagina.voci.map(v => v.testo.slice(0, 600)).slice(0, 25) } : undefined, immagini: immagini.filter(Boolean) }
}
