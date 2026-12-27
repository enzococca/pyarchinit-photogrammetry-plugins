// Il monumento smontabile: un proxy .glb per unità, con le informazioni dell'em.json.
// La stessa scena mostra anche le piante per fase (tipo 'pianta'): ogni US è una lastra, ogni fase un livello.
import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { coloreLinee, comuni, LINEE, materiali, pedana } from './ologramma.js'
import { decifra } from './mani-luce.js'
import { SEGNI } from './sfondi.js'
import { dopoStrato, haStrati, inquadra, ordineCostruzione, siVede, smontaPerPeriodo, smontaSopra, STRATI, unitaDellaScena } from './modello-dati.js'
import { unitaDellaPianta } from './pianta.js'
import { Spazi, nomePiano } from './spazi.js'
import { Figura, nuovoTaglio, tagliabile, tagliato } from './figura.js'
import { Fili, targa, TINTE } from './fili.js'
import { Metro } from './metro.js'
import { Visore, genere, miniature } from './media.js'

const SCHERMO = { sinistra: 0.3, centro: 0.5, destra: 0.7 }
const FOV = 30, FOV_DENTRO = 50, DIST = 10, ALTO = 2 * DIST * Math.tan((FOV * Math.PI) / 360)
const v3 = () => new THREE.Vector3()

export class ScenaModello {
  parti = []; visti = []; aperto = 0; apertoA = 0; giro = 0.6; piega = 0.2; zoom = 1; attiva = null; info = null; presa = null; entrata = 0; posto = { x: 0, y: 0 }
  codice = null; conCodice = false; passo = null // torre del codice: righe vere e percorso guidato
  strato = null; velo = 1 // originale e ricostruzione insieme: quale dei due si vede, e quanto è piena la ricostruzione
  immersa = false; k = 0; livello = 0 // chi presenta dentro il modello: k va da 0 (fuori) a 1 (dentro)

  get comandi() {
    const smonta = [() => (this.apertoA > 0.5 ? 'Rimonta' : 'Smonta'), () => this.alterna()]
    const codice = [() => (this.conCodice ? 'Nascondi codice' : 'Mostra codice'), () => this.voce('codice', !this.conCodice)]
    if (this.passo !== null) return [['Passo prima', () => this.voce('passo', -1)], ['Passo dopo', () => this.voce('passo', 1)], codice, ['Fine percorso', () => this.voce('percorso', false)]]
    if (this.metro.attivo) return [['Due punti', () => this.voce('misura', 'distanza')], ['Area a punti', () => this.voce('misura', 'traccia')], ['Questo pezzo', () => this.voce('misura', 'tutto')], ...(this.metro.modo ? [['Togli punto', () => this.voce('misura', 'annulla')]] : []), ['Fine misure', () => this.voce('misura', 'via')]]
    if (this.immersa) return [...(this.spazi.piani.length > 1 ? [['Sali', () => this.sali(1)], ['Scendi', () => this.sali(-1)]] : []), smonta, ...(this.codice ? [codice] : []), ['Esci', () => this.esci()]]
    return [...(this.strato ? [[() => STRATI[dopoStrato(this.strato)], () => this.voce('strato', dopoStrato(this.strato))]] : []), smonta, ['Ricostruisci', () => this.costruisci()], ...(this.siEntra ? [['Entra', () => this.entra()]] : []), ...(this.codice ? [['Percorso', () => this.voce('percorso', true)], codice] : []), ...(this.parti.length && !this.metro.perche ? [['Misura', () => this.voce('misura', 'distanza')]] : []), ['Azzera', () => this.reset()]]
  }

  constructor(dati, { renderer, scheda, filo, media, fasi, misure, dillo, url, stile = 'classico', chiaro = false }) {
    if (dati.veri) stile = 'classico' // questa scena mostra le texture, qualunque sia lo stile della presentazione
    Object.assign(this, { dati, renderer, scheda, filo, url, stile, chiaro })
    this.luce = stile === 'classico' ? null : comuni(chiaro); this.sguardoTesta = { destra: 0, su: 0 }
    this.pianta = dati.tipo === 'pianta'; this.siEntra = !this.pianta && dati.entra !== false; this.elencoFasi = fasi
    if (this.pianta) { this.giro = 0.35; this.piega = 0.95 }
    this.visore = new Visore(media, url, { sinistra: dati.posto === 'destra', dillo }); this.taglio = nuovoTaglio()
    this.scena = new THREE.Scene()
    this.camera = new THREE.PerspectiveCamera(FOV, 1, 0.1, 100)
    this.camera.position.z = DIST
    this.perno = new THREE.Group(); this.corpo = new THREE.Group()
    this.perno.add(this.corpo); this.scena.add(this.perno)
    const sole = new THREE.DirectionalLight(0xffe2b8, 3.2); sole.position.set(4, 7, 6)
    sole.castShadow = true; sole.shadow.mapSize.set(2048, 2048); sole.shadow.normalBias = 0.03
    Object.assign(sole.shadow.camera, { left: -5, right: 5, top: 5, bottom: -5, near: 0.5, far: 25 })
    this.sole = sole
    const fianco = new THREE.DirectionalLight(0x8fc7e0, 1.3); fianco.position.set(-6, 2, -3)
    this.scena.add(sole, fianco, new THREE.HemisphereLight(0xdfeaf0, 0x5a4a38, 1.5))
    this.scheda.classList.toggle('a-sinistra', dati.posto === 'destra')
    this.metro = new Metro(this, misure)
    this.raggio = new THREE.Raycaster(); this.calmo = matchMedia('(prefers-reduced-motion: reduce)').matches
  }

