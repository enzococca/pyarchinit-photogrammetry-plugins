// Dialogo con l'archivio delle presentazioni (ppg_virtualp/server.py)
export async function api(metodo, percorso, corpo) {
  const blob = corpo instanceof Blob
  let r
  try { r = await fetch(`/api/${percorso}`, { method: metodo, headers: { 'X-VirtualP': '1' }, body: corpo === undefined || blob ? corpo : JSON.stringify(corpo) }) }
  catch { throw new Error('L\'app non risponde: controlla che il progetto sia ancora aperto in pyarchinit-photogrammetry.') }
  if (r.headers.get('Content-Type')?.includes('pdf')) return r.arrayBuffer()
  const dati = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(dati.errore ?? `Errore ${r.status}`)
  return dati
}
export const indirizzo = (id, file) => `/presentazioni/${id}/${file.split('/').map(encodeURIComponent).join('/')}`

export function crea(tag, attributi = {}, ...figli) {
  const e = document.createElement(tag)
  for (const [k, v] of Object.entries(attributi)) {
    if (k.startsWith('on')) e.addEventListener(k.slice(2), v)
    else if (k in e && k !== 'list') e[k] = v
    else e.setAttribute(k, v)
  }
  e.append(...figli.flat().filter(f => f !== null && f !== undefined && f !== false))
  return e
}
