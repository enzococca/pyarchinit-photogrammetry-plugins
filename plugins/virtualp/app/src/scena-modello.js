// Il monumento smontabile: un proxy .glb per unità, con le informazioni dell'em.json.
import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { coloreLinee, comuni, LINEE, materiali, pedana } from './ologramma.js'
import { decifra } from './mani-luce.js'
import { SEGNI } from './sfondi.js'
import { unitaDellaScena, ordineCostruzione, smontaPerPeriodo, inquadra } from './modello-dati.js'

const SCHERMO = { sinistra: 0.3, centro: 0.5, destra: 0.7 }
const FOV = 30, DIST = 10, ALTO = 2 * DIST * Math.tan((FOV * Math.PI) / 360)
const v3 = () => new THREE.Vector3()

export class ScenaModello {
  parti = []; aperto = 0; apertoA = 0; giro = 0.6; piega = 0.2; zoom = 1; attiva = null; info = null; presa = null; entrata = 0; posto = { x: 0, y: 0 }
  comandi = [[() => (this.apertoA > 0.5 ? 'Rimonta' : 'Smonta'), () => this.alterna()], ['Ricostruisci', () => this.costruisci()], ['Azzera', () => this.reset()]]

  constructor(dati, { renderer, scheda, filo, url, stile = 'classico', chiaro = false }) {
    Object.assign(this, { dati, renderer, scheda, filo, url, stile, chiaro })
    this.luce = stile === 'classico' ? null : comuni(chiaro); this.sguardoTesta = { destra: 0, su: 0 }
    this.scena = new THREE.Scene()
    this.camera = new THREE.PerspectiveCamera(FOV, 1, 0.1, 100)
    this.camera.position.z = DIST
    this.perno = new THREE.Group(); this.corpo = new THREE.Group()
    this.perno.add(this.corpo); this.scena.add(this.perno)
    const sole = new THREE.DirectionalLight(0xffe2b8, 3.2); sole.position.set(4, 7, 6)
    sole.castShadow = true; sole.shadow.mapSize.set(2048, 2048); sole.shadow.normalBias = 0.03
    Object.assign(sole.shadow.camera, { left: -5, right: 5, top: 5, bottom: -5, near: 0.5, far: 25 })
    const fianco = new THREE.DirectionalLight(0x8fc7e0, 1.3); fianco.position.set(-6, 2, -3)
    this.scena.add(sole, fianco, new THREE.HemisphereLight(0xdfeaf0, 0x5a4a38, 1.5))
    this.scheda.classList.toggle('a-sinistra', dati.posto === 'destra')
    this.raggio = new THREE.Raycaster(); this.calmo = matchMedia('(prefers-reduced-motion: reduce)').matches
  }

