// Chi presenta, in scala dentro il modello: il ritaglio della webcam su un piano, il disco di luce ai piedi, il raggio dalla mano.
import * as THREE from 'three'

const TINTE = { ologramma: [0.35, 0.85, 1], codice: [0.2, 1, 0.5], spazio: [0.62, 0.7, 1], classico: [1, 0.78, 0.45] }
const LUCE = { transparent: true, depthTest: false, depthWrite: false, side: THREE.DoubleSide, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor }
const VERT = 'varying vec2 q; void main(){ q = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }'

function controfigura() { // senza webcam, o finché il ritaglio non è pronto
  const c = Object.assign(document.createElement('canvas'), { width: 512, height: 1024 }), g = c.getContext('2d')
  g.fillStyle = '#fff'; g.beginPath(); g.ellipse(256, 100, 52, 66, 0, 0, 7); g.fill()
  g.beginPath(); g.roundRect(166, 190, 180, 350, [70, 70, 30, 30]); g.fill()
  g.beginPath(); g.roundRect(176, 500, 74, 510, 30); g.roundRect(262, 500, 74, 510, 30); g.fill()
  g.lineCap = 'round'; g.lineWidth = 46; g.strokeStyle = '#fff'; g.beginPath(); g.moveTo(182, 230); g.lineTo(140, 390); g.lineTo(150, 530); g.moveTo(330, 230); g.lineTo(392, 350); g.lineTo(440, 250); g.stroke()
  return c
}
export const FINTA = { x: 0.5, alto: 34 / 1024, basso: 1010 / 1024, parte: 1, aspetto: 0.5, mano: { u: 0.86, v: 0.24 } }

export class Figura {
  constructor(stile, chiaro) {
    const [r, g, b] = TINTE[stile], tinta = new THREE.Color(r, g, b), scuro = chiaro ? 0.5 : 1
    this.gruppo = new THREE.Group(); this.terra = new THREE.Group() // il primo sta davanti alla camera, il secondo sul pavimento
    this.finta = new THREE.CanvasTexture(controfigura()); this.finta.premultiplyAlpha = true
    const u = this.u = { uMappa: { value: this.finta }, uTinta: { value: tinta.clone().multiplyScalar(scuro) }, uFinta: { value: 1 }, uT: { value: 0 }, uFondo: { value: 0 }, uSfuma: { value: 0 }, uChiaro: { value: chiaro ? 1 : 0 } }
    this.piano = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.ShaderMaterial({ ...LUCE, uniforms: u, vertexShader: VERT, fragmentShader: `
      uniform sampler2D uMappa; uniform vec3 uTinta; uniform float uFinta, uT, uFondo, uSfuma; varying vec2 q;
      void main(){ vec4 c = texture2D(uMappa, q);
        if (uFinta > .5) c = vec4(uTinta * (.35 + .4 * q.y) * (.8 + .2 * sin(gl_FragCoord.y * .9 - uT * 5.)), .8) * c.a;
        float s = mix(1., smoothstep(uFondo, uFondo + .14, q.y), uSfuma); // il busto si scioglie nella luce
        gl_FragColor = c * s; }` }))
    this.piano.renderOrder = 12; this.piano.frustumCulled = false; this.gruppo.add(this.piano)
    this.disco = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.ShaderMaterial({ ...LUCE, uniforms: u, vertexShader: VERT, fragmentShader: `
      uniform vec3 uTinta; uniform float uT, uChiaro; varying vec2 q;
      void main(){ vec2 p = q * 2. - 1.; float r = length(p); if (r > 1.) discard;
        float w = fwidth(r) * 1.5, a = smoothstep(w * 2., w, abs(r - .94)) + smoothstep(w * 2., w, abs(r - .7)) * .6 + smoothstep(1., 0., r) * .5 + step(.76, r) * step(r, .87) * step(.5, fract(atan(p.y, p.x) * 1.9099 + uT * .3)) * .5;
        gl_FragColor = vec4(uTinta * a * .8, a * mix(.45, .8, uChiaro)); }` }))
    this.disco.rotation.x = -Math.PI / 2; this.disco.renderOrder = 10
    this.fascio = new THREE.Mesh(new THREE.CylinderGeometry(1, 0.8, 1, 48, 1, true), new THREE.ShaderMaterial({ ...LUCE, uniforms: u, vertexShader: VERT, fragmentShader: `
      uniform vec3 uTinta; uniform float uT; varying vec2 q;
      void main(){ float a = (.16 + .1 * sin(q.x * 75.4 + uT) * sin(q.x * 31.4 - uT * .7)) * (1. - q.y * .55); gl_FragColor = vec4(uTinta * a, a * .3); }` }))
    this.fascio.renderOrder = 11
    this.terra.add(this.disco, this.fascio)
    this.raggio = new THREE.Mesh(new THREE.CylinderGeometry(1, 1, 1, 8, 1, true), new THREE.ShaderMaterial({ ...LUCE, uniforms: u, vertexShader: VERT, fragmentShader: `
      uniform vec3 uTinta; uniform float uT; varying vec2 q; void main(){ float a = .55 + .35 * sin(q.y * 60. - uT * 14.); gl_FragColor = vec4((uTinta + .25) * a, a * .5); }` }))
    this.raggio.renderOrder = 13; this.raggio.frustumCulled = false; this.gruppo.add(this.raggio)
    this.m = { ...FINTA }
  }

  // fonte: {tela, misure, nuova} dal ritaglio, oppure null
  #sorgente(fonte, dt) {
    const vera = !!fonte?.misure
    if (vera && this.tela !== fonte.tela) { this.tela = fonte.tela; this.vera = new THREE.CanvasTexture(fonte.tela); this.vera.generateMipmaps = false; this.vera.minFilter = THREE.LinearFilter; this.vera.premultiplyAlpha = true; this.m = { ...fonte.misure } }
    if (vera && (fonte.tela.width !== this.lt || fonte.tela.height !== this.at)) { this.lt = fonte.tela.width; this.at = fonte.tela.height; this.vera.dispose(); fonte.nuova = true }
    if (vera && fonte.nuova) { this.vera.needsUpdate = true; fonte.nuova = false }
    if (vera) this.usata = true
    const mostra = this.usata ? this.vera : this.finta
    this.u.uMappa.value = mostra; this.u.uFinta.value = this.usata ? 0 : 1
    if (vera) { // le misure cambiano piano: chi si china o gesticola non cambia scala
      const k = 1 - Math.exp(-dt / 1.2); for (const c of ['x', 'alto', 'basso', 'parte']) this.m[c] += (fonte.misure[c] - this.m[c]) * k
      this.m.aspetto = innerWidth / innerHeight
    } else if (!this.usata) this.m = { ...FINTA }
  }

  // k: 0 = a tutto schermo come nella webcam, 1 = in scala nel modello. piedi: punto sul pavimento (mondo); alta: statura (mondo)
  aggiorna({ k, piedi, alta, visibile, fonte, dt, ora, altoSchermo }) {
    this.#sorgente(fonte, dt); this.u.uT.value = (ora / 1000) % 3600
    const m = this.m, corpo = Math.max(0.1, m.basso - m.alto), H = (alta * m.parte) / corpo, fondo = piedi.y + alta * (1 - m.parte)
    const pieno = altoSchermo, h = Math.exp(Math.log(pieno) + (Math.log(H) - Math.log(pieno)) * k)
    const x = (piedi.x - (m.x - 0.5) * H * m.aspetto) * k, y = (fondo + (m.basso - 0.5) * H) * k
    this.piano.position.set(x, y, piedi.z); this.piano.scale.set(h * m.aspetto, h, 1); this.piano.visible = visibile
    this.u.uFondo.value = 1 - m.basso; this.u.uSfuma.value = m.parte < 0.98 ? k : 0
    this.fascio.visible = m.parte < 0.98
  }

  // raggio dalla mano (px: posizione sullo schermo, o null per la controfigura) al punto indicato
  punta(px, meta, spesso) {
    const v = this.raggio.visible = !!meta && this.piano.visible; if (!v) return
    const u = px && this.usata ? px.x / innerWidth : FINTA.mano.u, w = px && this.usata ? px.y / innerHeight : FINTA.mano.v
    const da = new THREE.Vector3(u - 0.5, 0.5 - w, 0).multiply(this.piano.scale).add(this.piano.position), d = meta.clone().sub(da), l = d.length() || 1e-6
    this.raggio.position.copy(da).addScaledVector(d, 0.5); this.raggio.scale.set(spesso, l, spesso); this.raggio.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), d.divideScalar(l))
  }

  chiudi() { this.finta.dispose(); this.vera?.dispose() }
}

