// Tutti i modi di indicare finiscono qui: mani (MediaPipe) e mouse danno gli stessi puntatori.
import { FilesetResolver, HandLandmarker } from '@mediapipe/tasks-vision'
import { Filtro, Presa, doppia, posa, punta, suSchermo } from './gesti.js'

const TENUTA = 250 // ms: la mano persa per qualche fotogramma non lascia cadere il pezzo
const CONFERMA = 55 // ms: una posa nuova vale solo se dura almeno un paio di fotogrammi

export class Puntatori {
  attivi = new Map() // id -> {id, x, y, pizzico, info, mano}
  viste = [] // tutte le mani in vista, anche chiuse o aperte, per i gesti a due mani
  #mani = new Map(); #numero = 0

  mouse(el) {
    const p = { id: 'mouse', x: 0, y: 0, pizzico: false, mano: false }
    addEventListener('pointermove', e => { p.x = e.clientX; p.y = e.clientY; this.attivi.set('mouse', p) })
    el.addEventListener('pointerdown', e => { if (e.button === 0) { p.x = e.clientX; p.y = e.clientY; p.pizzico = true; p.lascia = false; this.attivi.set('mouse', p) } })
    // si lascia solo dopo un fotogramma, così anche un tocco rapidissimo viene visto
    addEventListener('pointerup', () => { p.lascia = true })
    addEventListener('pointercancel', () => { p.lascia = true })
    document.documentElement.addEventListener('pointerleave', () => { this.attivi.delete('mouse'); p.pizzico = false })
  }

  fineFotogramma() { for (const p of this.attivi.values()) if (p.lascia) { p.pizzico = false; p.lascia = false } }

  async mani(video) {
    const file = await FilesetResolver.forVisionTasks(new URL('wasm', document.baseURI).href)
    const opzioni = delegate => ({
      baseOptions: { modelAssetPath: new URL('models/hand_landmarker.task', document.baseURI).href, delegate },
      runningMode: 'VIDEO', numHands: 2, minHandDetectionConfidence: 0.5, minHandPresenceConfidence: 0.5, minTrackingConfidence: 0.5,
    })
    const rete = await HandLandmarker.createFromOptions(file, opzioni('GPU')).catch(() => HandLandmarker.createFromOptions(file, opzioni('CPU')))
    let ultimo = -1
    const ciclo = () => {
      if (video.readyState >= 2 && video.currentTime !== ultimo) {
        ultimo = video.currentTime
        const ora = performance.now()
        this.#leggi(rete.detectForVideo(video, ora), video, ora)
      }
      requestAnimationFrame(ciclo)
    }
    ciclo()
  }

  #leggi(esito, video, ora) {
    const v = { w: video.videoWidth, h: video.videoHeight }, s = { w: innerWidth, h: innerHeight }
    const libere = new Set(this.#mani.values()), viste = []
    esito.landmarks.forEach((p, i) => {
      if (doppia(esito.landmarks, i, v.w / v.h)) return
      const [polso, base, mignolo] = [0, 5, 17].map(k => suSchermo(p[k], v, s))
      const palmo = Math.max(Math.hypot(polso.x - base.x, polso.y - base.y), Math.hypot(base.x - mignolo.x, base.y - mignolo.y) * 1.2)
      const x = (polso.x + base.x + mignolo.x) / 3, y = (polso.y + base.y + mignolo.y) / 3
      // è la mano più vicina a dov'era prima: "destra" e "sinistra" a volte si scambiano
      let m = null, min = palmo * 2.5
      for (const q of libere) { const d = Math.hypot(q.x - x, q.y - y); if (d < min) { min = d; m = q } }
      if (m) libere.delete(m); else { m = { id: `mano${++this.#numero}`, stato: {}, presa: new Presa() }; this.#mani.set(m.id, m) }

      const chi = (esito.handedness ?? esito.handednesses)[i]?.[0] // destra/sinistra: media nel tempo, un'etichetta sola può sbagliare
      if (chi) m.destra = (m.destra ?? 0) * 0.85 + (chi.categoryName === 'Right' ? 1 : -1) * chi.score * 0.15
      const nuova = posa(esito.worldLandmarks[i], m.stato, { img: p.map(k => ({ x: k.x * (v.w / v.h), y: k.y })), destra: (m.destra ?? 1) > 0 })
      // staccare le dita vale subito: il pezzo si lascia nello stesso istante
      if (!m.stato.tipo || nuova.tipo === m.stato.tipo || m.stato.tipo === 'pizzico') { m.stato = nuova; m.dubbio = null }
      else if (m.dubbio?.tipo !== nuova.tipo) m.dubbio = { tipo: nuova.tipo, da: ora }
      else if (ora - m.dubbio.da >= CONFERMA) { m.stato = nuova; m.dubbio = null }
      const tipo = m.stato.tipo, q = suSchermo(punta(p, tipo), v, s)
      Object.assign(m, { x, y, palmo: m.palmo ? m.palmo + (palmo - m.palmo) * 0.3 : palmo, px: q.x, py: q.y, tipo, vista: ora, punti: p.map(k => suSchermo(k, v, s)) })
      viste.push(m)
      const teneva = m.presa.tiene, tiene = m.presa.aggiorna(tipo, ora, { x, y, palmo })
      if (tiene) { // chiudendo le dita la punta si sposta: da qui guida il palmo, e il cursore resta dov'era
        const prima = this.attivi.get(m.id)
        if (!teneva) { m.scarto = { x: (prima?.x ?? q.x) - x, y: (prima?.y ?? q.y) - y }; m.fx = new Filtro(); m.fy = new Filtro() }
        m.puntava = ora; m.salto = null; m.era = 'presa'
        this.attivi.set(m.id, { id: m.id, x: m.fx.next(x, ora) + m.scarto.x, y: m.fy.next(y, ora) + m.scarto.y, pizzico: true, soloPezzi: m.presa.soloPezzi, info: false, mano: true }); return
      }
      if (tipo !== 'indica' && tipo !== 'info') { if (this.attivi.get(m.id)?.pizzico) this.attivi.delete(m.id); return }

      if (!m.fx || ora - m.puntava > TENUTA) { m.fx = new Filtro(); m.fy = new Filtro(); m.salto = null; m.era = tipo }
      const vecchio = this.attivi.get(m.id)
      // stringendo le dita il punto guida cambia: il cursore non salta, ci arriva piano
      if (m.era !== tipo && vecchio) m.salto = { x: vecchio.x - q.x, y: vecchio.y - q.y, da: ora }
      if (m.era !== tipo) { m.fx = new Filtro(); m.fy = new Filtro() }
      m.era = tipo; m.puntava = ora
      const k = m.salto ? Math.exp(-(ora - m.salto.da) / 250) : 0
      this.attivi.set(m.id, { id: m.id, x: m.fx.next(q.x, ora) + (m.salto?.x ?? 0) * k, y: m.fy.next(q.y, ora) + (m.salto?.y ?? 0) * k, pizzico: false, info: tipo === 'info', mano: true })
    })
    this.viste = viste
    for (const [id, m] of this.#mani) {
      if (ora - (m.puntava ?? 0) > (m.presa.tiene ? 500 : TENUTA)) this.attivi.delete(id)
      if (ora - m.vista > (m.presa.tiene ? 500 : TENUTA)) this.#mani.delete(id)
    }
  }
}
