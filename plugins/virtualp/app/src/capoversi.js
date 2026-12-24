// Le righe di una pagina PDF -> capoversi. Senza browser: provato in test/capoversi.test.js
// pezzi: [{x, y, w, h, testo}] nell'ordine del file, y dall'alto. Restituisce [{x, y, w, h, testo}] in ordine di lettura.
export function capoversi(pezzi) {
  const righe = []
  for (const p of pezzi) {
    if (!p.testo.trim() || !(p.h > 0)) continue
    const r = righe.at(-1)
    if (r && Math.abs(p.y + p.h - (r.y + r.h)) < Math.max(p.h, r.h) * 0.5 && p.x > r.x && p.x - (r.x + r.w) < Math.max(p.h, r.h) * 2.5) { // stessa riga; un salto largo è un'altra colonna
      const alto = Math.min(r.y, p.y), spazio = p.x - (r.x + r.w) > p.h * 0.12 && !/\s$/.test(r.testo) && !/^\s/.test(p.testo)
      r.h = Math.max(r.y + r.h, p.y + p.h) - alto; r.y = alto; r.w = Math.max(r.x + r.w, p.x + p.w) - r.x; r.testo += (spazio ? ' ' : '') + p.testo
    } else righe.push({ ...p })
  }
  const blocchi = []
  for (const r of righe) {
    const b = blocchi.at(-1), u = b?.ultima
    const continua = b && r.y > u.y && r.y - (u.y + u.h) < u.h * 0.85 && Math.abs(r.h - u.h) < u.h * 0.25 && r.x < b.x + b.w && r.x + r.w > b.x
      && !(b.righe > 1 && r.x > b.x + r.h * 0.9 && u.x <= b.x + r.h * 0.3) // un rientro apre un capoverso nuovo
      && !(/[.:;!?]\s*$/.test(u.testo) && u.w < b.w * 0.8 && b.righe > 1) // la riga prima finisce corta: il capoverso era finito
    if (!continua) { blocchi.push({ x: r.x, y: r.y, w: r.w, h: r.h, testo: r.testo.trim(), righe: 1, ultima: r }); continue }
    const x = Math.min(b.x, r.x), y = Math.min(b.y, r.y)
    b.w = Math.max(b.x + b.w, r.x + r.w) - x; b.h = Math.max(b.y + b.h, r.y + r.h) - y; b.x = x; b.y = y
    b.testo = /\p{L}-$/u.test(b.testo) ? b.testo.slice(0, -1) + r.testo.trim() : `${b.testo} ${r.testo.trim()}`; b.righe++; b.ultima = r
  }
  return blocchi.filter(b => b.testo.length > 3).map(({ x, y, w, h, testo }) => ({ x, y, w, h, testo })) // via i numeri di pagina
}