// Il taglio: tutto ciò che sta davanti a chi presenta, sopra i suoi piedi, non si disegna.
// uTaglio: x = profondità del taglio, y = acceso, z = spessore dell'orlo luminoso; uSu: verticale del modello e quota dei piedi
export const nuovoTaglio = () => ({ uTaglio: { value: new THREE.Vector3(0, 0, 0.05) }, uSu: { value: new THREE.Vector4(0, 1, 0, 0) } })
export const TAGLIO_GLSL = `uniform vec3 uTaglio; uniform vec4 uSu; varying vec3 vMondo;
bool viaDalTaglio(){ return uTaglio.y > .5 && vMondo.z > uTaglio.x && dot(vMondo, uSu.xyz) > uSu.w; }
float orloTaglio(){ return uTaglio.y > .5 && dot(vMondo, uSu.xyz) > uSu.w ? smoothstep(uTaglio.z, 0., uTaglio.x - vMondo.z) : 0.; }`
export const tagliato = (t, p) => t.uTaglio.value.y > 0.5 && p.z > t.uTaglio.value.x && p.x * t.uSu.value.x + p.y * t.uSu.value.y + p.z * t.uSu.value.z > t.uSu.value.w
// per i materiali normali di three
export function tagliabile(m, uniformi) {
  m.onBeforeCompile = s => {
    Object.assign(s.uniforms, uniformi)
    s.vertexShader = s.vertexShader.replace('#include <common>', '#include <common>\nvarying vec3 vMondo;').replace('#include <project_vertex>', '#include <project_vertex>\nvMondo = (modelMatrix * vec4(transformed, 1.)).xyz;')
    s.fragmentShader = s.fragmentShader.replace('#include <common>', `#include <common>\n${TAGLIO_GLSL}`).replace('#include <clipping_planes_fragment>', '#include <clipping_planes_fragment>\nif (viaDalTaglio()) discard;')
  }
  return m
}
