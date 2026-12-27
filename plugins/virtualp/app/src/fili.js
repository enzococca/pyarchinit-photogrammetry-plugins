// I legami fra le parti: archi di luce che scorrono da chi chiede a chi risponde.
import * as THREE from 'three'
import { Line2 } from 'three/addons/lines/Line2.js'
import { LineGeometry } from 'three/addons/lines/LineGeometry.js'
import { LineMaterial } from 'three/addons/lines/LineMaterial.js'

// come nel disegno del matrix di pyArchInit: ogni rapporto ha il suo colore
export const TINTE = { overlies: 0xdfeaf0, cuts: 0xff8a7a, fills: 0x8ab8ff, abuts: 0xffc46b, has_first_epoch: 0xe6cf6a, survive_in_epoch: 0xb09a4a, has_property: 0xe0a3d2, is_in_location: 0x9fb6c2 }

const N = 28
export class Fili {
  gruppo = new THREE.Group(); archi = []
  // legami: [{ da, a, colore, grosso }], dove da e a sono parti della scena
  mostra(legami, raggio, calmo) {
    this.svuota(); this.raggio = raggio; this.calmo = calmo; this.vita = legami[0]?.dritto && this.vita ? this.vita : 0
    for (const l of legami) {
      const g = new LineGeometry(); g.setPositions(new Array(N * 3).fill(0))
      const m = new LineMaterial({ color: l.colore, linewidth: l.tenue ? 1.8 : l.grosso ? 8 : 3.5, transparent: true, opacity: 0, depthTest: false, depthWrite: false, dashed: true, dashSize: raggio * 0.09, gapSize: raggio * 0.05 })
      const o = new Line2(g, m); o.frustumCulled = false; o.renderOrder = l.dritto ? 3 : 6; o.raycast = () => {}; this.gruppo.add(o); this.archi.push({ ...l, o, g, m })
    }
  }
  svuota() { for (const x of this.archi) { this.gruppo.remove(x.o); x.g.dispose(); x.m.dispose() } this.archi = [] }
  aggiorna(dt, centro) {
    this.vita = Math.min(1, (this.vita ?? 0) + dt * 2)
    for (const x of this.archi) {
      const [a, b] = [x.da, x.a].map(p => new THREE.Vector3().fromArray(p.ancora).add(p.posto)), via = p => new THREE.Vector3(p.x - centro.x, 0, p.z - centro.z)
      if (x.dritto) { x.g.setPositions(Array.from({ length: N }, (_, i) => a.clone().lerp(b, i / (N - 1)).toArray()).flat()); x.o.computeLineDistances(); this.#luce(x, dt); continue }
      const u = via(a).normalize(), v = via(b).normalize(), mezzo = u.clone().add(v) // si passa fuori dalla torre, dalla parte più corta
      if (mezzo.length() < 0.4) mezzo.set(u.z, 0, -u.x).add(u)
      mezzo.normalize().multiplyScalar(this.raggio * 1.35); mezzo.x += centro.x; mezzo.z += centro.z; mezzo.y = (a.y + b.y) / 2
      x.g.setPositions(new THREE.QuadraticBezierCurve3(a, mezzo, b).getPoints(N - 1).flatMap(p => p.toArray())); x.o.computeLineDistances()
      this.#luce(x, dt)
    }
  }
  #luce(x, dt) {
    x.m.resolution.set(innerWidth, innerHeight); if (!this.calmo && !x.tenue) x.m.dashOffset -= dt * this.raggio * 0.35
    x.m.opacity = this.vita * (x.tenue ? 0.32 : x.grosso ? 1 : 0.8) * Math.min(x.da.presenza, x.a.presenza)
  }
}

// Il nome scritto su una parete
export function targa({ p, ry, largo }, testo, colore) {
  const c = document.createElement('canvas'), g = c.getContext('2d'), alto = 96, font = `600 58px "Avenir Next", system-ui, sans-serif`
  g.font = font; c.width = Math.ceil(g.measureText(testo).width) + 72; c.height = alto
  g.fillStyle = 'rgba(6, 16, 22, .84)'; g.beginPath(); g.roundRect(0, 0, c.width, alto, 14); g.fill(); g.fillStyle = colore; g.fillRect(0, 0, 12, alto)
  g.font = font; g.fillStyle = '#fff'; g.textBaseline = 'middle'; g.fillText(testo, 40, alto / 2 + 3)
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8
  const h = Math.min(0.85, (largo * alto) / c.width), m = new THREE.Mesh(new THREE.PlaneGeometry((h * c.width) / alto, h), new THREE.MeshBasicMaterial({ map: t, transparent: true, depthWrite: false }))
  m.position.fromArray(p); m.rotation.y = ry; m.renderOrder = 4; m.raycast = () => {}
  return m
}
