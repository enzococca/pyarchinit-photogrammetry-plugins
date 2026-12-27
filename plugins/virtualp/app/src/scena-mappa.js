// La mappa: dal mondo alla regione, alla città, al luogo, fino al modello 3D posato sul terreno vero con ciò che ha intorno.
// Mappe OpenFreeMap (OpenStreetMap), rilievo Mapterhorn, satellite EOX: senza chiavi. Attribuzioni sempre visibili.
import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { AttributionControl, LngLatBounds, Map as Mappa, Marker, MercatorCoordinate, setWorkerUrl } from 'maplibre-gl'
import lavoratore from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import 'maplibre-gl/dist/maplibre-gl.css'
import { crea } from './archivio.js'
import { inclina, vicinanza } from './luoghi.js'
import { unitaDellaScena } from './modello-dati.js'
import { vicini } from './ricerche.js'

setWorkerUrl(lavoratore)
const STILI = 'https://tiles.openfreemap.org/styles/', RILIEVO = { tiles: ['https://tiles.mapterhorn.com/{z}/{x}/{y}.webp'], encoding: 'terrarium', tileSize: 512, maxzoom: 12, attribution: '<a href="https://mapterhorn.com/attribution">© Mapterhorn</a>' } // oltre il 12 non c'è ovunque
const SATELLITE = { type: 'raster', tileSize: 256, maxzoom: 14, tiles: ['https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2020_3857/default/g/{z}/{y}/{x}.jpg'], attribution: '<a href="https://cloudless.eox.at">EOxCloudless</a> by EOX IT Services GmbH (Contains modified Copernicus Sentinel data 2020)' }
const vuota = { type: 'FeatureCollection', features: [] }
const pausa = ms => new Promise(ok => setTimeout(ok, ms))

export class ScenaMappa {
  geografica = true; mappa = null; tappa = -1; segni = []; info = null; rotazione = 0; presa = null; base = null; versione = 0
  // dati: {tappe, posto, satellite, gira}; modello: la scena 3D da posare sull'ultima tappa
  constructor(dati, { contenitore, scheda, url, stile, chiaro, modello, apriModello, chiudiMappa, dillo }) {
    Object.assign(this, { dati, el: contenitore, scheda, url, stile, chiaro, modello, apriModello, chiudiMappa, dillo }); this.satellite = !!dati.satellite
    this.calmo = matchMedia('(prefers-reduced-motion: reduce)').matches; this.scheda.classList.toggle('a-sinistra', dati.posto === 'destra'); this.scheda.classList.remove('aperta')
  }
  get tappe() { return this.dati.tappe ?? [] }

