// La visita guidata: per ogni tappa lo schermo si muove, poi Jarvis racconta. Provata in test/visita.test.js
const pausa = ms => new Promise(ok => setTimeout(ok, ms)), parole = t => t.split(/\s+/).filter(Boolean).length
// mostra(tappa): slide, mossa e pezzo. jarvis: {racconta, libero, stato, finito}. cambiata(): è cominciata o finita
export function creaVisita({ jarvis, mostra, cambiata = () => {}, attesa = pausa, ora = () => performance.now() }) {
  let turno = 0, attiva = false
  function ferma() { if (!attiva) return false; turno++; attiva = false; jarvis()?.zitto?.(); cambiata(); return true }
  async function parti({ tappe, minuti, lingua }) {
    ferma(); const mio = ++turno; attiva = true; cambiata(); const via = () => mio !== turno
    const libero = async max => { for (let i = 0; !jarvis().libero && i < max * 10 && !via(); i++) await attesa(100) }
    let finita = false
    try {
      await libero(15); await attesa(500)
      const inizio = ora(); let passo = 60000 / 140, dette = 0 // ms per parola: si misura strada facendo
      for (let i = 0; i < tappe.length && !via(); i++) {
        // in ritardo sul tempo promesso si salta una tappa di mezzo, mai l'ultima
        const restano = tappe.slice(i).reduce((s, t) => s + parole(t.racconto) * passo + 1500, 0), avanzo = minuti * 66000 - (ora() - inizio)
        if (i > 0 && i < tappe.length - 1 && restano > avanzo + 4000) continue
        await mostra(tappe[i]); if (via()) break
        const da = ora(), esito = await jarvis().racconta(tappe[i].racconto, lingua); if (via()) break
        if (esito === true) { dette += parole(tappe[i].racconto); passo = passo * 0.5 + ((ora() - da) / parole(tappe[i].racconto)) * 0.5 }
        else if (esito === 'interrotto') await libero(120)
        else return 'La visita si è interrotta: Jarvis non è più collegato.'
      }
      finita = !via()
    } finally { if (mio === turno) { attiva = false; cambiata() } jarvis()?.finito() }
    return finita ? null : undefined
  }
  return { parti, ferma, get attiva() { return attiva } }
}
