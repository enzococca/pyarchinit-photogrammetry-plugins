// Dalla maschera del ritaglio a quanto si vede della persona. Senza browser: provato in test/spazi.test.js
// m: valori 0-1 (o 0-255 con soglia adatta), righe dall'alto. Restituisce frazioni dell'immagine, o null se non c'è nessuno:
//   x (centro del corpo), alto (cima della testa), basso, larga (larghezza tipica della parte bassa)
export function misuraSagoma(m, w, h, soglia = 0.6) {
  const colonne = new Uint32Array(w); let tot = 0
  for (let y = 0; y < h; y += 2) for (let x = 0; x < w; x++) if (m[y * w + x] > soglia) { colonne[x]++; tot++ }
  if (tot < (w * h) / 2 * 0.015) return null
  let s = 0, cx = 0; while (cx < w && (s += colonne[cx]) < tot / 2) cx++ // la mediana: un braccio teso sposta poco
  // testa e piedi si cercano solo vicino all'asse del corpo: una mano alzata di lato non allunga la figura
  const r = Math.max(2, Math.round(w * 0.035)); let alto = -1, basso = -1; const larghe = []
  for (let y = 0; y < h; y++) {
    let c = 0, tutta = 0
    for (let x = 0; x < w; x++) if (m[y * w + x] > soglia) { tutta++; if (Math.abs(x - cx) <= r) c++ }
    if (c >= r) { if (alto < 0) alto = y; basso = y }
    larghe.push(tutta)
  }
  if (alto < 0) return null
  const sotto = larghe.slice(Math.round((alto + basso) / 2), basso + 1).sort((a, b) => a - b)
  return { x: (cx + 0.5) / w, alto: alto / h, basso: (basso + 1) / h, larga: sotto[sotto.length >> 1] / w }
}

// Quanta parte della statura si vede. alta e larga nella stessa unità; tagliata: il corpo esce dal bordo in basso
export const quantaPersona = (alta, larga, tagliata) => (tagliata ? Math.min(0.75, Math.max(0.3, (alta / Math.max(1e-6, larga)) * 0.29)) : 1)
