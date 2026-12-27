// Le misure, senza browser: provato in test/misure.test.js
// I triangoli arrivano in fila, nove numeri ciascuno (x y z, y in alto), in metri.
const due = (v, n = 2) => v.toLocaleString('it-IT', { minimumFractionDigits: n, maximumFractionDigits: n })
export const metri = (v, n = 2) => (v < 0.995 ? `${due(v * 100, v < 0.1 ? 1 : 0)} cm` : `${due(v, n)} m`)
export const quadri = v => `${due(v, v < 10 ? 2 : 1)} m²`
export const cubi = v => `${due(v, v < 10 ? 2 : 1)} m³`
export const tondo = (v, n = 2) => +v.toFixed(n)

const giro = a => a.reduce((s, p, i) => { const q = a[(i + 1) % a.length]; return s + Math.hypot(q[0] - p[0], q[1] - p[1]) }, 0)
const verso = a => a.reduce((s, p, i) => { const q = a[(i + 1) % a.length]; return s + p[0] * q[1] - q[0] * p[1] }, 0) / 2

// L'impronta a terra: il pezzo visto dall'alto, anche se è fatto di molte parti o ha rientranze.
// Si disegna su una griglia fitta e se ne segue il bordo; i gradini della griglia si raddrizzano.
export function impronta(t, celle = 800) {
  let x0 = Infinity, x1 = -Infinity, z0 = Infinity, z1 = -Infinity
  for (let i = 0; i < t.length; i += 3) { x0 = Math.min(x0, t[i]); x1 = Math.max(x1, t[i]); z0 = Math.min(z0, t[i + 2]); z1 = Math.max(z1, t[i + 2]) }
  const lungo = Math.max(x1 - x0, z1 - z0); if (!(lungo > 0)) return { area: 0, conInterno: 0, perimetro: 0, contorni: [] }
  const c = lungo / celle, ox = x0 - 2 * c, oz = z0 - 2 * c, w = Math.ceil((x1 - x0) / c) + 4, h = Math.ceil((z1 - z0) / c) + 4, pieno = new Uint8Array(w * h)
  for (let i = 0; i < t.length; i += 9) {
    const ax = (t[i] - ox) / c - 0.5, az = (t[i + 2] - oz) / c - 0.5, bx = (t[i + 3] - ox) / c - 0.5, bz = (t[i + 5] - oz) / c - 0.5, cx = (t[i + 6] - ox) / c - 0.5, cz = (t[i + 8] - oz) / c - 0.5
    const det = (bx - ax) * (cz - az) - (cx - ax) * (bz - az); if (Math.abs(det) < 1e-9) continue
    for (let r = Math.max(0, Math.ceil(Math.min(az, bz, cz))), fine = Math.min(h - 1, Math.floor(Math.max(az, bz, cz))); r <= fine; r++) {
      let da = Infinity, a = -Infinity // dove la riga taglia i lati
      for (const [px, pz, qx, qz] of [[ax, az, bx, bz], [bx, bz, cx, cz], [cx, cz, ax, az]]) { if ((pz < r && qz < r) || (pz > r && qz > r)) continue; if (pz === qz) { da = Math.min(da, px, qx); a = Math.max(a, px, qx); continue } const x = px + ((r - pz) / (qz - pz)) * (qx - px); da = Math.min(da, x); a = Math.max(a, x) }
      if (a >= da) { const i0 = Math.ceil(da - 1e-6), i1 = Math.floor(a + 1e-6); if (i1 >= i0) pieno.fill(1, r * w + Math.max(0, i0), r * w + Math.min(w - 1, i1) + 1) }
    }
  }
  // i lati fra pieno e vuoto, messi in fila
  const lati = new Map(), metti = (a, b) => { const l = lati.get(a); if (l) l.push(b); else lati.set(a, [b]) }, W = w + 1
  let quante = 0
  for (let r = 1; r < h - 1; r++) for (let q = 1; q < w - 1; q++) {
    const k = r * w + q; if (!pieno[k]) continue; quante++; const v = r * W + q
    if (!pieno[k - w]) metti(v, v + 1); if (!pieno[k + 1]) metti(v + 1, v + 1 + W); if (!pieno[k + w]) metti(v + 1 + W, v + W); if (!pieno[k - 1]) metti(v + W, v)
  }
  const contorni = [], posto = v => [ox + (v % W) * c, oz + Math.floor(v / W) * c]
  for (const [inizio, l] of lati) while (l.length) {
    const giri = []; let da = inizio
    do { const a = lati.get(da).pop(), p = posto(da), q = posto(a); giri.push([(p[0] + q[0]) / 2, (p[1] + q[1]) / 2]); da = a } while (da !== inizio && lati.get(da)?.length)
    contorni.push(giri)
  }
  const area = quante * c * c, buoni = contorni.filter(a => Math.abs(verso(a)) > area * 0.004).map(a => ({ fuori: verso(a) > 0, punti: raddrizza(a, Math.max(c * 1.1, lungo * 0.004)) })).filter(a => a.punti.length > 2)
  return { area, conInterno: buoni.filter(a => a.fuori).reduce((s, a) => s + Math.abs(verso(a.punti)), 0), perimetro: buoni.filter(a => a.fuori).reduce((s, a) => s + giro(a.punti), 0), contorni: buoni }
}
// Douglas-Peucker su un anello
function raddrizza(a, tolleranza) {
  let lontano = 0, d0 = -1; a.forEach((p, i) => { const d = Math.hypot(p[0] - a[0][0], p[1] - a[0][1]); if (d > d0) { d0 = d; lontano = i } })
  // si parte da un vertice vero, non da un punto a metà di un lato
  let primo = 0; d0 = -1; a.forEach((p, i) => { const d = Math.hypot(p[0] - a[lontano][0], p[1] - a[lontano][1]); if (d > d0) { d0 = d; primo = i } })
  const b = [...a.slice(primo), ...a.slice(0, primo)], meta = (lontano - primo + a.length) % a.length, tieni = new Set([0, meta]), pila = [[0, meta], [meta, b.length]]
  while (pila.length) {
    const [i, j] = pila.pop(), p = b[i], q = b[j % b.length], dx = q[0] - p[0], dz = q[1] - p[1], l = Math.hypot(dx, dz) || 1e-12; let k = -1, m = tolleranza
    for (let n = i + 1; n < j; n++) { const d = Math.abs((b[n][0] - p[0]) * dz - (b[n][1] - p[1]) * dx) / l; if (d > m) { m = d; k = n } }
    if (k > 0) { tieni.add(k); pila.push([i, k], [k, j]) }
  }
  return [...tieni].sort((x, y) => x - y).map(i => b[i])
}
// Le piante hanno già i poligoni: il conto è esatto. poligoni: [[fuori, ...buchi]], con y verso nord
export function improntaPianta(poligoni) {
  const anelli = poligoni.flatMap(a => a.map((r, i) => ({ fuori: i === 0, punti: aperto(r).map(c => [c[0], -c[1]]) })))
  return { conInterno: anelli.filter(a => a.fuori).reduce((s, a) => s + Math.abs(verso(a.punti)), 0), area: anelli.reduce((s, a) => s + Math.abs(verso(a.punti)) * (a.fuori ? 1 : -1), 0), perimetro: anelli.filter(a => a.fuori).reduce((s, a) => s + giro(a.punti), 0), contorni: anelli }
}
const aperto = r => (r.length > 1 && r[0][0] === r.at(-1)[0] && r[0][1] === r.at(-1)[1] ? r.slice(0, -1) : r)