  async pronta() {
    const base = this.dati.progetto
    if (!base) throw new Error('Questa scena non ha ancora un modello: aggiungilo dal costruttore.')
    const r = await fetch(this.url(`${base}/em.json`))
    this.base = base
    const em = unitaDellaScena(r.ok ? await r.json() : null, this.dati), loader = new GLTFLoader()
    const caricati = await Promise.allSettled(em.unita.map(u => loader.loadAsync(this.url(`${base}/EM/proxies/${u.nome}.glb`))))
    this.mancanti = em.unita.filter((_, i) => caricati[i].status === 'rejected').map(u => u.nome)
    em.unita.forEach((u, i) => { if (caricati[i].status === 'fulfilled') this.#parte(u, caricati[i].value.scene) })
    if (!this.parti.length) throw new Error('Nessuna parte del modello si è caricata.')

    const tutto = new THREE.Box3(); this.parti.forEach(p => tutto.union(p.scatola))
    this.mezzo = tutto.getCenter(v3()); this.misura = tutto.getSize(v3())
    if (this.luce) {
      this.luce.uMisura.value = this.misura.y; this.luce.uMezzo.value.copy(this.mezzo)
      for (const p of this.parti) for (const l of p.luminosi) { l.uBase.value = p.scatola.min.y - this.mezzo.y; l.uAlto.value = Math.max(1e-6, p.scatola.max.y - p.scatola.min.y) }
      this.pedana = pedana(this.stile, this.luce, Math.max(this.misura.x, this.misura.z) * 0.68); this.perno.add(this.pedana)
    }
    const passi = smontaPerPeriodo(this.parti)
    for (const p of this.parti) p.passo = v3().fromArray(passi.get(p.id))
    this.salto = Math.max(...this.parti.map(p => p.passo.y))
    this.sporge = Math.max(...this.parti.map(p => Math.max(Math.abs(p.passo.x), Math.abs(p.passo.z))))
  }

  #parte(unita, oggetto) {
    const gruppo = new THREE.Group(); gruppo.add(oggetto); this.corpo.add(gruppo)
    const scatola = new THREE.Box3().setFromObject(oggetto), mat = [], bordi = [], luminosi = []
    oggetto.updateMatrixWorld(true)
    const maglie = []
    oggetto.traverse(o => { if (o.isMesh) maglie.push(o) })
    for (const o of maglie) {
      if (this.luce) {
        const { m, fondo, parte } = materiali(o, { stile: this.stile, uniformi: this.luce, unita, locale: o.matrixWorld.clone() })
        o.material = m; o.renderOrder = 2; luminosi.push(parte)
        const sotto = new THREE.Mesh(o.geometry, fondo); sotto.renderOrder = 1; sotto.raycast = () => {}; o.add(sotto)
        this.#linee(o, bordi, coloreLinee(this.stile, this.chiaro)); continue
      }
      o.castShadow = !unita.ipotesi; o.receiveShadow = true
      o.material = o.material.clone()
      // senza colori né texture il proxy prende il colore della sua fase
      if (!o.geometry.attributes.color && !o.material.map && unita.fase?.colore) o.material.color.set(unita.fase.colore)
      if (unita.ipotesi) Object.assign(o.material, { transparent: true, opacity: 0.5, depthWrite: false })
      else if (unita.velo) Object.assign(o.material, { transparent: true, opacity: 0.1, depthWrite: false })
      mat.push(o.material)
      this.#linee(o, bordi, unita.ipotesi ? 0x7cc4e8 : 0xffd9a0)
    }
    this.parti.push({ id: unita.id, unita, gruppo, scatola, materiali: mat, bordi, luminosi, maglie, base: scatola.min.y,
      centro: scatola.getCenter(v3()).toArray(), mano: v3(), posto: v3(), presenza: 1, presenzaA: 1, luce: 0 })
  }

  #linee(o, bordi, colore) {
    if ((o.geometry.index?.count ?? o.geometry.attributes.position.count) / 3 >= 60000) return
    const linee = new THREE.LineSegments(new THREE.EdgesGeometry(o.geometry, 30), new THREE.LineBasicMaterial({ color: colore, transparent: true, opacity: 0, depthWrite: false }))
    linee.raycast = () => {}; linee.renderOrder = 3
    o.add(linee); bordi.push(linee.material)
  }

  // --- interazione: i puntatori arrivano già liberi dai comandi a schermo

  #ndc(p) { return new THREE.Vector2((p.x / innerWidth) * 2 - 1, 1 - (p.y / innerHeight) * 2) }