  async pronta() {
    const scuro = !this.chiaro && this.stile !== 'classico', r = await fetch(STILI + (scuro ? 'fiord' : 'liberty')).catch(() => null)
    if (!r?.ok) throw new Error('La mappa non si carica: serve la connessione a internet.')
    this.el.hidden = false; document.body.classList.add('con-mappa')
    this.mappa = new Mappa({ container: crea('div', {}), style: this.#vesti(await r.json(), scuro), center: [12, 42], zoom: 1.6, maxPitch: 75, interactive: false, attributionControl: false, fadeDuration: this.calmo ? 0 : 300, canvasContextAttributes: { antialias: true, preserveDrawingBuffer: true } })
    this.el.replaceChildren(this.mappa.getContainer()); this.mappa.resize(); this.mappa.addControl(new AttributionControl({ compact: false }), 'top-right')
    this.mappa.on('error', e => console.warn('Mappa', e.error?.message))
    const m = this.mappa; await Promise.race([new Promise(ok => m.once('load', ok)), pausa(15000)]); if (this.mappa !== m) return
    if (!m.isStyleLoaded() && !m.getSource('confine')) throw new Error('La mappa non si carica: controlla la connessione.')
    this.#guarda()
    if (this.modello) this.#posa().catch(e => { console.error(e); this.dillo('Il modello non si posa sulla mappa.') })
    if (this.tappe.length) this.vaiA(0)
  }

  #vesti(s, scuro) {
    const luce = scuro ? '#63d8ff' : '#b4530a'
    s.projection = { type: 'globe' }
    for (const n of ['rilievo', 'ombre']) s.sources[n] = { type: 'raster-dem', ...RILIEVO }; s.sources.satellite = SATELLITE; s.sources.confine = { type: 'geojson', data: vuota }
    s.terrain = { source: 'rilievo', exaggeration: 1 }
    s.sky = { 'sky-color': scuro ? '#0a1a2a' : '#88b8dd', 'horizon-color': scuro ? '#1d4a63' : '#f2efe6', 'fog-color': scuro ? '#12283a' : '#eee8da', 'fog-ground-blend': 0.7, 'horizon-fog-blend': 0.6, 'sky-horizon-blend': 0.7, 'atmosphere-blend': ['interpolate', ['linear'], ['zoom'], 0, 1, 5, 1, 8, 0] }
    // nomi in italiano, se ci sono
    for (const l of s.layers) if (l.type === 'symbol' && ['place', 'water_name', 'poi'].includes(l['source-layer'])) { l.layout['text-field'] = ['coalesce', ['get', 'name:it'], ['get', 'name:latin'], ['get', 'name']]; if (scuro) l.paint = { ...l.paint, 'text-color': '#e6f4fa', 'text-halo-color': 'rgba(6, 18, 28, .85)', 'text-halo-width': 1.4 } }
    s.layers = s.layers.filter(l => l.type !== 'fill-extrusion' && !(l['source-layer'] === 'poi'))
    // ortofoto proprie (dal drone): stese sul terreno, da vicino. angoli: alto a sinistra, alto a destra, basso a destra, basso a sinistra
    const orto = (this.dati.ortofoto ?? []).map((o, i) => { s.sources[`orto${i}`] = { type: 'image', url: new URL(this.url(o.file), location.href).href, coordinates: o.angoli }; return { id: `orto${i}`, type: 'raster', source: `orto${i}`, minzoom: 12, paint: { 'raster-fade-duration': 0 } } })
    const strade = s.layers.findIndex(l => l['source-layer'] === 'transportation'), scritte = () => s.layers.findIndex(l => l.type === 'symbol')
    s.layers.splice(strade < 0 ? scritte() : strade, 0, { id: 'ombre', type: 'hillshade', source: 'ombre', paint: { 'hillshade-shadow-color': scuro ? '#02080d' : '#473B24', 'hillshade-highlight-color': scuro ? '#5d8ba3' : '#fff', 'hillshade-exaggeration': 0.45 } },
      // le foto dal satellite valgono dieci metri a punto: da vicino lasciano il posto alla mappa con gli edifici
      { id: 'satellite', type: 'raster', source: 'satellite', layout: { visibility: this.satellite ? 'visible' : 'none' }, paint: { 'raster-opacity': ['interpolate', ['linear'], ['zoom'], 13.5, 1, 15.5, 0] } })
    s.layers.splice(scritte(), 0, ...orto,
      { id: 'confine-area', type: 'fill', source: 'confine', paint: { 'fill-color': luce, 'fill-opacity': ['interpolate', ['linear'], ['zoom'], 5, 0.16, 14, 0.05] } },
      { id: 'confine-alone', type: 'line', source: 'confine', paint: { 'line-color': luce, 'line-width': 9, 'line-blur': 8, 'line-opacity': 0.6 } }, { id: 'confine-linea', type: 'line', source: 'confine', paint: { 'line-color': luce, 'line-width': 2 } },
      { id: 'edifici', type: 'fill-extrusion', source: 'openmaptiles', 'source-layer': 'building', minzoom: 13.5, filter: ['!=', ['get', 'hide_3d'], true], paint: { 'fill-extrusion-color': scuro ? '#2f6f8f' : '#d8c9ae', 'fill-extrusion-height': ['interpolate', ['linear'], ['zoom'], 13.5, 0, 15, ['coalesce', ['get', 'render_height'], 6]], 'fill-extrusion-base': ['coalesce', ['get', 'render_min_height'], 0], 'fill-extrusion-opacity': 0.88 } })
    return s
  }

  // --- il viaggio
  #guarda() { const w = this.el.clientWidth, h = this.el.clientHeight, p = this.dati.posto; this.mappa.setPadding({ left: p === 'destra' ? w * 0.34 : 0, right: p === 'sinistra' ? w * 0.34 : 0, top: h * 0.08, bottom: h * 0.14 }) }
  vaiA(i) {
    const t = this.tappe[i]; if (!t || !this.mappa) return
    this.#chiudiScheda(); this.#togliSegni(); this.rotazione = 0; this.tappa = i; const m = this.mappa
    m.getSource('confine')?.setData(t.confine ? { type: 'Feature', properties: {}, geometry: t.confine } : vuota)
    const punto = vicinanza(t); let centro = [t.lon, t.lat], zoom = punto
    if (punto === null) { const c = m.cameraForBounds(new LngLatBounds([t.box[0], t.box[1]], [t.box[2], t.box[3]]), { padding: 40, maxZoom: 16.5 }); if (c) { centro = c.center; zoom = c.zoom } else zoom = 9 }
    if (this.posato && i === this.tappe.length - 1) { centro = [t.lon, t.lat]; zoom = Math.max(zoom, this.zoomModello) }
    const salto = Math.abs(zoom - m.getZoom()), durata = this.calmo ? 0 : Math.min(7000, 2200 + salto * 420)
    m.stop(); m.flyTo({ center: centro, zoom, pitch: inclina(zoom), bearing: zoom < 9 ? 0 : i % 2 ? 24 : -20, duration: durata, essential: true, curve: 1.3 }); this.arrivo = performance.now() + durata
    clearTimeout(this.attesa); if (t.intorno) this.attesa = setTimeout(() => { if (this.mappa === m && this.tappa === i) this.#segna(this.#miei().filter(l => !(m.getZoom() < l.da) && m.getBounds().contains([l.lon, l.lat]))) }, durata + 200)
  }

  // --- il modello della presentazione, in metri, sul terreno
  async #posa() {
    const s = this.modello, t = this.tappe.at(-1), m = this.mappa; if (!t) return
    const r = await fetch(this.url(`${s.progetto}/em.json`)), em = unitaDellaScena(r.ok ? await r.json() : null, s), loader = new GLTFLoader(), corpo = new THREE.Group()
    const pezzi = await Promise.allSettled(em.unita.map(u => loader.loadAsync(this.url(`${s.progetto}/EM/proxies/${u.nome}.glb`)))); if (m !== this.mappa) return
    for (const p of pezzi) if (p.status === 'fulfilled') corpo.add(p.value.scene); if (!corpo.children.length) throw new Error('modello vuoto')
    const box = new THREE.Box3().setFromObject(corpo), mezzo = box.getCenter(new THREE.Vector3()), k = +s.metri || 1, mis = box.getSize(new THREE.Vector3()).multiplyScalar(k)
    corpo.position.set(-mezzo.x, -box.min.y, -mezzo.z)
    const perno = new THREE.Group(), scena = new THREE.Scene(), camera = new THREE.Camera(); perno.add(corpo); perno.scale.setScalar(k); perno.rotation.y = (-(+this.dati.gira || 0) * Math.PI) / 180
    const sole = new THREE.DirectionalLight(0xffe7c4, 3); sole.position.set(-60, 90, 50); scena.add(perno, sole, new THREE.HemisphereLight(0xe6f2f8, 0x6a5a48, 2))
    const raggio = Math.max(mis.x, mis.z) * 0.75 // un cerchio di luce a terra dice dov'è
    const anello = new THREE.Mesh(new THREE.RingGeometry(raggio, raggio * 1.09, 72), new THREE.MeshBasicMaterial({ color: this.stile === 'classico' ? 0xf0b35e : 0x63d8ff, transparent: true, opacity: 0.85, side: THREE.DoubleSide, depthTest: false })); anello.rotation.x = -Math.PI / 2; anello.position.y = 0.4; scena.add(anello)
    this.zoomModello = THREE.MathUtils.clamp(19.4 - Math.log2(Math.max(mis.y, mis.x, mis.z) / 14), 14.5, 19); this.tre = scena
    let pennello
    m.addLayer({ id: 'modello', type: 'custom', renderingMode: '3d',
      onAdd: (_, gl) => { pennello = new THREE.WebGLRenderer({ canvas: m.getCanvas(), context: gl, antialias: true }); pennello.autoClear = false; pennello.toneMapping = THREE.ACESFilmicToneMapping },
      render: (gl, a) => {
        if (m.getZoom() < 12.5) return // da lontano è un puntino, e il mondo è ancora tondo
        const c = MercatorCoordinate.fromLngLat([t.lon, t.lat], m.queryTerrainElevation([t.lon, t.lat]) ?? 0), u = c.meterInMercatorCoordinateUnits()
        camera.projectionMatrix.fromArray(a.defaultProjectionData.mainMatrix).multiply(new THREE.Matrix4().makeTranslation(c.x, c.y, c.z).scale(new THREE.Vector3(u, -u, u)).multiply(new THREE.Matrix4().makeRotationX(Math.PI / 2)))
        pennello.resetState(); pennello.render(scena, camera); pennello.resetState()
      }, onRemove: () => pennello?.dispose() })
    // gli edifici della mappa che starebbero dentro il modello si tolgono
    m.setFilter('edifici', ['all', ['!=', ['get', 'hide_3d'], true], ['>', ['distance', { type: 'Point', coordinates: [t.lon, t.lat] }], raggio * 0.4]])
    this.posato = true; this.versione++; if (this.tappa === this.tappe.length - 1) this.vaiA(this.tappa)
  }

  // --- che cosa c'è intorno, da Wikipedia
  async intorno() {
    const m = this.mappa, c = m.getCenter(), t = this.tappe[this.tappa], centro = t && m.getZoom() > 13 ? t : { lat: c.lat, lon: c.lng }, b = m.getBounds(), raggio = Math.min(10000, new LngLatBounds(b.getSouthWest(), b.getNorthEast()).getCenter().distanceTo(b.getNorthEast()) * 0.6)
    const miei = this.#miei().filter(l => !(m.getZoom() < l.da) && b.contains([l.lon, l.lat]))
    let trovati; try { trovati = await vicini(centro, raggio) } catch { if (!miei.length) return 'Wikipedia non risponde: controlla la connessione'; trovati = [] }
    if (m !== this.mappa) return; trovati = [...miei, ...trovati.filter(t => !miei.some(l => l.titolo === t.titolo))]; if (!trovati.length) return 'Qui intorno non trovo luoghi descritti'
    this.#segna(trovati)
  }
  // i luoghi scelti da chi ha fatto la presentazione vengono prima di quelli di Wikipedia; da: lo zoom da cui si vedono, per non accavallarli
  #miei() { return (this.dati.luoghi ?? []).map(l => ({ ...l, foto: l.foto && !/^https:/.test(l.foto) ? this.url(l.foto) : l.foto, mio: true })) }
  #segna(lista) {
    this.#togliSegni(); const m = this.mappa
    this.segni = lista.map(d => {
      const el = crea('button', { className: 'segno-mappa', ariaLabel: d.titolo, onclick: () => { this.#apri(d); el.blur() } }, crea('i'), crea('span', { textContent: d.titolo })); el.dataset.hit = 'luogo'; el.dati = d
      d.el = el; d.marker = new Marker({ element: el, anchor: 'bottom' }).setLngLat([d.lon, d.lat]).addTo(m); return d
    }); this.versione++
  }
  #togliSegni() { if (this.segni.length) this.versione++; this.segni.forEach(s => s.marker.remove()); this.segni = [] }
  #apri(d) {
    this.info = d; this.segni.forEach(s => s.el.classList.toggle('scelto', s === d))
    this.scheda.replaceChildren(crea('h2', { textContent: d.titolo }), ...(d.foto ? [crea('img', { src: d.foto, alt: d.titolo, crossOrigin: 'anonymous', className: 'foto-luogo' })] : []), crea('p', { textContent: d.testo || 'Nessuna descrizione.' }), crea('small', {}, ...(d.mio ? [d.fonte ?? ''] : ['Da ', crea('a', { textContent: 'Wikipedia', href: d.pagina, target: '_blank', rel: 'noopener noreferrer' }), ', CC BY-SA']))); this.scheda.classList.add('aperta')
  }
  #chiudiScheda() { this.info = null; this.segni.forEach(s => s.el.classList.remove('scelto')); this.scheda.classList.remove('aperta') }

  // --- mani e mouse: si trascina la mappa; due mani chiuse la spostano e ingrandiscono; la mano che torce la gira
  indica(el, ms) { if (el.dati && ms > 350 && el.dati !== this.info) this.#apri(el.dati) }
  premi(el) { if (el.dati) this.mappa.easeTo({ center: [el.dati.lon, el.dati.lat], zoom: Math.max(16.5, this.mappa.getZoom()), pitch: 60, duration: this.calmo ? 0 : 2200, essential: true }) }
  #ferma() { this.mappa?.stop(); this.rotazione = 0 }
  puntatori(lista) {
    const p = lista.find(q => q.pizzico && !q.soloPezzi); if (!p || !this.mappa) { this.presa = null; return }
    if (this.presa?.id !== p.id) { this.#ferma(); this.presa = { id: p.id, x: p.x, y: p.y }; return }
    const dx = p.x - this.presa.x, dy = p.y - this.presa.y; if (Math.hypot(dx, dy) < 0.5) return
    this.mappa.panBy([-dx, -dy], { duration: 0 }); this.presa.x = p.x; this.presa.y = p.y
  }
  get gesto() { return { apertura: 0, zoom: 1 } }
  dueMani(g) {
    if (!this.mappa) return
    if (g.modo === 'zoom') { if (this.base === null) { this.#ferma(); this.base = this.mappa.getZoom() } if (g.zoom !== undefined) this.mappa.jumpTo({ zoom: this.base + Math.log2(g.zoom) * 1.8 }); if (g.dx || g.dy) this.mappa.panBy([-g.dx, -g.dy], { duration: 0 }) }
    if (g.fine) { this.base = null; if (g.apertura === 1) this.voce('tappa', '+1') } // due indici che si allontanano: più vicino
  }
  unaMano(g) {
    if (g.modo === 'torci' && this.mappa) { this.#ferma(); this.mappa.setBearing(this.mappa.getBearing() - (g.angolo * 180) / Math.PI) }
  }
  rotella(d) { if (this.mappa) { this.#ferma(); this.mappa.jumpTo({ zoom: this.mappa.getZoom() - d * 0.003 }) } }

  // --- comandi
  get comandi() {
    const c = []
    if (this.tappe.length > 1) c.push(['Più lontano', () => this.#dici(this.voce('tappa', '-1'))], ['Più vicino', () => this.#dici(this.voce('tappa', '+1'))])
    c.push(['Intorno', () => this.intorno().then(t => this.#dici(t))], [() => (this.satellite ? 'Mappa' : 'Satellite'), () => this.voce('satellite', !this.satellite)])
    if (this.modello && this.apriModello) c.push(['Apri il modello', () => this.apriModello()])
    if (this.chiudiMappa) c.push(['Chiudi la mappa', () => this.chiudiMappa()])
    return c
  }
  #dici(t) { if (typeof t === 'string') this.dillo(t) }
  get luogo() { return this.tappe[this.tappa]?.nome ?? '' }
  get situazione() { return `${this.versione}` }
  get nomi() { return { tappe: this.tappe.map(t => t.nome), segni: this.segni.map(s => ({ titolo: s.titolo, testo: s.testo })), mappa: { libera: !!this.chiudiMappa, modello: !!(this.modello && this.apriModello) } } }
  voce(nome, v) {
    const m = this.mappa; if (!m) return 'La mappa si sta caricando'
    if (nome === 'tappa') { const n = v === '+1' ? this.tappa + 1 : v === '-1' ? this.tappa - 1 : v; if (n < 0) return 'Sei già alla tappa più lontana'; if (n >= this.tappe.length) return 'Sei già alla tappa più vicina'; this.vaiA(n) }
    else if (nome === 'segno') { const d = this.segni[v]; if (!d) return 'Quel luogo non c\'è più'; this.#apri(d); this.premi(d.el) }
    else if (nome === 'intorno') return this.intorno()
    else if (nome === 'satellite') { this.satellite = v; m.setLayoutProperty('satellite', 'visibility', v ? 'visible' : 'none'); if (v && m.getZoom() > 15) return 'Dal satellite si vede bene più da lontano' }
    else if (nome === 'grandezza') { this.#ferma(); m.easeTo({ zoom: m.getZoom() + v * 1.2, duration: 700, essential: true }) }
    else if (nome === 'ruota') { m.stop(); this.rotazione = v }
    else if (nome === 'vista') { this.#ferma(); m.easeTo({ pitch: v === 'alto' ? 0 : Math.max(50, inclina(m.getZoom())), duration: 900, essential: true }) }
    else if (nome === 'scheda') this.#chiudiScheda()
    else if (nome === 'modello') { if (!this.modello || !this.apriModello) return 'Qui non c\'è un modello da aprire'; this.apriModello() }
    else if (nome === 'mappa') { if (!this.chiudiMappa) return 'Questa mappa è una scena: per uscire di\' "prossima slide"'; this.chiudiMappa() }
    else if (nome === 'azzera') this.reset()
    else return 'Qui questo comando non vale'
  }
  avanti() { if (this.tappa + 1 < this.tappe.length) { this.vaiA(this.tappa + 1); return true } if (this.chiudiMappa) { this.chiudiMappa(); return true } return false }
  get occupata() { return false }
  reset() { this.voce('satellite', !!this.dati.satellite); this.vaiA(0) }
  fotografa(fn) { if (this.mappa) fn(this.mappa.getCanvas()) }

  aggiorna(ora, dt) {
    const m = this.mappa; if (!m) return
    if (m.getContainer().clientWidth !== this.larga) { this.larga = m.getContainer().clientWidth; m.resize(); if (this.tappa >= 0) this.#guarda() }
    if (this.rotazione && ora > (this.arrivo ?? 0)) m.setBearing(m.getBearing() + this.rotazione * dt * 7)
  }
  chiudi() {
    clearTimeout(this.attesa); this.#togliSegni(); this.scheda.classList.remove('aperta'); const m = this.mappa; this.mappa = null
    this.tre?.traverse(o => { o.geometry?.dispose(); [o.material].flat().forEach(x => { x?.map?.dispose(); x?.dispose() }) }); m?.remove(); this.el.replaceChildren(); this.el.hidden = true; document.body.classList.remove('con-mappa')
  }
}
