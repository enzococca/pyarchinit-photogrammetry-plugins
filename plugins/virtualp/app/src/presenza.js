// Quanto si vede chi presenta: a figura intera, piccolo in basso a destra che esce da un cerchio di luce, o per niente.
// Le mani lavorano comunque a tutto schermo. I conti sono provati in test/presenza.test.js
const POI = { intera: 'piccola', piccola: 'nascosta', nascosta: 'intera' }
export const INVITO = { intera: 'Tu in piccolo', piccola: 'Nascondimi', nascosta: 'Tu intero' }

// Mentre Jarvis spiega chi presenta si fa da parte da solo; una parola di risposta non basta, e una pausa non lo fa tornare.
const COMINCIA = 1200, FINISCE = 2500
export class Presenza {
  constructor(scelta) { this.scelta = scelta; this.da = this.fine = null; this.daParte = this.mia = false }
  get ora() { return this.scelta === 'intera' && this.daParte && !this.mia ? 'piccola' : this.scelta }
  get prossima() { return POI[this.ora] }
  scegli(come) { this.scelta = come; this.mia = this.da !== null } // chi sceglie mentre Jarvis parla ha ragione
  passo(ora, spiega) {
    if (spiega) { this.da ??= ora; this.fine = ora; if (ora - this.da > COMINCIA) this.daParte = true }
    else if (this.da !== null && ora - this.fine > FINISCE) { this.da = null; this.daParte = this.mia = false }
    return this.ora
  }
}

// Dove va la figura. m: la sagoma in frazioni dello schermo; destra: il bordo da non passare (px)
export function posa(m, w, h, destra = w) {
  const corpo = Math.max(0.1, m.basso - m.alto), alta = Math.min(h * 0.09, w * 0.12), scala = Math.min(0.5, Math.max(0.05, alta / (corpo * h)))
  const raggio = Math.max(24, alta * 0.36)
  return { scala, raggio, x: Math.min(destra, w) - raggio - Math.max(18, w * 0.025), y: h * 0.89 }
}
// k: 0 a tutto schermo, 1 in piccolo; giu: 0 fuori dal cerchio, 1 sparito dentro. taglio: dove finisce la figura, in frazioni della tela
export function disposta(m, p, k, giu, w, h) {
  const taglio = m.basso - (m.basso - m.alto + 0.04) * giu, s = Math.exp(Math.log(p.scala) * k)
  return { s, x: (p.x - m.x * w * p.scala) * k, y: (p.y - taglio * h * p.scala) * k, taglio, sfuma: k * (0.03 + 0.13 * (m.parte < 0.98 ? 1 : 0)) }
}

const STANZA = { classico: 'quieto', ologramma: 'sala', codice: 'codice', spazio: 'spazio' }
// Uno sfondo al posto della stanza: togliendo la persona, il video a tutto schermo non si può lasciare
export const alPosto = (sfondo, stile) => (sfondo === 'webcam' || sfondo === 'sfocato' ? STANZA[stile] : sfondo)

export function segui(c, da, a, dt, subito) {
  const corta = (c === 'alto' && a > da) || (c === 'basso' && a < da)
  return da + (a - da) * (1 - Math.exp(-(subito ? 4 : corta ? 0.08 : 0.9) * dt))
}
const INTERO = { x: 0.5, alto: 0.12, basso: 1, parte: 0.4 }
// La parte che tocca la pagina: sposta la tela del ritaglio e il cerchio
export class Cerchio {
  constructor(tela, anello) { Object.assign(this, { tela, anello, k: 0, giu: 0, m: { ...INTERO }, calmo: matchMedia('(prefers-reduced-motion: reduce)').matches }) }
  get serve() { return this.giu < 0.99 } // sparito del tutto: il video non si ritaglia nemmeno
  aggiorna(come, misure, dt, dentro) {
    const verso = (da, a, v) => { const n = this.calmo ? a : da + (a - da) * (1 - Math.exp(-v * dt)); return Math.abs(n - a) < 0.002 ? a : n }
    // nascondendosi prima si va nel cerchio e poi giù; tornando il contrario
    const via = come === 'nascosta'
    this.k = verso(this.k, come === 'intera' && this.giu < 0.05 ? 0 : 1, 6); this.giu = verso(this.giu, via && this.k > 0.9 ? 1 : via ? this.giu : 0, 5)
    if (misure) { // sempre con calma, anche con "Riduci movimento": una mano davanti alla testa accorcia la sagoma, e la figura non deve ingrandirsi
      this.eta = this.k > 0 ? (this.eta ?? 0) + dt : 0
      for (const c of ['x', 'alto', 'basso', 'parte']) this.m[c] = segui(c, this.m[c], misure[c], dt, this.eta < 1.5)
    }
    const { tela, anello, k, giu } = this, w = innerWidth, h = innerHeight, attivo = k > 0 && !dentro
    anello.hidden = !attivo || giu === 1
    if (!attivo) { if (this.messo) { this.messo = false; tela.style.cssText = '' } return }
    const j = document.getElementById('jarvis')?.getBoundingClientRect(), bordo = j?.width && j.left > w / 2 ? j.left : w
    this.bordo = verso(this.bordo ?? bordo, bordo, 5)
    const p = posa(this.m, w, h, this.bordo), d = disposta(this.m, p, k, giu, w, h)
    const maschera = `linear-gradient(#000 ${((d.taglio - d.sfuma) * 100).toFixed(2)}%, transparent ${(d.taglio * 100 + (1 - k) * 60).toFixed(2)}%)`
    this.messo = true; Object.assign(tela.style, { transformOrigin: '0 0', transform: `translate(${d.x.toFixed(1)}px, ${d.y.toFixed(1)}px) scale(${d.s.toFixed(4)})`, maskImage: maschera, webkitMaskImage: maschera, visibility: giu === 1 ? 'hidden' : 'visible' })
    Object.assign(anello.style, { left: `${p.x}px`, top: `${p.y}px`, width: `${p.raggio * 2}px`, opacity: Math.max(0, k * 2 - 1) * (1 - giu ** 4) })
  }
}