// Il rettangolo più stretto attorno all'impronta: larghezza e profondità vere anche se il muro è storto rispetto agli assi
export function rettangolo(contorni) {
  const p = contorni.filter(c => c.fuori).flatMap(c => c.punti).sort((a, b) => a[0] - b[0] || a[1] - b[1]); if (p.length < 3) return null
  const mezzo = l => { const g = []; for (const q of l) { while (g.length > 1 && (g.at(-1)[0] - g.at(-2)[0]) * (q[1] - g.at(-2)[1]) - (g.at(-1)[1] - g.at(-2)[1]) * (q[0] - g.at(-2)[0]) <= 0) g.pop(); g.push(q) } g.pop(); return g }
  const guscio = [...mezzo(p), ...mezzo([...p].reverse())], con = (u, v) => { const a = p.map(q => q[0] * u + q[1] * v), b = p.map(q => q[1] * u - q[0] * v); return { u, v, a0: Math.min(...minimo(a)), a1: -Math.min(...minimo(a.map(x => -x))), b0: Math.min(...minimo(b)), b1: -Math.min(...minimo(b.map(x => -x))) } }
  const quanto = r => (r.a1 - r.a0) * (r.b1 - r.b0); let meglio = con(1, 0); const dritto = quanto(meglio)
  guscio.forEach((q, i) => { const n = guscio[(i + 1) % guscio.length], l = Math.hypot(n[0] - q[0], n[1] - q[1]); if (!l) return; const r = con((n[0] - q[0]) / l, (n[1] - q[1]) / l); if (quanto(r) < quanto(meglio) && quanto(r) < dritto * 0.97) meglio = r })
  const { u, v, a0, a1, b0, b1 } = meglio, angolo = (a, b) => [a * u - b * v, a * v + b * u]
  return { lati: [a1 - a0, b1 - b0], angoli: [angolo(a0, b0), angolo(a1, b0), angolo(a1, b1), angolo(a0, b1)] }
}
const minimo = a => [a.reduce((m, x) => Math.min(m, x), Infinity)]