  async pronta() {
    const base = this.dati.progetto
    if (!base) throw new Error('Questa scena non ha ancora un modello: aggiungilo dal costruttore.')
    if (this.pianta) await this.#piante(base)
    else {
    const r = await fetch(this.url(`${base}/em.json`))
    const em = unitaDellaScena(r.ok ? await r.json() : null, this.dati), loader = new GLTFLoader()
    const caricati = await Promise.allSettled(em.unita.map(u => loader.loadAsync(this.url(`${base}/EM/proxies/${u.nome}.glb`))))
    this.codice = em.codice ?? null; this.rete = this.codice?.rete ? em.legami : null; if (this.rete) { this.giro = 0.3; this.piega = 0.12 } if (this.codice) { this.fili = new Fili(); this.corpo.add(this.fili.gruppo) }
    this.mancanti = em.unita.filter((_, i) => caricati[i].status === 'rejected').map(u => u.nome)
    em.unita.forEach((u, i) => { if (caricati[i].status === 'fulfilled') this.#parte(u, caricati[i].value.scene) })
    }
    if (!this.parti.length) throw new Error('Nessuna parte del modello si è caricata.')

    const tutto = new THREE.Box3(); this.parti.forEach(p => tutto.union(p.scatola))
    this.mezzo = tutto.getCenter(v3()); this.misura = tutto.getSize(v3())
    this.largo = Math.max(this.misura.x, this.misura.z); this.grande = this.pianta ? this.largo * 0.5 : this.misura.y
    // un complesso largo e basso si inquadra per intero e un po' dall'alto
    this.basso = !this.pianta && !this.codice && this.largo > this.misura.y * 1.8; if (this.basso) this.piega = 0.5
    this.fasi = [...new Map(this.parti.filter(p => p.unita.fase).map(p => [p.unita.fase.id ?? p.unita.fase.nome, p.unita.fase])).values()].sort((a, b) => (a.ordine ?? a.inizio) - (b.ordine ?? b.inizio))
    for (const p of this.parti) p.unita.media = this.dati.media?.[p.unita.nome] ?? []
    if (this.luce) {
      this.luce.uMisura.value = this.grande; this.luce.uMezzo.value.copy(this.mezzo)
      for (const p of this.parti) for (const l of p.luminosi) { l.uBase.value = p.scatola.min.y - this.mezzo.y; l.uAlto.value = Math.max(1e-6, p.scatola.max.y - p.scatola.min.y) }
      this.pedana = pedana(this.stile, this.luce, Math.max(this.misura.x, this.misura.z) * 0.68); this.perno.add(this.pedana)
    }
    if (!this.pianta && haStrati(this.dati, this.parti.map(p => p.unita))) this.strato = 'insieme'
    const passi = this.pianta ? null : this.strato ? smontaSopra(this.parti, this.grande * 0.25) : smontaPerPeriodo(this.parti)
    for (const p of this.parti) p.passo = passi ? v3().fromArray(passi.get(p.id)) : v3().set(0, Math.max(0, this.fasi.indexOf(p.unita.fase)) * this.largo * Math.min(0.3, 1.1 / Math.max(1, this.fasi.length - 1)), 0)
    this.salto = Math.max(...this.parti.map(p => p.passo.y))
    this.sporge = Math.max(...this.parti.map(p => Math.max(Math.abs(p.passo.x), Math.abs(p.passo.z))))
    if (this.pianta) this.#legenda()
  }

  // le US della pianta: poligoni con un po' di spessore, oppure un'immagine intera per ogni fase
  async #piante(base) {
    const r = await fetch(this.url(`${base}/pianta.json`)); if (!r.ok) throw new Error('La pianta di questa scena non si trova: aggiungila di nuovo dal costruttore.')
    const dati = await r.json(), unita = unitaDellaPianta(dati, this.dati), punti = unita.flatMap(u => (u.poligoni ?? []).flatMap(a => a[0]))
    const raggio = punti.reduce((m, c) => Math.max(m, Math.abs(c[0]), Math.abs(c[1])), 0) || 1, spesso = raggio * 0.018
    const area = u => (u.poligoni ?? []).reduce((s, [a]) => s + Math.abs(a.reduce((t, c, i) => { const d = a[(i + 1) % a.length]; return t + c[0] * d[1] - d[0] * c[1] }, 0)) / 2, 0)
    const ordine = [...unita].sort((a, b) => (a.fase?.ordine ?? 0) - (b.fase?.ordine ?? 0) || area(b) - area(a)) // le più piccole sopra: una fossa non sparisce sotto il suo strato
    const esiti = await Promise.allSettled(ordine.map(async (u, i) => {
      const alto = spesso * (1 + (2.2 * i) / ordine.length)
      if (u.immagine) {
        const t = await new THREE.TextureLoader().loadAsync(this.url(u.immagine)); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8
        const k = 2 / Math.max(t.image.width, t.image.height), g = new THREE.BoxGeometry(t.image.width * k, 0.012, t.image.height * k)
        return new THREE.Mesh(g, new THREE.MeshStandardMaterial({ map: t, roughness: 0.9 }))
      }
      const forme = u.poligoni.map(([fuori, ...buchi]) => { const v = a => a.map(c => new THREE.Vector2(c[0], c[1])), f = new THREE.Shape(v(fuori)); f.holes = buchi.map(b => new THREE.Path(v(b))); return f })
      const g = new THREE.ExtrudeGeometry(forme, { depth: alto, bevelEnabled: false }); g.rotateX(-Math.PI / 2)
      return new THREE.Mesh(g, new THREE.MeshStandardMaterial({ color: u.fase?.colore ?? '#b8a88c', roughness: 0.85 }))
    }))
    this.mancanti = ordine.filter((_, i) => esiti[i].status === 'rejected').map(u => u.sigla)
    ordine.forEach((u, i) => { if (esiti[i].status === 'fulfilled') { const g = new THREE.Group(); g.add(esiti[i].value); this.#parte(u, g) } })
  }

  #legenda() { // le fasi si scelgono indicandole
    const voce = (testo, f, colore) => { const b = document.createElement('button'); b.textContent = testo; b.dataset.hit = 'comando'; b.fase = f; if (colore) b.style.setProperty('--colore', colore); b.addEventListener('click', () => { this.voce('fase', f); b.blur() }); return b }
    this.elencoFasi.replaceChildren(...[...this.fasi].reverse().map(f => voce(f.nome, this.fasi.indexOf(f), f.colore)), voce('Tutte le fasi', null))
    this.elencoFasi.classList.toggle('a-destra', this.dati.posto === 'destra'); this.elencoFasi.hidden = this.fasi.length < 2; this.#segnaFase(null)
  }
  #segnaFase(i) { this.faseVista = i; if (this.pianta) for (const b of this.elencoFasi.children) b.setAttribute('aria-pressed', String(b.fase === i)) }

  #parte(unita, oggetto) {
    const gruppo = new THREE.Group(); gruppo.add(oggetto); this.corpo.add(gruppo)
    const scatola = new THREE.Box3().setFromObject(oggetto), mat = [], bordi = [], luminosi = []
    oggetto.updateMatrixWorld(true)
    const maglie = []
    oggetto.traverse(o => { if (o.isMesh) maglie.push(o) })
    for (const o of maglie) {
      if (this.luce) {
        const { m, fondo, parte } = materiali(o, { stile: this.stile, uniformi: { ...this.luce, ...this.taglio }, unita, colore: (this.pianta || unita.codice) && !o.material.map ? unita.fase?.colore : null, locale: o.matrixWorld.clone() })
        o.material = m; o.renderOrder = 2; luminosi.push(parte)
        const sotto = new THREE.Mesh(o.geometry, fondo); sotto.renderOrder = 1; sotto.raycast = () => {}; o.add(sotto)
        this.#linee(o, bordi, coloreLinee(this.stile, this.chiaro)); continue
      }
      o.castShadow = !unita.ipotesi || !!this.dati.veri; o.receiveShadow = true
      o.material = tagliabile(o.material.clone(), this.taglio)
      // senza colori né texture il proxy prende il colore della sua fase
      if (!o.geometry.attributes.color && !o.material.map && unita.fase?.colore) o.material.color.set(unita.fase.colore)
      if (unita.ipotesi && !this.dati.veri) Object.assign(o.material, { transparent: true, opacity: 0.5, depthWrite: false })
      else if (unita.velo) Object.assign(o.material, { transparent: true, opacity: 0.1, depthWrite: false })
      mat.push(o.material)
      this.#linee(o, bordi, unita.ipotesi ? 0x7cc4e8 : 0xffd9a0)
    }
    const targhe = (unita.targhe ?? []).map(t => targa(t, unita.sigla, unita.fase?.colore ?? '#fff')); for (const t of targhe) { tagliabile(t.material, this.taglio); gruppo.add(t) }
    this.parti.push({ targhe, ancora: unita.ancora ?? scatola.getCenter(v3()).toArray(), id: unita.id, unita, gruppo, scatola, materiali: mat, bordi, luminosi, maglie, base: scatola.min.y,
      centro: scatola.getCenter(v3()).toArray(), mano: v3(), posto: v3(), presenza: 1, presenzaA: 1, luce: 0 })
  }

  #linee(o, bordi, colore) {
    if ((o.geometry.index?.count ?? o.geometry.attributes.position.count) / 3 >= 60000) return
    const linee = new THREE.LineSegments(new THREE.EdgesGeometry(o.geometry, 30), tagliabile(new THREE.LineBasicMaterial({ color: colore, transparent: true, opacity: 0, depthWrite: false }), this.taglio))
    linee.raycast = () => {}; linee.renderOrder = 3
    o.add(linee); bordi.push(linee.material)
  }

  get occupata() { return this.visore.grande } // col riquadro piccolo si continua a lavorare sul modello

  // --- interazione: i puntatori arrivano già liberi dai comandi a schermo

  #ndc(p) { return new THREE.Vector2((p.x / innerWidth) * 2 - 1, 1 - (p.y / innerHeight) * 2) }

  // Prima il pezzo esattamente sotto il cursore; la mano però trema, e allora vale il più vicino.
  #sotto(p, raggio) {
    const visibili = this.parti.filter(q => q.presenza > 0.6)
    this.raggio.setFromCamera(this.#ndc(p), this.camera)
    const t = this.raggio.intersectObjects(visibili.flatMap(q => q.maglie), false).find(h => !tagliato(this.taglio, h.point))
    if (t) return { parte: visibili.find(q => q.maglie.includes(t.object)), punto: t.point, colpo: t }
    if (!p.mano || this.immersa) return null // da dentro ogni pezzo riempie lo schermo: il più vicino non vuol dire niente
    let meglio = null, min = raggio
    for (const q of visibili) {
      const r = this.#riquadro(q)
      let d = Math.hypot(Math.max(r.x0 - p.x, 0, p.x - r.x1), Math.max(r.y0 - p.y, 0, p.y - r.y1))
      d += Math.hypot((r.x0 + r.x1) / 2 - p.x, (r.y0 + r.y1) / 2 - p.y) * 0.05 // a parità, il centro più vicino
      if (q === this.attiva) d -= 8 // chi è già scelto non sfarfalla col vicino
      if (d < min) { min = d; meglio = q }
    }
    return meglio && { parte: meglio, punto: meglio.gruppo.localToWorld(v3().fromArray(meglio.centro)) }
  }

  #riquadro(q) { // ingombro del pezzo sullo schermo
    const { min, max } = q.scatola, r = { x0: Infinity, x1: -Infinity, y0: Infinity, y1: -Infinity }
    for (let i = 0; i < 8; i++) {
      const c = q.gruppo.localToWorld(v3().set(i & 1 ? max.x : min.x, i & 2 ? max.y : min.y, i & 4 ? max.z : min.z)).project(this.camera)
      const x = ((c.x + 1) / 2) * innerWidth, y = ((1 - c.y) / 2) * innerHeight
      r.x0 = Math.min(r.x0, x); r.x1 = Math.max(r.x1, x); r.y0 = Math.min(r.y0, y); r.y1 = Math.max(r.y1, y)
    }
    return r
  }

