// Un PDF aperto: una pagina alla volta, con i capoversi numerati. Lo usano il visore in scena e il costruttore.
import { crea } from './archivio.js'
import { capoversi } from './capoversi.js'

const RISORSE = '/node_modules/pdfjs-dist/'
export async function pdfjs() {
  const m = await import('pdfjs-dist'); m.GlobalWorkerOptions.workerSrc = (await import('pdfjs-dist/build/pdf.worker.min.mjs?url')).default; return m
}
// caratteri non inclusi nel file e scansioni compresse hanno bisogno di queste risorse
export const RISORSE_PDF = { standardFontDataUrl: `${RISORSE}standard_fonts/`, cMapUrl: `${RISORSE}cmaps/`, cMapPacked: true, wasmUrl: `${RISORSE}wasm/`, iccUrl: `${RISORSE}iccs/` }

export class Documento {
  pagine = 0; n = 0; scelto = null; voci = []; aspetto = 0.7; #turno = 0
  constructor(url) {
    this.url = url; this.foglio = crea('div', { className: 'foglio-pdf' })
    this.pronto = this.#apri()
  }
  async #apri() {
    this.lib = await pdfjs(); this.compito = this.lib.getDocument({ url: this.url, ...RISORSE_PDF })
    this.pdf = await this.compito.promise.catch(() => { throw new Error('Questo PDF non si apre: forse è protetto o rovinato.') })
    this.pagine = this.pdf.numPages; await this.vai(1)
  }
  // capoverso: da 1, o null per la pagina intera. false se la pagina non c'è
  async vai(n, capoverso = null) {
    if (n < 1 || n > this.pagine) return false
    if (n !== this.n) {
      const mio = ++this.#turno, pagina = await this.pdf.getPage(n), v1 = pagina.getViewport({ scale: 1 }), vista = pagina.getViewport({ scale: 1800 / v1.width })
      const tela = crea('canvas', { width: Math.round(vista.width), height: Math.round(vista.height) })
      const [testo] = await Promise.all([pagina.getTextContent(), pagina.render({ canvas: tela, viewport: vista }).promise])
      if (mio !== this.#turno) return true // nel frattempo è stata chiesta un'altra pagina
      const pezzi = testo.items.filter(i => i.str).map(i => { const t = this.lib.Util.transform(vista.transform, i.transform), h = Math.hypot(t[2], t[3]); return { x: t[4], y: t[5] - h * 0.85, w: i.width * vista.scale, h, testo: i.str } })
      this.voci = capoversi(pezzi); this.n = n; this.aspetto = vista.width / vista.height
      const px = (v, tot) => `${(v / tot) * 100}%`, m = 10
      this.foglio.replaceChildren(tela, ...this.voci.map((c, i) => {
        const e = crea('div', { className: 'capoverso' }, crea('i', { textContent: i + 1 })); e.dataset.hit = 'capoverso'; e.numero = i + 1
        Object.assign(e.style, { left: px(c.x - m, vista.width), top: px(c.y - m, vista.height), width: px(c.w + m * 2, vista.width), height: px(c.h + m * 2, vista.height) }); return e
      }))
      this.riquadri = this.voci.map(c => ({ x: c.x / vista.width, y: c.y / vista.height, w: c.w / vista.width, h: c.h / vista.height }))
      pagina.cleanup()
    }
    this.scegli(capoverso); return true
  }
  scegli(c) {
    this.scelto = c && c >= 1 && c <= this.voci.length ? c : null
    this.foglio.classList.toggle('scelta', !!this.scelto); this.foglio.querySelectorAll('.capoverso').forEach(e => e.classList.toggle('scelto', e.numero === this.scelto))
    return !c || !!this.scelto
  }
  get riquadro() { return this.scelto ? this.riquadri[this.scelto - 1] : null }
  chiudi() { this.#turno++; this.compito?.destroy() }
}