// Volume solo se la superficie è chiusa: altrimenti il numero non vorrebbe dire niente
export function volume(t) {
  const nomi = new Map(), id = i => { const k = `${Math.round(t[i] * 1e4)},${Math.round(t[i + 1] * 1e4)},${Math.round(t[i + 2] * 1e4)}`; let n = nomi.get(k); if (n === undefined) nomi.set(k, n = nomi.size); return n }
  const lati = new Map(); let v = 0
  for (let i = 0; i < t.length; i += 9) {
    const n = [id(i), id(i + 3), id(i + 6)]; if (n[0] === n[1] || n[1] === n[2] || n[0] === n[2]) continue
    for (let j = 0; j < 3; j++) { const a = n[j], b = n[(j + 1) % 3], k = a < b ? `${a} ${b}` : `${b} ${a}`; lati.set(k, (lati.get(k) ?? 0) + (a < b ? 1 : -1)) }
    v += t[i] * (t[i + 4] * t[i + 8] - t[i + 5] * t[i + 7]) + t[i + 1] * (t[i + 5] * t[i + 6] - t[i + 3] * t[i + 8]) + t[i + 2] * (t[i + 3] * t[i + 7] - t[i + 4] * t[i + 6])
  }
  return lati.size && [...lati.values()].every(n => n === 0) ? Math.abs(v / 6) : null
}

// punti: [[x, y, z]] in metri. In pianta le altezze sono solo disegno e non contano.
export function tratto(a, b, inPiano = false) {
  const piano = Math.hypot(b[0] - a[0], b[2] - a[2]), su = inPiano ? 0 : Math.abs(b[1] - a[1])
  return { distanza: Math.hypot(piano, su), piano, dislivello: su }
}
export function contorno(punti, inPiano = false) { // area del poligono nello spazio, anche su una parete
  const p = inPiano ? punti.map(q => [q[0], 0, q[2]]) : punti, n = [0, 0, 0]; let perimetro = 0
  p.forEach((a, i) => { const b = p[(i + 1) % p.length]; perimetro += Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]); n[0] += a[1] * b[2] - a[2] * b[1]; n[1] += a[2] * b[0] - a[0] * b[2]; n[2] += a[0] * b[1] - a[1] * b[0] })
  return { area: Math.hypot(...n) / 2, perimetro }
}
