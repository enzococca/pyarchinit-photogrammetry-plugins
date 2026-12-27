// Tutti i modi di indicare finiscono qui: mani (MediaPipe) e mouse danno gli stessi puntatori.
import { FaceLandmarker, FilesetResolver, HandLandmarker } from '@mediapipe/tasks-vision'
import { CHIUSE, CORRE, Filtro, Presa, allarga, dentroSchermo, doppia, finta, fuoriPortata, posa, punta, riquadroViso, suSchermo } from './gesti.js'

const TENUTA = 250 // ms: la mano persa per qualche fotogramma non lascia cadere il pezzo
const CONFERMA = 55 // ms: una posa nuova vale solo se dura almeno un paio di fotogrammi

export class Puntatori {
  attivi = new Map() // id -> {id, x, y, pizzico, info, mano}
  viste = [] // tutte le mani in vista, anche chiuse o aperte, per i gesti a due mani
  viso = null // dove sta il viso, in frazioni del video
  largo = 0 // 1: chi presenta non si vede per intero, il cursore può non combaciare con la mano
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
      runningMode: 'VIDEO', numHands: 3, minHandDetectionConfidence: 0.5, minHandPresenceConfidence: 0.5, minTrackingConfidence: 0.5,
    })
    const rete = await HandLandmarker.createFromOptions(file, opzioni('GPU')).catch(() => HandLandmarker.createFromOptions(file, opzioni('CPU')))
    // dov'è il viso: serve a non scambiarlo per una mano. Se non parte, le mani funzionano lo stesso
    const base = delegate => ({ baseOptions: { modelAssetPath: new URL('models/face_landmarker.task', document.baseURI).href, delegate }, runningMode: 'VIDEO', numFaces: 1 })
    let volto = null; FaceLandmarker.createFromOptions(file, base('GPU')).catch(() => FaceLandmarker.createFromOptions(file, base('CPU'))).then(v => { volto = v }).catch(e => console.warn('viso', e))
    let guardato = 0
    const guarda = (ora, ogni) => {
      if (!volto || ora - guardato < ogni) return
      guardato = ora; const punti = volto.detectForVideo(video, ora).faceLandmarks?.[0]
      if (punti) { this.viso = riquadroViso(punti); this.visoDa = ora } else if (ora - (this.visoDa ?? 0) > 10000) this.viso = null // il braccio alzato copre il viso: si ricorda dov'era
    }
    let ultimo = -1
    const ciclo = () => {
      if (video.readyState >= 2 && video.currentTime !== ultimo) {
        ultimo = video.currentTime
        const ora = performance.now()
        try { // un fotogramma andato storto non deve spegnere le mani
          const esito = rete.detectForVideo(video, ora)
          this.#leggi(esito, video, ora)
          guarda(ora, esito.landmarks.length ? 200 : 700)
        } catch (e) { if (!this.guasto) console.error(e); this.guasto = true; this.viste = []; this.#mani.clear(); for (const id of [...this.attivi.keys()]) if (id.startsWith('mano')) this.attivi.delete(id) }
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
      const largo = this.largo, palmo = (1 + (CORRE - 1) * largo) * Math.max(Math.hypot(polso.x - base.x, polso.y - base.y), Math.hypot(base.x - mignolo.x, base.y - mignolo.y) * 1.2)
      const { x, y } = allarga({ x: (polso.x + base.x + mignolo.x) / 3, y: (polso.y + base.y + mignolo.y) / 3 }, s, largo, false)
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
      const media = c => (p[0][c] + p[5][c] + p[17][c]) / 3
      if (finta(m, { x: media('x'), y: media('y') }, this.viso, m.stato.tipo, ora, m.palmo && ora - m.vista < 400 && Math.hypot(m.x - x, m.y - y) > palmo * 0.9)) { Object.assign(m, { x, y, palmo, vista: ora }); m.presa = new Presa(); m.stretta = false; this.attivi.delete(m.id); return }
      const tipo = m.stato.tipo, dito = suSchermo(punta(p, tipo), v, s), libero = allarga(dito, s, largo), q = dentroSchermo(libero, s)
      Object.assign(m, { x, y, palmo: m.palmo ? m.palmo + (palmo - m.palmo) * 0.3 : palmo, px: libero.x, py: libero.y, tipo, vista: ora, mondo: esito.worldLandmarks[i], punti: p.map(k => { const a = suSchermo(k, v, s); const g = 1 - largo * 0.45; return largo ? { x: (a.x - dito.x) * g + libero.x, y: (a.y - dito.y) * g + libero.y } : a }) })
      const teneva = m.presa.tiene, tiene = m.presa.aggiorna(tipo, ora, { x, y, palmo }), fuori = fuoriPortata(libero, s)
      m.stretta = tiene && (m.stretta || !fuori) // chi trascina un pezzo può uscire dal bordo
      if (fuori && !m.stretta) { m.presa = new Presa(); this.attivi.delete(m.id); return } // un pugno chiuso fuori non ha preso niente
      viste.push(m)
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
    for (const m of viste) if (!CHIUSE.includes(m.tipo) && m.tipo !== 'riposo') m.usata = false
    this.viste = viste.slice(0, 2) // se ne cercano tre, perché una può essere il viso
    for (const [id, m] of this.#mani) {
      if (ora - (m.puntava ?? 0) > (m.presa.tiene ? 500 : TENUTA)) this.attivi.delete(id)
      if (ora - m.vista > (m.presa.tiene ? 500 : TENUTA)) this.#mani.delete(id)
    }
  }
}