  // --- due mani: zoom ed esplosione (vedi DueMani in gesti.js)

  get gesto() { return { apertura: this.apertoA, zoom: this.sulVisore ? this.visore.larga * 3.75 : this.zoom } }
  // due pizzichi sopra il riquadro ingrandiscono l'allegato, altrove il modello
  dueMani(g, mani = []) {
    if (g.modo === 'zoom') this.zoomando ??= this.sulVisore ? 'visore' : 'modello'
    if (this.zoomando === 'visore' && this.visore.aperto) { if (g.zoom !== undefined) this.visore.scala(g.zoom / 3.75); if (g.fine) this.zoomando = null; return }
    if (g.fine) this.zoomando = null
    if (this.visore.grande) return
    if (g.modo === 'zoom' || g.modo === 'esplodi') { this.presa = { tipo: 'attesa' }; this.coda = null }
    if (g.zoom !== undefined) this.zoom = g.zoom
    if (g.dx !== undefined && !this.immersa) this.#sposta(g.dx, g.dy)
    if (g.apertura !== undefined) {
      this.coda = null; this.#apri(g.apertura)
      if (g.fine && !g.apertura) this.parti.forEach(p => p.mano.set(0, 0, 0))
    }
    this.guidata = g.modo === 'esplodi'
  }

