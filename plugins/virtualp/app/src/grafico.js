// Il disegno dei grafici, in SVG: 1000 x 600 punti, si adatta alla cornice. Colori verificati per chi distingue male i colori, sui fondi scuri dei quattro stili.
import { scrivi, tacche } from './tabella.js'
export const COLORI = ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263'] // in quest'ordine, mai a ripetizione
const L = 1000, A = 600, NS = 'http://www.w3.org/2000/svg'
const s = (tag, attr = {}, testo) => { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attr)) e.setAttribute(k, v); if (testo !== undefined) e.textContent = testo; return e }
const largo = (t, corpo) => String(t).length * corpo * 0.54
// una scritta su una o due righe, accorciata solo se proprio non entra
function righe(t, spazio, corpo) {
  if (largo(t, corpo) <= spazio) return [t]
  const max = Math.max(3, Math.floor(spazio / (corpo * 0.54))), taglia = x => (x.length > max ? `${x.slice(0, max - 1)}…` : x), parole = t.split(' '); let prima = ''
  while (parole.length && `${prima} ${parole[0]}`.trim().length <= max) prima = `${prima} ${parole.shift()}`.trim()
  return prima && parole.length ? [prima, taglia(parole.join(' '))] : [taglia(t)]
}
// barra con la punta arrotondata e la base dritta sullo zero
function barra(x, y, w, h, verso) {
  const r = Math.min(5, w / 2, h); if (verso === 'su') return `M${x} ${y + h}V${y + r}Q${x} ${y} ${x + r} ${y}H${x + w - r}Q${x + w} ${y} ${x + w} ${y + r}V${y + h}Z`
  if (verso === 'giu') return `M${x} ${y}V${y + h - r}Q${x} ${y + h} ${x + r} ${y + h}H${x + w - r}Q${x + w} ${y + h} ${x + w} ${y + h - r}V${y}Z`
  const q = Math.min(5, h / 2, w); return verso === 'destra' ? `M${x} ${y}H${x + w - q}Q${x + w} ${y} ${x + w} ${y + q}V${y + h - q}Q${x + w} ${y + h} ${x + w - q} ${y + h}H${x}Z` : `M${x + w} ${y}H${x + q}Q${x} ${y} ${x} ${y + q}V${y + h - q}Q${x} ${y + h} ${x + q} ${y + h}H${x + w}Z`
}
// -> {svg, fasce}: una fascia per riga della tabella, più grande del segno, da indicare. fascia.centro in frazioni della cornice
export function disegna(tab, { forma = 'colonne', unita = '' } = {}) {
  const svg = s('svg', { viewBox: `0 0 ${L} ${A}`, class: 'grafico', 'aria-hidden': 'true' }), n = tab.etichette.length, k = tab.serie.length, tutti = tab.serie.flatMap(x => x.valori).filter(v => v !== null), min = Math.min(...tutti), max = Math.max(...tutti), fasce = []
  const gruppi = tab.etichette.map((_, i) => { const g = s('g', { class: 'gruppo', 'data-i': i }); return g }), fascia = (i, x, y, w, h, centro) => { const e = s('rect', { x, y, width: w, height: h, fill: 'transparent', class: 'fascia' }); e.dataset.hit = 'dato'; e.dataset.i = i; fasce.push({ el: e, centro }) }
  const tutte = k === 1 && n <= 12 // ogni valore è già scritto: l'asse non serve
  if (forma === 'barre') {
    const alta = (A - (tutte ? 10 : 50)) / n, corpo = Math.min(24, Math.max(11, alta * 0.62)), sx = Math.min(340, Math.max(...tab.etichette.map(t => largo(t, corpo))) + 22), dx = L - (tutte ? Math.max(...tab.serie[0].valori.map(v => largo(scrivi(v, unita), corpo))) + 24 : 30)
    const t = tacche(min, max), a = t[0], b = t.at(-1), X = v => sx + ((v - a) / (b - a)) * (dx - sx), spessa = Math.min(32, (alta * 0.72) / k - 2)
    if (!tutte) for (const v of t) svg.append(s('line', { x1: X(v), x2: X(v), y1: 0, y2: A - 44, class: 'griglia' }), s('text', { x: X(v), y: A - 12, class: 'asse', 'text-anchor': 'middle', 'font-size': 20 }, scrivi(v, t.at(-1) === v ? unita : '')))
    tab.etichette.forEach((nome, i) => {
      const y0 = i * alta + (alta - k * (spessa + 2)) / 2; svg.append(s('text', { x: sx - 14, y: (i + 0.5) * alta + corpo * 0.36, class: 'nome', 'text-anchor': 'end', 'font-size': corpo }, largo(nome, corpo) > sx - 14 ? `${nome.slice(0, Math.floor((sx - 14) / (corpo * 0.54)) - 1)}…` : nome))
      tab.serie.forEach((x, j) => { const v = x.valori[i]; if (v === null) return; const w = Math.abs(X(v) - X(0)); gruppi[i].append(s('path', { d: barra(Math.min(X(v), X(0)), y0 + j * (spessa + 2), Math.max(w, 1), spessa, v < 0 ? 'sinistra' : 'destra'), fill: COLORI[j], class: v < 0 ? 'cresce-sx' : 'cresce-dx' })); if (tutte) gruppi[i].append(s('text', { x: (v < 0 ? X(0) : X(v)) + 12, y: (i + 0.5) * alta + corpo * 0.36, class: 'valore', 'font-size': corpo }, scrivi(v, unita))) })
      fascia(i, 0, i * alta, L, alta, [Math.max(0.45, X(Math.max(0, ...tab.serie.map(x => x.valori[i] ?? 0))) / L), ((i + 0.5) * alta) / A])
    })
    svg.append(...gruppi, s('line', { x1: X(0), x2: X(0), y1: 0, y2: n * alta, class: 'base' }))
  } else {
    const linee = forma === 'linee', t = tacche(min, max, 5, !linee || min < max * 0.5), a = t[0], b = t.at(-1), senza = tutte && !linee, corpoAsse = 20, sx = senza ? 12 : Math.max(...t.map(v => largo(scrivi(v), corpoAsse))) + 22
    const fine = linee ? tab.serie.map(x => { const i = x.valori.findLastIndex(v => v !== null); return { i, v: x.valori[i] } }) : [], dx = L - (linee ? Math.max(...fine.map(f => largo(scrivi(f.v, unita), 22))) + 26 : 12), passo = (dx - sx) / n, corpo = Math.min(22, Math.max(15, passo / 5))
    const ogni = linee ? Math.max(1, Math.ceil(Math.max(...tab.etichette.map(e => largo(e, corpo) + 14)) / passo)) : 1, sopra = 38, sotto = A - 66, Y = v => sotto - ((v - a) / (b - a)) * (sotto - sopra), C = i => sx + passo * (i + 0.5)
    if (!senza) for (const v of t) svg.append(s('line', { x1: sx, x2: dx, y1: Y(v), y2: Y(v), class: 'griglia' }), s('text', { x: sx - 12, y: Y(v) + 7, class: 'asse', 'text-anchor': 'end', 'font-size': corpoAsse }, scrivi(v)))
    if (!senza && unita) svg.append(s('text', { x: 4, y: 16, class: 'asse', 'font-size': corpoAsse }, unita))
    tab.etichette.forEach((nome, i) => { if (i % ogni) return; righe(nome, linee ? 1e4 : passo - 6, corpo).forEach((r, j) => svg.append(s('text', { x: C(i), y: sotto + 28 + j * corpo * 1.1, class: 'nome', 'text-anchor': 'middle', 'font-size': corpo }, r))) })
    if (linee) {
      tab.serie.forEach((x, j) => { let d = '', su = false; x.valori.forEach((v, i) => { if (v === null) { su = false; return } d += `${su ? 'L' : 'M'}${C(i)} ${Y(v)}`; su = true }); svg.append(s('path', { d, stroke: COLORI[j], fill: 'none', 'stroke-width': 3.5, 'stroke-linejoin': 'round', 'stroke-linecap': 'round', pathLength: 1, class: 'linea' })) })
      const messe = []; fine.forEach((f, j) => { const y = Y(f.v); svg.append(s('circle', { cx: C(f.i), cy: y, r: 7, fill: COLORI[j], class: 'capo' })); if (messe.every(m => Math.abs(m - y) > 26)) { messe.push(y); svg.append(s('text', { x: C(f.i) + 16, y: y + 8, class: 'valore', 'font-size': 22 }, scrivi(f.v, unita))) } })
    }
    const spessa = Math.min(32 + (k === 1 && n < 7 ? 14 : 0), (passo * 0.74) / k - 2)
    tab.etichette.forEach((_, i) => {
      tab.serie.forEach((x, j) => { const v = x.valori[i]; if (v === null) return
        if (linee) return gruppi[i].append(s('circle', { cx: C(i), cy: Y(v), r: 7, fill: COLORI[j], class: 'nodo' }))
        const h = Math.max(1, Math.abs(Y(v) - Y(0))), x0 = C(i) - (k * (spessa + 2)) / 2 + j * (spessa + 2) + 1; gruppi[i].append(s('path', { d: barra(x0, Math.min(Y(v), Y(0)), spessa, h, v < 0 ? 'giu' : 'su'), fill: COLORI[j], class: v < 0 ? 'cresce-giu' : 'cresce-su' }))
        if (senza) { const c = Math.min(24, (passo - 4) / (scrivi(v, unita).length * 0.54)); gruppi[i].append(s('text', { x: C(i), y: v < 0 ? Y(v) + 26 : Y(v) - 10, class: 'valore', 'text-anchor': 'middle', 'font-size': c }, scrivi(v, unita))) } })
      if (linee) gruppi[i].prepend(s('line', { x1: C(i), x2: C(i), y1: sopra, y2: sotto, class: 'mirino' }))
      fascia(i, sx + i * passo, 0, passo, A, [C(i) / L, Y(Math.max(...tab.serie.map(x => x.valori[i] ?? a))) / A])
    })
    svg.append(...gruppi, s('line', { x1: sx, x2: dx, y1: Y(Math.max(a, Math.min(b, 0))), y2: Y(Math.max(a, Math.min(b, 0))), class: 'base' }))
  }
  svg.append(...fasce.map(f => f.el)); return { svg, fasce, gruppi }
}
