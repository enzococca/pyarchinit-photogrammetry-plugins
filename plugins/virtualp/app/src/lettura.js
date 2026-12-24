// Lettura ad alta voce di un documento, con le voci del computer: il testo non esce da qui. Provata in test/lettura.test.js
import { pulita } from './comandi-voce.js'

const LUNGA = 200 // i browser troncano le letture lunghe: si legge a frasi
export function frasi(testo) {
  const out = []
  for (const f of testo.split(/(?<=[.!?;:])\s+/)) {
    let riga = ''
    for (const p of f.split(/\s+/).filter(Boolean)) {
      if (riga && riga.length + 1 + p.length > LUNGA) { out.push(riga); riga = p } else riga = riga ? `${riga} ${p}` : p
    }
    if (riga) out.push(riga)
  }
  return out
}

// solo voci italiane installate qui: quelle "in rete" manderebbero il testo a un server
const voceLocale = synth => synth?.getVoices().filter(v => v.localService && /^it([-_]|$)/i.test(v.lang)).sort((a, b) => a.name.includes('(') - b.name.includes('('))[0]

export class Lettore {
  attivo = false; #turno = 0
  constructor(synth = globalThis.speechSynthesis, Frase = globalThis.SpeechSynthesisUtterance) { Object.assign(this, { synth, Frase }) }
  get pronto() { return !!voceLocale(this.synth) }
  // pezzi: [{testo, inizio?}]; false se sul computer non c'è una voce italiana
  leggi(pezzi, finito = () => {}) {
    this.ferma()
    const voce = voceLocale(this.synth), coda = pezzi.flatMap(p => frasi(p.testo).map((testo, i) => ({ testo, inizio: i ? null : p.inizio })))
    if (!voce || !coda.length) return false
    const mio = ++this.#turno, avanti = i => {
      if (mio !== this.#turno) return
      if (i >= coda.length) { this.attivo = false; return finito() }
      coda[i].inizio?.()
      const f = this.frase = new this.Frase(coda[i].testo) // tenuta da parte: se no il browser può perderne la fine
      Object.assign(f, { voice: voce, lang: voce.lang, onend: () => avanti(i + 1), onerror: () => { if (mio === this.#turno) { this.attivo = false; finito() } } })
      this.synth.speak(f)
    }
    this.attivo = true; avanti(0); return true
  }
  ferma() { this.#turno++; if (this.attivo) this.synth.cancel(); this.attivo = false }
}

// il capoverso scelto, o tutta la pagina segnando il capoverso che si sta leggendo
export function leggiPagina(lettore, documento, aggiorna = () => {}) {
  const uno = documento.scelto, voci = documento.voci
  const pezzi = uno ? [{ testo: voci[uno - 1].testo }] : voci.map((v, i) => ({ testo: v.testo, inizio: () => { documento.scegli(i + 1); aggiorna() } }))
  return lettore.leggi(pezzi, () => { if (!uno) documento.scegli(null); aggiorna() })
}

// le parole che interrompono la lettura, anche se il microfono ha sentito altro prima (la lettura stessa)
export const FERMA = ['smetti di leggere', 'basta leggere', 'ferma la lettura', 'silenzio']
export const fermaLettura = sentito => { const t = pulita(sentito.replaceAll('[unk]', ' ')); return FERMA.some(f => t === f || t.endsWith(` ${f}`)) }
