// A che punto è un racconto detto a voce: confronta il testo da dire con quello sentito. Senza browser: provato in test/visita.test.js
const pulite = t => t.split(/\s+/).map(p => p.toLowerCase().normalize('NFD').replace(/[^\p{L}\p{N}]/gu, '')).filter(Boolean)
export function segui(testo) {
  const intere = testo.split(/\s+/).filter(p => /[\p{L}\p{N}]/u.test(p)), attese = pulite(testo); let punto = 0
  return {
    // rifà il conto su tutto ciò che si è sentito: le parole arrivano a pezzi
    sente(detto) {
      punto = 0
      for (const p of pulite(detto)) { // la parola attesa, o una lunga poco più avanti: qualcuna la cambia o la salta
        if (attese[punto] === p) { punto++; continue }
        const salto = p.length > 4 ? attese.slice(punto, punto + 8).indexOf(p) : -1; if (salto > 0) punto += salto + 1
      }
    },
    get finito() { return punto >= attese.length - 2 },
    get resto() { return intere.slice(punto).join(' ') },
    // detto con parole sue o tradotto: allora vale quante ne ha dette
    bastano: detto => pulite(detto).length >= attese.length * 0.9,
  }
}
// che fare adesso: 'aspetta', 'riprendi' (si è fermato a metà) o 'fatto'. muto: ms di silenzio
export function mossa({ finito, muto, domanda, riprese }) {
  if (finito) return muto > (domanda ? 3500 : 900) ? 'fatto' : 'aspetta'
  if (muto < (domanda ? 6000 : 4500)) return 'aspetta' // una pausa fra due frasi non è la fine
  return riprese < 2 ? 'riprendi' : 'fatto'
}