  // Prima il pezzo esattamente sotto il cursore; la mano però trema, e allora vale il più vicino.
  #sotto(p, raggio) {
    const visibili = this.parti.filter(q => q.presenza > 0.6)
    this.raggio.setFromCamera(this.#ndc(p), this.camera)
    const t = this.raggio.intersectObjects(visibili.flatMap(q => q.maglie), false)[0]
    if (t) return { parte: visibili.find(q => q.maglie.includes(t.object)), punto: t.point }
    if (!p.mano) return null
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

  get gesto() { return { apertura: this.apertoA, zoom: this.zoom } }
  dueMani(g) {
    if (g.modo === 'zoom' || g.modo === 'esplodi') { this.presa = { tipo: 'attesa' }; this.coda = null }
    if (g.zoom !== undefined) this.zoom = g.zoom
    if (g.apertura !== undefined) {
      this.coda = null; this.apertoA = g.apertura
      if (g.fine && !g.apertura) this.parti.forEach(p => p.mano.set(0, 0, 0))
    }
    this.guidata = g.modo === 'esplodi'
  }

  // --- una mano (vedi UnaMano in gesti.js)
  unaMano(g) {
    const modo = g.modo ?? g.era
    if (modo === 'sposta') { // un pixel della mano è un pixel del modello; il centro non esce mai dallo schermo
      const base = SCHERMO[this.dati.posto] ?? 0.5
      this.posto.x = THREE.MathUtils.clamp(this.posto.x + g.dx / innerWidth, 0.1 - base, 0.9 - base)
      this.posto.y = THREE.MathUtils.clamp(this.posto.y + g.dy / innerHeight, -0.4, 0.4)
    } else if (modo === 'gira') { this.rotazione = 0; this.dolce = 0; this.#gira(g.dx, g.dy) }
    if (g.azione === 'esplodi') { this.coda = null; this.apertoA = 1; this.parti.forEach(p => { p.presenzaA = 1 }) }
    else if (g.azione === 'costruisci') this.costruisci()
    else if (g.azione) this.voce('vista', g.azione)
  }
  #gira(dx, dy) { this.giro += dx * 0.008; this.piega = THREE.MathUtils.clamp(this.piega + dy * 0.004, -1.1, 1.1) }

  // evidenziare e mostrare la scheda sono due cose: la scheda resta finché non si evidenzia un altro pezzo
  #scegli(parte, info) { this.attiva = parte; if (info) this.info = parte; else if (this.info !== parte) this.info = null }

  puntatori(lista, ora) {
    const strette = lista.filter(p => p.pizzico)
    const p = strette[0]
    if (p && !this.presa) {
      // pizzicando il dito si sposta: vale il pezzo che era illuminato un attimo prima
      const visto = p.mano && this.ultimo && ora - this.ultimo.quando < 300 && Math.hypot(p.x - this.ultimo.x, p.y - this.ultimo.y) < 90
      const t = visto ? { parte: this.ultimo.parte, punto: this.ultimo.punto } : this.#sotto(p, 35)
      this.presa = { tipo: t ? 'pezzo' : p.mano && !p.testa ? 'vuoto' : 'gira', id: p.id, x: p.x, y: p.y, x0: p.x, y0: p.y, corsa: 0, soglia: p.mano ? 24 : 8, ...t }
      if (t) {
        this.#scegli(t.parte, !p.mano)
        this.presa.piano = new THREE.Plane().setFromNormalAndCoplanarPoint(new THREE.Vector3(0, 0, 1), t.punto)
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
        if (q) g.parte.mano.copy(g.inizio).add(this.corpo.worldToLocal(q).sub(this.corpo.worldToLocal(g.punto.clone())))
      }
      g.x = p.x; g.y = p.y
    } else if (!p && this.presa) this.#lascia()

    if (this.presa) return
    // indicare: serve restare un attimo, così un gesto di passaggio non apre schede
    let trovata = null, info = false
    for (const q of lista) { const t = this.#sotto(q, 60); if (t) { trovata = t.parte; info = !q.mano || q.testa || q.info; this.ultimo = { ...t, x: q.x, y: q.y, quando: ora }; break } }
    if (trovata !== this.sguardo || info !== this.conInfo) { this.sguardo = trovata; this.conInfo = info; this.da = ora; this.guardata = false }
    if (trovata && !this.guardata && ora - this.da > 100) { this.#scegli(trovata, info); this.guardata = true } // una volta sola: un dito fermo non annulla ciò che si chiede a voce
  }

  #lascia() {
    const g = this.presa; this.presa = null
    if ((g.tipo === 'gira' || g.tipo === 'vuoto') && g.corsa < 6) this.attiva = null
    if (g.tipo === 'pezzo' && g.parte.mano.length() < this.misura.y * 0.09) g.parte.mano.set(0, 0, 0) // vicino al suo posto: si riaggancia
  }

  rotella(d) { this.zoom = THREE.MathUtils.clamp(this.zoom * Math.exp(-d * 0.001), 0.4, 3) }

  // --- comandi

  alterna() { this.apertoA = this.apertoA > 0.5 ? 0 : 1; if (!this.apertoA) this.parti.forEach(p => p.mano.set(0, 0, 0)) }
  avanti() { if (this.apertoA) return false; this.apertoA = 1; return true }
  // --- voce
  get nomi() { return { unita: this.parti.map(p => p.unita) } }
  voce(nome, v) {
    const p = this.attiva, serve = 'Indica prima un pezzo'
    if (nome === 'smonta') { this.coda = null; this.apertoA = v; if (!v) this.parti.forEach(q => q.mano.set(0, 0, 0)); if (!v) this.parti.forEach(q => { q.presenzaA = 1 }) }
    else if (nome === 'costruisci') this.costruisci()
    else if (nome === 'azzera') { this.dolce = performance.now() + 1500; this.reset() }
    else if (nome === 'ruota') this.rotazione = v
    else if (nome === 'grandezza') this.zoom = THREE.MathUtils.clamp(this.zoom * 1.4 ** v, 0.4, 3)
    else if (nome === 'vista') {
      const [g, i] = { alto: [this.giro, 1.1], basso: [this.giro, -0.5], fronte: [0, 0.08], lato: [-Math.PI / 2, 0.08], retro: [Math.PI, 0.08] }[v], intero = Math.PI * 2
      this.rotazione = 0; this.piega = i; this.giro = g + Math.round((this.giro - g) / intero) * intero; this.dolce = performance.now() + 1500
    } else if (nome === 'isola') { if (!p) return serve; this.coda = null; this.parti.forEach(q => { q.presenzaA = +(q === p) }) }
    else if (nome === 'togli') { if (!p) return serve; this.coda = null; p.presenzaA = 0; this.attiva = null }
    else if (nome === 'mostra') { this.coda = null; this.parti.forEach(q => { q.presenzaA = 1 }) }
    else if (nome === 'scheda') { this.attiva = this.info = v === null ? null : this.parti[v]; if (this.attiva) this.attiva.presenzaA = 1 }
  }

  reset() { this.posto = { x: 0, y: 0 }; this.rotazione = 0; this.apertoA = 0; this.giro = 0.6; this.piega = 0.2; this.zoom = 1; this.attiva = null; this.coda = null; this.parti.forEach(p => { p.mano.set(0, 0, 0); p.presenzaA = 1 }) }
  costruisci() {
    this.apertoA = 0; this.attiva = null
    this.parti.forEach(p => { p.mano.set(0, 0, 0); p.presenza = p.presenzaA = 0 })
    this.coda = ordineCostruzione(this.parti); this.prossima = 0
  }

  // --- disegno

  aggiorna(ora, dt) {
    if (!this.misura) return
    const verso = (a, b, v) => a + (b - a) * (1 - Math.exp(-v * dt))
    if (this.coda && ora > this.prossima) {
      const p = this.coda.shift()
      if (p) { p.presenzaA = 1; this.attiva = this.info = p; this.prossima = ora + 1100 } else this.coda = null
    }
    this.entrata = verso(this.entrata, 1, 4); this.aperto = verso(this.aperto, this.apertoA, this.guidata ? 14 : 5)
    this.camera.aspect = innerWidth / innerHeight; this.camera.updateProjectionMatrix()
    const alto = this.misura.y + this.salto * this.aperto
    const inAltezza = (ALTO * (0.64 + 0.14 * this.aperto)) / alto
    const largo = Math.max(this.misura.x, this.misura.z) + 2 * this.sporge * this.aperto
    const dentro = inquadra(inAltezza, largo, SCHERMO[this.dati.posto] ?? 0.5, ALTO * this.camera.aspect)
    const scala = dentro.scala * this.zoom * (0.7 + 0.3 * this.entrata)
    this.postoX = verso(this.postoX ?? 0, this.posto.x, 16); this.postoY = verso(this.postoY ?? 0, this.posto.y, 16)
    this.perno.position.set((dentro.base - 0.5 + this.postoX) * ALTO * this.camera.aspect, (0.02 - this.postoY) * ALTO, 0)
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
      this.pedana.position.y = -alto / 2 - this.misura.y * 0.03; this.pedana.aggiorna(dt)
    }
    this.corpo.position.set(-this.mezzo.x, -this.mezzo.y - (this.salto * this.aperto) / 2, -this.mezzo.z)
    for (const p of this.parti) {
      p.presenza = verso(p.presenza, p.presenzaA, 5)
      const meta = p.passo.clone().multiplyScalar(this.aperto).add(p.mano)
      p.posto.lerp(meta, 1 - Math.exp(-(this.presa?.parte === p ? 30 : 12) * dt))
      p.gruppo.position.copy(p.posto); if (!this.luce) p.gruppo.position.y += (1 - p.presenza) * this.misura.y * 0.35
      p.gruppo.visible = p.presenza > 0.02
      p.luce = verso(p.luce, this.attiva === p ? 1 : 0, 10)
      for (const m of p.materiali) {
        m.emissive?.set(p.unita.ipotesi ? 0x2f88b5 : 0xb9671c); m.emissiveIntensity = p.luce * 0.42
        const o = p.unita.ipotesi ? 0.5 + 0.2 * p.luce : p.unita.velo ? 0.1 + 0.45 * p.luce : 1, t = p.presenza * o
        const trasparente = t < 0.99
        if (m.transparent !== trasparente) { m.transparent = trasparente; m.needsUpdate = true }
        m.opacity = t
      }
      for (const l of p.luminosi) { l.uLuce.value = p.luce; l.uP.value = p.presenza }
      const riposo = this.luce ? LINEE[this.stile][1] : 0
      for (const b of p.bordi) b.opacity = Math.max(p.unita.ipotesi ? 0.45 : riposo, p.luce * 0.75) * p.presenza
    }
    this.#mostraScheda()
    this.renderer.render(this.scena, this.camera)
  }

  #mostraScheda() {
    if (!this.attiva) this.info = null
    const p = this.info === this.attiva ? this.attiva : null
    if (p !== this.mostrata) { this.mostrata = p; if (p) this.#scrivi(p.unita); this.scheda.classList.toggle('aperta', !!p); this.filo.classList.toggle('aperto', !!p) }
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
    if (u.fase) righe.push(['Fase', u.fase.nome])
    if (u.fase && Number.isFinite(u.fase.inizio)) righe.push(['Datazione', Number.isFinite(u.fase.fine) ? `${u.fase.inizio}-${u.fase.fine}` : `${u.fase.inizio}`])
    if (u.volume != null) righe.push(['Volume', `${Number(u.volume).toLocaleString('it-IT')} m³`])
    for (const [nome, altre] of Object.entries(u.rapporti)) righe.push([nome, altre.join(', ')])
    const dl = document.createElement('dl')
    for (const [k, v] of righe) dl.append(crea('dt', k), crea('dd', v))
    this.scheda.style.setProperty('--colore', u.ipotesi ? 'var(--ipotesi)' : u.fase?.colore ?? 'var(--ocra)')
    this.scheda.replaceChildren(crea('h2', u.sigla), ...(u.definizione ? [crea('h3', u.definizione)] : []), crea('p', u.descrizione),
      ...(u.ipotesi ? [crea('p', 'Parte ricostruita, non conservata', 'ipotesi')] : []), dl)
    const foto = (u.media ?? []).slice(0, 4).map(m => {
      const f = document.createElement('figure'), img = document.createElement('img')
      img.src = this.url(`${this.base}/${m.file}`); img.alt = m.titolo ?? ''
      f.append(img, crea('figcaption', m.titolo ?? '')); return f
    })
    if (foto.length) { const g = crea('div', '', foto.length > 1 ? 'media coppia' : 'media'); g.append(...foto); this.scheda.append(g) }
    if (this.luce) this.scheda.querySelectorAll('h2, h3, dd').forEach(e => decifra(e, SEGNI))
  }

  chiudi() {
    this.scheda.classList.remove('aperta'); this.filo.classList.remove('aperto')
    this.scena.traverse(o => { o.geometry?.dispose(); o.material?.uniforms?.uSegni?.value.dispose(); [o.material].flat().forEach(m => m?.dispose()) })
    this.renderer.clear()
  }
}