  // --- una mano (vedi UnaMano in gesti.js)
  unaMano(g) {
    if (this.visore.grande) return
    const modo = g.modo ?? g.era
    if (this.immersa) return this.#manoDentro(g, modo)
    if (modo === 'torci') this.#torci(g.angolo)
    else if (modo === 'tieni') this.#segui(g)
  }
  #sposta(dx, dy) { // un pixel della mano è un pixel del modello; il centro non esce mai dallo schermo
    const base = SCHERMO[this.dati.posto] ?? 0.5
    this.posto.x = THREE.MathUtils.clamp(this.posto.x + dx / innerWidth, 0.1 - base, 0.9 - base)
    this.posto.y = THREE.MathUtils.clamp(this.posto.y + dy / innerHeight, -0.4, 0.4)
  }
  #manoDentro(g, modo) {
    if (modo === 'sposta') this.#cammina((g.dx / innerHeight) * 1.6, (-g.dy / innerHeight) * 1.6)
    else if (modo === 'torci') this.#torci(g.angolo)
    else if (modo === 'tieni') this.#segui(g)
    if (g.azione) this.sali(g.azione === 'alto' ? 1 : -1)
  }
  #torci(angolo = 0) { this.rotazione = 0; this.dolce = 0; this.giro += angolo } // il modello segue il polso, grado per grado
  #segui({ giro = 0, piega = 0 }) { this.#torci(giro); this.#inclina(this.piega + piega) } // il pugno tiene il modello
  #gira(dx, dy) { this.giro += dx * 0.008; this.#inclina(this.piega + dy * 0.004) }
  #inclina(v) { const [a, b] = this.immersa ? [-0.05, 0.9] : this.pianta ? [-0.2, Math.PI / 2] : [-1.1, 1.1]; this.piega = THREE.MathUtils.clamp(v, a, b) }
  #apri(v) { // una pianta si legge dall'alto; smontata, si guarda di sbieco
    if (this.pianta && (v > 0.5) !== (this.apertoA > 0.5)) { this.#inclina(v > 0.5 ? 0.42 : 0.95); this.dolce = performance.now() + 1500 }
    this.apertoA = v
  }

  // --- dentro il modello

  get dentro() { return this.immersa || this.k > 0 }
  get statura() { // il modello è in metri; se così verrebbe assurdo, si va in proporzione
    const h = (+this.dati.statura || 1.7) / (+this.dati.metri || 1), y = this.misura.y; return y < h * 0.4 || y > h * 120 ? Math.max(y, this.largo * 0.2) / 8 : h
  }
  get luogo() {
    if (!this.immersa) return ''
    if (this.codice) return this.parti[this.dove?.chi]?.unita.fase?.nome ?? ''
    return this.spazi.tipo === 'interno' ? nomePiano(this.livello) : this.spazi.tipo === 'sezione' && this.spazi.piani.length > 1 ? `Livello ${this.livello + 1}` : ''
  }

  entra() {
    this.#finePercorso()
    if (!this.siEntra) return 'In questa scena non si entra'
    if (this.immersa || !this.misura) return
    if (!this.spazi) this.#trovaSpazi()
    this.prima = { giro: this.giro, piega: this.piega, zoom: this.zoom, posto: this.posto }
    if (!this.figura) { this.figura = new Figura(this.stile, this.chiaro); this.scena.add(this.figura.gruppo); this.corpo.add(this.figura.terra) }
    this.coda = null; this.parti.forEach(p => { p.presenzaA = 1 })
    Object.assign(this, { immersa: true, livello: 0, dove: this.spazi.entra(0), zoom: 1, piega: 0.2, posto: { x: 0, y: 0 }, attiva: null, rotazione: 0, dolce: performance.now() + 2600, presa: null })
    if (this.k === 0) { this.vivo = { ...this.dove }; this.fuoco = null; this.quota = v3() }
  }
  esci() {
    if (!this.immersa) return
    this.immersa = false; this.zoomDentro = this.zoom; Object.assign(this, this.prima, { attiva: null, rotazione: 0, dolce: performance.now() + 2600, presa: null })
  }
  sali(d) { return this.piano(this.livello + d) }
  piano(i) {
    if (!this.immersa) return 'Prima entra nel modello'
    if (i < 0) return 'Sei al piano più basso'
    if (i >= this.spazi.piani.length) return 'Sei al piano più alto'
    this.livello = i; this.dove = this.spazi.entra(i, this.dove); this.attiva = null
  }
  #trovaSpazi() {
    const { min, max } = this.parti.reduce((b, p) => b.union(p.scatola), new THREE.Box3()), s = new Spazi(min.toArray(), max.toArray(), this.statura)
    this.parti.forEach((p, chi) => { const t = this.triangoli(p); for (let i = 0; i < t.length; i += 9) s.triangolo([t[i], t[i + 1], t[i + 2]], [t[i + 3], t[i + 4], t[i + 5]], [t[i + 6], t[i + 7], t[i + 8]], chi) })
    this.spazi = s.calcola()
  }
  triangoli(p) { // le facce del pezzo al suo posto nel modello montato: nove numeri ciascuna
    this.scena.updateMatrixWorld(true)
    const m = new THREE.Matrix4(), v = v3(), quanti = o => Math.floor((o.geometry.index?.count ?? o.geometry.attributes.position.count) / 3) * 3, t = new Float64Array(p.maglie.reduce((s, o) => s + quanti(o), 0) * 3); let k = 0
    for (const o of p.maglie) {
      m.copy(p.gruppo.matrixWorld).invert().multiply(o.matrixWorld); const pos = o.geometry.attributes.position, idx = o.geometry.index
      for (let i = 0, n = quanti(o); i < n; i++, k += 3) v.fromBufferAttribute(pos, idx ? idx.getX(i) : i).applyMatrix4(m).toArray(t, k)
    }
    return t
  }
  // destra e avanti come li vede chi guarda, in altezze di schermo
  #cammina(destra, avanti) { const u = ALTO / this.scalaV; this.#passo(destra * u, avanti * u) }
  #passo(destra, avanti) { const c = Math.cos(this.giro), s = Math.sin(this.giro); this.dove = this.spazi.cammina(this.dove, destra * c + avanti * s, destra * s - avanti * c) }

  // evidenziare e mostrare la scheda sono due cose: la scheda resta finché non si evidenzia un altro pezzo
  #scegli(parte, info) { this.attiva = parte; if (info) this.info = parte; else if (this.info !== parte) this.info = null }

  puntatori(lista, ora) {
    if (this.visore.grande) { if (this.presa) this.#lascia(); return }
    if (this.metro.modo) return this.#misura(lista, ora)
    const strette = lista.filter(p => p.pizzico)
    const p = strette[0]
    if (p && !this.presa) {
      // chiudendo la mano il dito scende: vale il pezzo indicato più a lungo nell'ultimo mezzo secondo
      const visti = p.mano && !p.soloPezzi ? this.visti.filter(v => ora - v.quando < 600 && Math.hypot(p.x - v.x, p.y - v.y) < 320) : [], volte = q => visti.filter(v => v.parte === q).length
      const mirato = visti.reduce((m, v) => (!m || volte(v.parte) >= volte(m.parte) ? v : m), null); this.visti = []
      const t = mirato ? { parte: mirato.parte, punto: mirato.punto } : p.soloPezzi ? null : this.#sotto(p, 35) // un pugno arrivato già chiuso tiene il modello intero
      const daMouse = this.immersa && !p.mano // col mouse, da dentro, trascinare serve a guardarsi intorno
      this.presa = { tipo: daMouse ? 'gira' : t ? 'pezzo' : p.mano && !p.testa ? 'vuoto' : 'gira', id: p.id, x: p.x, y: p.y, x0: p.x, y0: p.y, corsa: 0, soglia: p.mano ? 24 : 8, ...t }
      if (t) {
        this.#scegli(t.parte, !p.mano)
        this.presa.piano = new THREE.Plane().setFromNormalAndCoplanarPoint(new THREE.Vector3(0, 0, 1), t.punto)
        this.raggio.setFromCamera(this.#ndc(p), this.camera); this.presa.da = this.raggio.ray.intersectPlane(this.presa.piano, v3()) ?? t.punto.clone() // il pezzo segue la mano da dov'è, senza saltarle addosso
        this.presa.inizio = t.parte.mano.clone()
      }
    } else if (p && this.presa) {
      const g = this.presa
      if (g.id !== p.id) { if (g.tipo !== 'attesa') this.#lascia(); return }
      g.corsa = Math.max(g.corsa, Math.hypot(p.x - g.x0, p.y - g.y0))
      if (g.tipo === 'gira') {
        this.#gira(p.x - g.x, p.y - g.y)
      } else if (g.tipo === 'pezzo' && g.corsa > g.soglia) {
        this.raggio.setFromCamera(this.#ndc(p), this.camera)
        const q = this.raggio.ray.intersectPlane(g.piano, v3())
        if (q) g.parte.mano.copy(g.inizio).add(this.corpo.worldToLocal(q).sub(this.corpo.worldToLocal(g.da.clone())))
      }
      g.x = p.x; g.y = p.y
    } else if (!p && this.presa) this.#lascia()

    if (this.presa) return
    // indicare: serve restare un attimo, così un gesto di passaggio non apre schede
    let trovata = null, info = false
    for (const q of lista) { const t = this.#sotto(q, 60); if (t) { trovata = t.parte; info = (!q.mano && !this.immersa) || q.testa || q.info; this.mira = { punto: t.punto, px: q.mano ? { x: q.x, y: q.y } : null, quando: ora }; if (q.mano) this.visti = [...this.visti.filter(v => ora - v.quando < 700), { parte: t.parte, punto: t.punto, x: q.x, y: q.y, quando: ora }]; break } }
    if (trovata !== this.sguardo || info !== this.conInfo) { this.sguardo = trovata; this.conInfo = info; this.da = ora; this.guardata = false }
    // due dita mostrano la scheda; rifacendo il gesto sullo stesso pezzo, o nel vuoto, si chiude
    const due = lista.some(q => q.info), nuovo = due && ora - (this.dueDita ?? -1e9) > 600; if (due) this.dueDita = ora
    if (nuovo) this.chiude = !!this.info
    if (due && this.chiude && this.info && (!trovata || trovata === this.info)) { if (ora - this.da > (trovata ? 150 : 400)) { this.info = null; this.guardata = true; this.chiude = false } return }
    if (trovata && !this.guardata && ora - this.da > (this.mostrata?.unita.media.length ? 350 : 100)) { this.#scegli(trovata, info); this.guardata = true } // una volta sola: un dito fermo non annulla ciò che si chiede a voce
  }

  // si segna un punto col clic, col pizzico o tenendo fermo il dito; col mouse trascinare gira ancora il modello
  #misura(lista, ora) {
    const p = lista.find(q => q.pizzico), g = this.presa
    if (p && !g) this.presa = { tipo: p.mano ? 'attesa' : 'gira', id: p.id, x: p.x, y: p.y, x0: p.x, y0: p.y, corsa: 0, segna: this.metro.qui }
    else if (p) {
      g.corsa = Math.max(g.corsa, Math.hypot(p.x - g.x0, p.y - g.y0)); if (g.tipo === 'gira' && g.corsa > 6) this.#gira(p.x - g.x, p.y - g.y); g.x = p.x; g.y = p.y
    } else if (g) { this.presa = null; if (g.segna && g.corsa < (g.tipo === 'gira' ? 6 : 40)) this.metro.segna(g.segna) }
    if (this.presa) return
    const q = lista[0], t = q && this.#sotto(q, 0), c = t?.colpo
    if (t) this.attiva = t.parte
    this.metro.passa(q, c && { parte: t.parte, punto: t.punto, faccia: c.face && [c.face.a, c.face.b, c.face.c].map(i => t.parte.gruppo.worldToLocal(c.object.localToWorld(v3().fromBufferAttribute(c.object.geometry.attributes.position, i)))) }, ora)
  }

  #lascia() {
    const g = this.presa; this.presa = null
    if ((g.tipo === 'gira' || g.tipo === 'vuoto') && g.corsa < 6 && !g.parte) this.attiva = null
    if (g.tipo === 'pezzo' && g.parte.mano.length() < this.grande * 0.09) g.parte.mano.set(0, 0, 0) // vicino al suo posto: si riaggancia
  }

  rotella(d) { this.zoom = THREE.MathUtils.clamp(this.zoom * Math.exp(-d * 0.001), 0.4, 3) }

  // --- comandi

  alterna() { this.#apri(this.apertoA > 0.5 ? 0 : 1); if (!this.apertoA) this.parti.forEach(p => p.mano.set(0, 0, 0)) }
  get situazione() { return `${this.visore.stato} ${this.passo !== null} ${this.conCodice} ${this.metro.attivo} ${this.metro.modo}` }
  avanti() { if (this.passo !== null) { this.#passo_(this.passo + 1); return true } if (this.immersa) { this.esci(); return true } if (this.apertoA) return false; this.#apri(1); return true }
  fotografa(usa) { // per Jarvis: l'immagine esce prima del prossimo fotogramma, senza la figura di chi presenta
    const via = this.figura ? [this.figura.gruppo, this.figura.terra].filter(o => o.visible) : []; via.forEach(o => { o.visible = false })
    this.renderer.render(this.scena, this.camera); usa(this.renderer.domElement); via.forEach(o => { o.visible = true })
  }
  // --- voce
  get nomi() { return { misure: this.metro.perche ? null : { attive: this.metro.attivo, modo: this.metro.modo }, codice: this.codice ? { mostrato: this.conCodice, passo: this.passo !== null } : null, unita: this.parti.map(p => p.unita), fasi: this.fasi.map(f => f.nome), strati: !!this.strato, entra: this.siEntra, media: this.parti.some(p => p.unita.media.length), visore: this.visore.aperto ? { tipo: this.visore.tipo, pagine: this.visore.doc?.pagine ?? 0 } : null, segnalibri: this.segnalibri, dentro: this.immersa, piani: this.immersa && this.spazi.tipo === 'interno' ? this.spazi.piani.map((_, i) => nomePiano(i)) : [] } }
  get segnalibri() { return this.parti.flatMap((p, a) => p.unita.media.flatMap((m, b) => (m.segnalibri ?? []).filter(s => s.titolo).map(s => ({ titolo: s.titolo, dove: [a, b, s] })))) }
  guardaMani(mani) { const [a, b] = mani; this.sulVisore = this.visore.aperto && !!b && (this.visore.grande || this.visore.contiene((a.px + b.px) / 2, (a.py + b.py) / 2)) }
  indica(el, ms) { this.visore.indica(el, ms) }
  #media(v) {
    const u = (this.info ?? this.attiva)?.unita, q = this.visore
    if (v === null) return q.chiudi()
    if (v === '+1' || v === '-1') { if (!q.aperto) return 'Prima apri un allegato'; q.scorri(+v); return }
    if (!u) return 'Indica prima un pezzo'
    const i = typeof v === 'string' ? u.media.findIndex(m => genere(m) === v) : v
    if (!u.media[i]) return `${u.sigla} non ha ${{ foto: 'foto', video: 'video', pdf: 'documenti' }[v] ?? 'allegati'}`
    q.apri(u.media, i, u.sigla)
  }
  voce(nome, v) {
    const p = this.attiva, serve = 'Indica prima un pezzo'
    if (nome === 'misura') return this.prendi(v)
    if (nome === 'entra') return v ? this.entra() : this.esci()
    if (nome === 'codice') return this.#codice(v)
    if (nome === 'percorso') return v ? this.#passo_(0) : void this.#finePercorso()
    if (nome === 'passo') return this.passo === null ? this.#passo_(0) : this.#passo_(this.passo + v)
    if (['smonta', 'costruisci', 'fase', 'isola', 'entra'].includes(nome)) this.#finePercorso()
    if (nome === 'media') return this.#media(v)
    if (nome === 'video') { if (v === 'capo') return this.visore.daCapo(); return this.visore.video ? this.visore.pausa(v === 'pausa') : v === 'pausa' ? 'Nessun video aperto' : this.#media('video') }
    if (nome === 'pagina') return this.visore.pagina(v)
    if (nome === 'capoverso') return this.visore.capoverso(v)
    if (nome === 'riquadro') return this.visore.ingrandisci(v)
    if (nome === 'leggi') return this.visore.leggi(v)
    if (nome === 'segnalibro') { const [a, b, s] = v, u = this.parti[a].unita, q = this.visore; return (q.media === u.media && q.i === b ? Promise.resolve() : Promise.resolve(q.apri(u.media, b, u.sigla))).then(() => q.segnalibro(s)) }
    if (nome === 'cammina') return void (this.immersa && this.#passo(v[0] * this.statura * 0.7, v[1] * this.statura * 0.7))
    if (nome === 'sali') return this.sali(v)
    if (nome === 'piano') return this.piano(v)
    if (nome === 'volta') { this.rotazione = 0; this.giro += v; this.dolce = performance.now() + 1500; return }
    if (nome === 'chiedi') { const q = p ?? (this.immersa ? this.parti[this.dove.chi] : null); if (!q) return serve; this.attiva = this.info = q; return }
    if (nome === 'fase') { this.coda = null; this.attiva = null; this.parti.forEach(q => { q.presenzaA = v === null || q.unita.fase === this.fasi[v] ? 1 : 0 }); this.#segnaFase(v); return }
    if (nome === 'scheda' && v === null && this.visore.aperto) return this.visore.chiudi()
    if (nome === 'strato') { if (this.strato) this.#strato(v); return }
    if (this.strato && (nome === 'mostra' || (nome === 'smonta' && !v))) this.strato = 'insieme'
    if (nome === 'smonta') { this.coda = null; this.#apri(v); if (!v) this.parti.forEach(q => q.mano.set(0, 0, 0)); if (!v) this.parti.forEach(q => { q.presenzaA = 1 }) }
    else if (nome === 'costruisci') this.costruisci()
    else if (nome === 'azzera') { this.dolce = performance.now() + 1500; this.reset() }
    else if (nome === 'ruota') this.rotazione = v
    else if (nome === 'grandezza') this.zoom = THREE.MathUtils.clamp(this.zoom * 1.4 ** v, 0.4, 3)
    else if (nome === 'vista') {
      const [g, i] = { alto: [this.giro, this.pianta ? Math.PI / 2 : 1.1], basso: [this.giro, -0.5], fronte: [0, 0.08], lato: [-Math.PI / 2, 0.08], retro: [Math.PI, 0.08] }[v], intero = Math.PI * 2
      this.rotazione = 0; this.#inclina(i); this.giro = g + Math.round((this.giro - g) / intero) * intero; this.dolce = performance.now() + 1500
    } else if (nome === 'isola') { if (!p) return serve; this.coda = null; this.parti.forEach(q => { q.presenzaA = +(q === p) }) }
    else if (nome === 'togli') { if (!p) return serve; this.coda = null; p.presenzaA = 0; this.attiva = null }
    else if (nome === 'mostra') { this.coda = null; this.#segnaFase(null); this.parti.forEach(q => { q.presenzaA = 1 }) }
    else if (nome === 'scheda') { this.attiva = this.info = v === null ? null : this.parti[v]; if (this.attiva) this.attiva.presenzaA = 1 }
  }

  #strato(v) {
    this.coda = null; this.strato = v; this.attiva = this.info = null
    this.parti.forEach(p => { p.presenzaA = +siVede(v, p.unita); p.cala = false })
  }

  // quale: una misura del pezzo indicato, 'modello', oppure i punti: distanza, traccia, segna, chiudi, annulla, via
  prendi(quale, parte = this.info ?? this.attiva) {
    const m = this.metro
    if (quale === 'via') return m.via()
    if (quale === 'segna') return m.segna()
    if (quale === 'chiudi') return m.chiudiArea()
    if (quale === 'annulla') return m.annulla()
    if (this.passo !== null) this.#finePercorso()
    if (quale === 'distanza' || quale === 'traccia') { this.rotazione = 0; this.info = null; return m.comincia(quale) }
    if (quale === 'modello') { this.#apri(0); this.parti.forEach(p => p.mano.set(0, 0, 0)); return m.misura(null) }
    if (!parte) return m.perche || 'Indica prima un pezzo'
    parte.presenzaA = 1; this.attiva = parte; this.info = null; return m.misura(parte, quale)
  }

  reset() {
    this.metro.via()
    this.#finePercorso()
    this.visore.chiudi(); this.#segnaFase(null); if (this.strato) this.strato = 'insieme'
    if (this.immersa) { Object.assign(this, { zoom: 1, piega: 0.2, rotazione: 0, apertoA: 0, attiva: null, coda: null, dove: this.spazi.entra(this.livello) }); this.parti.forEach(p => { p.mano.set(0, 0, 0); p.presenzaA = 1 }); return }
    this.posto = { x: 0, y: 0 }; this.rotazione = 0; this.apertoA = 0; this.giro = this.pianta ? 0.35 : 0.6; this.piega = this.pianta ? 0.95 : this.basso ? 0.5 : 0.2; this.zoom = 1; this.attiva = null; this.coda = null; this.parti.forEach(p => { p.mano.set(0, 0, 0); p.presenzaA = 1 })
  }
  costruisci() {
    this.#finePercorso()
    this.#apri(0); this.attiva = null; this.#segnaFase(null)
    if (this.strato) this.strato = 'insieme'
    const nuovi = this.strato ? this.parti.filter(p => p.unita.ipotesi) : this.parti // sui resti veri, che restano al loro posto
    this.parti.forEach(p => { p.mano.set(0, 0, 0); p.presenzaA = 1 }); nuovi.forEach(p => { p.presenza = p.presenzaA = 0; p.cala = true })
    this.ritmo = this.strato ? Math.min(1100, 24000 / nuovi.length) : 1100
    this.coda = this.pianta ? this.fasi.map(f => this.parti.filter(p => p.unita.fase === f)) : ordineCostruzione(nuovi).map(p => [p]); this.prossima = 0 // le piante crescono una fase alla volta
  }

  // --- disegno

  aggiorna(ora, dt) {
    if (!this.misura) return
    const verso = (a, b, v) => a + (b - a) * (1 - Math.exp(-v * dt))
    if (this.coda && ora > this.prossima) {
      const p = this.coda.shift()
      if (p) { p.forEach(q => { q.presenzaA = 1 }); if (p.length === 1 && this.ritmo > 600) this.attiva = this.info = p[0]; this.prossima = ora + (this.pianta ? 1600 : this.ritmo) } else this.coda = null
    }
    this.entrata = verso(this.entrata, 1, 4); this.aperto = verso(this.aperto, this.apertoA, this.guidata ? 14 : 5)
    this.k = THREE.MathUtils.clamp(this.k + (this.immersa ? dt : -dt) / (this.calmo ? 0.4 : 2.4), 0, 1)
    const e = this.k * this.k * (3 - 2 * this.k), mescola = THREE.MathUtils.lerp
    this.camera.fov = mescola(FOV, FOV_DENTRO, e); this.camera.position.z = ALTO / 2 / Math.tan((this.camera.fov * Math.PI) / 360) // entrando la prospettiva si allarga
    this.camera.aspect = innerWidth / innerHeight; this.camera.updateProjectionMatrix()
    const alto = this.misura.y + this.salto * this.aperto, vista = this.pianta ? Math.max(this.largo * 0.92, this.largo * 0.62 + this.salto * this.aperto) : this.strato ? Math.max(alto, this.largo * 0.8 + this.salto * this.aperto * 1.1) : this.basso ? Math.max(alto, this.largo * 0.72) : alto
    const dentro = inquadra((ALTO * (0.64 + 0.14 * this.aperto)) / vista, this.largo + 2 * this.sporge * this.aperto, SCHERMO[this.dati.posto] ?? 0.5, ALTO * this.camera.aspect)
    const fuori = dentro.scala * (this.immersa ? this.prima.zoom : this.zoom) * (0.7 + 0.3 * this.entrata)
    const scala = this.k ? Math.exp(mescola(Math.log(fuori), Math.log((ALTO * 0.42) / this.statura * (this.immersa ? this.zoom : this.zoomDentro)), e)) : fuori
    this.postoX = verso(this.postoX ?? 0, this.posto.x, 16); this.postoY = verso(this.postoY ?? 0, this.posto.y, 16)
    this.perno.position.set((dentro.base - 0.5 + this.postoX) * ALTO * this.camera.aspect, (0.02 - this.postoY) * ALTO, 0)
    this.perno.position.lerp(v3().set(0, 0.03 * ALTO, 0), e)
    this.scalaV = this.scalaV ? verso(this.scalaV, scala, 14) : scala
    if (this.rotazione && !this.presa) this.giro += this.rotazione * dt * 0.6
    const passo = ora < (this.dolce ?? 0) ? 3.5 : 16
    this.giroV = verso(this.giroV ?? this.giro, this.giro, passo); this.piegaV = verso(this.piegaV ?? this.piega, this.piega, passo)
    const testa = this.sguardoTesta; this.testaX = verso(this.testaX ?? 0, testa.destra, 6); this.testaY = verso(this.testaY ?? 0, testa.su, 6)
    this.perno.scale.setScalar(this.scalaV); this.perno.rotation.set(this.piegaV - this.testaY * 0.012, this.giroV - this.testaX * 0.024, 0)
    if (this.luce) {
      this.luce.uT.value = (ora / 1000) % 3600; this.luce.uPx.value = this.renderer.getPixelRatio()
      // un disturbo breve ogni tanto, e a ogni scossa: smontaggio, ricostruzione
      const aperta = this.apertoA > 0.5; if (aperta !== this.eraAperta) { if (this.eraAperta !== undefined) { this.disturbo = 1; this.pedana.onda.value = 0.02 } this.eraAperta = aperta }
      if (this.stile === 'ologramma' && Math.random() < dt / 7) this.disturbo = 0.45
      this.disturbo = verso(this.disturbo ?? 0.8, 0, 7); this.luce.uGlitch.value = this.stile === 'spazio' || this.calmo ? 0 : this.disturbo
      this.pedana.position.y = -alto / 2 - this.grande * 0.03; this.pedana.visible = e < 0.6; this.pedana.scale.setScalar(Math.max(0.01, 1 - e * 1.6)); this.pedana.aggiorna(dt)
    }
    this.corpo.position.set(-this.mezzo.x, -this.mezzo.y - (this.salto * this.aperto) / 2, -this.mezzo.z)
    this.#figura(ora, dt, e, verso)
    this.velo = verso(this.velo, this.strato === 'trasparente' ? 0.38 : 1, 5)
    for (const p of this.parti) {
      p.presenza = verso(p.presenza, p.presenzaA, 5)
      const meta = p.passo.clone().multiplyScalar(this.aperto).add(p.mano)
      p.posto.lerp(meta, 1 - Math.exp(-(this.presa?.parte === p ? 30 : 12) * dt))
      p.gruppo.position.copy(p.posto); if (!this.luce) p.gruppo.position.y += this.strato && !p.cala ? 0 : (1 - p.presenza) * this.grande * 0.35
      p.gruppo.visible = p.presenza > 0.02
      p.luce = verso(p.luce, this.attiva === p ? (this.immersa ? 0.8 : 1) : 0, 10)
      for (const m of p.materiali) {
        const { ipotesi, velo } = p.unita, veri = this.dati.veri && !velo // il velo sulle unità vere resta un velo: sotto c'è il rilievo
        m.emissive?.set(ipotesi ? 0x2f88b5 : 0xb9671c); m.emissiveIntensity = p.luce * (!veri ? 0.42 : ipotesi ? 0.3 : 0.06) // le texture si devono leggere anche quando un pezzo è scelto
        const o = velo ? 0.1 + 0.45 * p.luce : veri ? (ipotesi ? Math.max(this.velo, 0.8 * p.luce) : 1) : ipotesi ? 0.5 + 0.2 * p.luce : 1, t = p.presenza * o
        const trasparente = t < 0.99
        if (m.transparent !== trasparente) { m.transparent = trasparente; m.needsUpdate = true }
        m.opacity = t
      }
      for (const t of p.targhe) { t.material.opacity = p.presenza * (p.unita.ipotesi ? 0.6 : 1) * (this.attiva && this.attiva !== p && !this.immersa ? 0.8 : 1) }
      for (const l of p.luminosi) { l.uLuce.value = p.luce; l.uP.value = p.presenza }
      const riposo = this.pianta ? 0.6 : this.luce ? LINEE[this.stile][1] : 0
      for (const b of p.bordi) b.opacity = Math.max(p.unita.ipotesi && !this.dati.veri ? 0.45 : riposo, p.luce * 0.75) * p.presenza
    }
    this.#legami(dt); this.#mostraScheda()
    this.renderer.render(this.scena, this.camera); this.metro.aggiorna(ora)
  }

  // chi presenta segue il pavimento su cui sta, anche quando il modello si smonta; la camera lo segue con un po' di ritardo
  #figura(ora, dt, e, verso) {
    const t = this.taglio; t.uTaglio.value.y = this.k ? 1 : 0; this.sole.shadow.intensity = 1 - e
    if (!this.k) { if (this.figura) { this.figura.gruppo.visible = this.figura.terra.visible = false; this.fuoco = null } return }
    for (const a of ['x', 'z']) this.vivo[a] = verso(this.vivo[a], this.dove[a], 5)
    this.vivo.y = verso(this.vivo.y, this.dove.y, 2.6)
    this.quota.lerp(this.parti[this.dove.chi]?.posto ?? v3(), 1 - Math.exp(-10 * dt))
    const h = this.statura, piede = v3().set(this.vivo.x, this.vivo.y, this.vivo.z).add(this.quota), meta = piede.clone(); meta.y += h * 0.92
    this.fuoco = this.fuoco ? this.fuoco.lerp(meta, 1 - Math.exp(-4.5 * dt)) : meta
    this.corpo.position.lerp(this.fuoco.clone().negate(), 1 - (1 - e) ** 2)
    this.scena.updateMatrixWorld(true)
    const mondo = this.corpo.localToWorld(piede.clone()), alta = h * this.scalaV, su = v3().set(0, 1, 0).applyQuaternion(this.perno.quaternion)
    t.uTaglio.value.x = mondo.z + alta * (this.spazi.tipo === 'sezione' ? -0.12 : 0.5) + (1 - e) * Math.max(this.largo, this.misura.y) * this.scalaV; t.uTaglio.value.z = alta * 0.05
    t.uSu.value.set(su.x, su.y, su.z, su.dot(mondo) + alta * 0.05)
    const f = this.figura, m = f.m; f.gruppo.visible = f.terra.visible = true
    f.aggiorna({ k: e, piedi: mondo, alta, visibile: !this.senzaPersona, fonte: this.fonte, dt, ora, altoSchermo: 2 * (this.camera.position.z - mondo.z) * Math.tan((this.camera.fov * Math.PI) / 360) })
    f.terra.position.copy(piede); f.terra.position.y += h * 0.015; f.disco.scale.setScalar(h * 0.62 * e || 1e-4)
    f.fascio.scale.set(h * 0.2, h * (1 - m.parte) * 1.25 * e || 1e-4, h * 0.2); f.fascio.position.y = f.fascio.scale.y / 2
    f.punta(this.mira?.px, e > 0.95 && this.mira && ora - this.mira.quando < 120 && !this.visore.grande ? this.mira.punto : null, alta * 0.006)
  }

  // i fili: del passo in corso, oppure di ciò che il pezzo scelto usa e di chi lo usa
  #legami(dt) {
    if (!this.fili) return
    const chi = this.passo !== null ? `passo ${this.passo}` : this.attiva?.id ?? ''
    if (chi !== this.legato) {
      this.legato = chi; const di = id => this.parti.find(p => p.id === id), a = this.attiva, archi = []
      if (this.rete) { // tutti i legami, sempre: quelli del nodo indicato si accendono
        const prima = this.passo > 0 ? this.tappe[this.passo - 1].parte : null
        for (const l of this.rete) { const da = di(l.da), q = di(l.a); if (da && q) { const suo = a && (da === a || q === a); archi.push({ da, a: q, dritto: true, tenue: !suo && (!!a || this.rete.length > 30), grosso: !!suo && (da === prima || q === prima), colore: TINTE[l.tipo] ?? 0x7fe9ff }) } }
      } else if (this.passo !== null) { const t = this.tappe; for (let i = 1; i <= this.passo; i++) archi.push({ da: t[i - 1].parte, a: t[i].parte, colore: i === this.passo ? 0xffc46b : 0x4fb8d8, grosso: i === this.passo }) }
      else if (a) for (const [lista, colore, verso] of [[a.unita.usa, 0x7fe9ff, 1], [a.unita.usato, 0xffb45e, 0]]) for (const id of lista.slice(0, 9)) { const q = di(id); if (q) archi.push(verso ? { da: a, a: q, colore } : { da: q, a, colore }) }
      this.fili.mostra(archi, this.largo / 2, this.calmo)
    }
    this.fili.gruppo.visible = this.k < 0.3; this.fili.aggiorna(dt, this.mezzo)
  }
  get tappe() { return this._tappe ??= (this.codice?.percorso?.passi ?? []).map(t => ({ ...t, parte: this.parti.find(p => p.id === t.nodo) })).filter(t => t.parte) }
  #passo_(i) {
    const t = this.tappe
    if (!t.length) return 'In questa scena non c\'è un percorso'
    if (i < 0) return 'Sei al primo passo'
    if (i >= t.length) { this.#finePercorso(); return 'Il percorso è finito' }
    if (this.immersa) this.esci()
    const p = t[i].parte; this.coda = null; this.passo = i; this.parti.forEach(q => { q.presenzaA = 1 }); this.#segnaFase(null); this.apertoA = this.rete ? 0 : 0.4; this.rotazione = 0
    this.attiva = this.info = p; this.mostrata = null
    if (this.codice.piatto) { this.giro = 0.22; this.piega = 0.08; this.dolce = performance.now() + 1800; return } // il matrix è un piano: resta di fronte
    const [x, , z] = p.ancora, g = Math.atan2(-(x - this.mezzo.x), z - this.mezzo.z), intero = Math.PI * 2 // il pannello di turno si volta verso chi guarda
    this.giro = g + Math.round((this.giro - g) / intero) * intero; this.piega = 0.16; this.dolce = performance.now() + 1800
  }
  #finePercorso() { if (this.passo === null) return; this.passo = null; this.mostrata = null }
  #codice(v) {
    if (!this.codice) return 'Qui non c\'è codice da mostrare'
    this.conCodice = v; this.mostrata = null
    if (!v) { if (this.visore.tipo === 'codice') this.visore.chiudi(); return }
    if (!(this.info ?? this.attiva)) return 'Ora indica un pannello: vedrai il suo codice'
    this.info = this.attiva
  }
  #apriCodice(u) { // il riquadro segue il pezzo di cui si parla
    if (this.eraCodice && !this.visore.aperto) this.conCodice = false // l'ha chiuso chi presenta
    this.eraCodice = false; if (!this.conCodice) return
    const e = u.codice?.estratti ?? [], quale = this.passo !== null && this.tappe[this.passo].parte.unita === u ? this.tappe[this.passo].quale : 0
    if (!e.length) { if (this.visore.tipo === 'codice') this.visore.chiudi(); return }
    this.visore.apri(e.map(codice => ({ file: '', titolo: codice.file.split('/').at(-1), codice })), Math.min(quale, e.length - 1), ''); this.eraCodice = true
  }

  #mostraScheda() {
    if (!this.attiva) this.info = null
    const p = this.info === this.attiva ? this.attiva : null
    if (p !== this.mostrata) { this.mostrata = p; if (p) { this.#apriCodice(p.unita); this.#scrivi(p.unita) } this.scheda.classList.toggle('aperta', !!p); this.filo.classList.toggle('aperto', !!p) }
    if (!p) return
    this.scena.updateMatrixWorld()
    const c = p.gruppo.localToWorld(v3().fromArray(p.centro)).project(this.camera)
    const x = ((c.x + 1) / 2) * innerWidth, y = ((1 - c.y) / 2) * innerHeight
    const r = this.scheda.getBoundingClientRect(), sinistra = r.left + r.width / 2 < x
    const bx = sinistra ? r.right : r.left, by = r.top + 34
    this.filo.querySelector('path').setAttribute('d', `M${x} ${y} L${bx + (sinistra ? 40 : -40)} ${by} L${bx} ${by}`)
    const o = this.filo.querySelector('circle'); o.setAttribute('cx', x); o.setAttribute('cy', y)
  }

  #scrivi(u) {
    const crea = (tag, testo, classe) => { const e = document.createElement(tag); e.textContent = testo; if (classe) e.className = classe; return e }
    const righe = []
    const tappa = this.passo !== null && this.tappe[this.passo].parte.unita === u ? this.tappe[this.passo] : null
    if (u.codice) this.#righeCodice(u, righe)
    else if (u.fase) righe.push(['Fase', u.fase.nome])
    if (u.fase?.datazione) righe.push(['Datazione', u.fase.datazione])
    if (u.fase && Number.isFinite(u.fase.inizio) && (u.fase.inizio || u.fase.fine)) righe.push(['Datazione', Number.isFinite(u.fase.fine) ? `${u.fase.inizio}-${u.fase.fine}` : `${u.fase.inizio}`])
    if (u.volume != null) righe.push(['Volume', `${Number(u.volume).toLocaleString('it-IT')} m³`])
    for (const [nome, altre] of Object.entries(u.rapporti)) righe.push([nome, altre.join(', ')])
    const dl = document.createElement('dl')
    for (const [k, v] of righe) dl.append(crea('dt', k), crea('dd', v))
    this.scheda.style.setProperty('--colore', u.ipotesi ? 'var(--ipotesi)' : u.fase?.colore ?? 'var(--ocra)')
    const foto = u.media.length ? miniature(u.media, this.url, i => this.visore.apri(u.media, i, u.sigla)) : null
    this.scheda.replaceChildren(...(tappa ? [crea('small', `${this.codice.percorso.titolo}, passo ${this.passo + 1} di ${this.tappe.length}`, 'tappa')] : []), crea('h2', tappa?.titolo ?? u.sigla), ...(tappa ? [crea('h3', u.sigla)] : u.definizione ? [crea('h3', u.definizione)] : []), crea('p', tappa?.testo ?? u.descrizione),
      ...(u.ipotesi ? [crea('p', u.spento || 'Parte ricostruita, non conservata', 'ipotesi')] : []), ...(foto ? [foto] : []), dl)
    const via = crea('button', '✕', 'via'); via.dataset.hit = 'comando'; via.ariaLabel = 'Chiudi la scheda'; via.onclick = () => { this.info = null; this.chiude = false }; this.scheda.prepend(via)
    if (this.luce) this.scheda.querySelectorAll('h2, h3, dd').forEach(e => decifra(e, SEGNI))
  }

  // per chi scava basta il piano; per chi sviluppa anche file, righe e dipendenze
  #righeCodice(u, righe) {
    if (u.voci) return void righe.push(...u.voci)
    righe.push(['Piano', u.fase?.nome ?? '']); if (!this.conCodice) return
    const c = u.codice, nomi = ids => { const n = ids.map(id => this.parti.find(p => p.id === id)?.unita.sigla).filter(Boolean); return n.slice(0, 5).join(', ') + (n.length > 5 ? ` e altri ${n.length - 5}` : '') }
    if (c.righe) righe.push(['Righe', c.righe.toLocaleString('it-IT')])
    if (c.quanti) righe.push(['File', c.quanti === 1 ? c.file[0] : `${c.quanti}, il più grande è ${c.file[0].split('/').at(-1)}`])
    if (u.usa.length) righe.push(['Usa', nomi(u.usa)]); if (u.usato.length) righe.push(['Usato da', nomi(u.usato)])
  }

  chiudi() {
    this.fili?.svuota(); this.metro.chiudi(); this.visore.distruggi(); this.elencoFasi.hidden = true; this.figura?.chiudi()
    this.scheda.classList.remove('aperta'); this.filo.classList.remove('aperto')
    this.scena.traverse(o => { o.geometry?.dispose(); o.material?.uniforms?.uSegni?.value.dispose(); o.material?.map?.dispose(); [o.material].flat().forEach(m => m?.dispose()) })
    this.renderer.clear()
  }
}
