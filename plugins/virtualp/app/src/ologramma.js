// I materiali luminosi del modello per gli stili ologramma (1), codice (2) e spazio (3).
import * as THREE from 'three'
import { SEGNI } from './sfondi.js'
import { TAGLIO_GLSL } from './figura.js'

export const NUMERO = { ologramma: 1, codice: 2, spazio: 3 }
export const LINEE = { ologramma: [0x9fefff, 0.2], codice: [0x3dff8a, 0.2], spazio: [0xc9dcff, 0.42] }
const LINEE_CHIARE = { ologramma: 0x0a5f8c, codice: 0x07733a, spazio: 0x2b3f8f }
export const coloreLinee = (stile, chiaro) => (chiaro ? LINEE_CHIARE[stile] : LINEE[stile][0])

function atlante() { // 8x8 simboli per la pioggia di codice
  const c = Object.assign(document.createElement('canvas'), { width: 512, height: 512 }), g = c.getContext('2d')
  g.fillStyle = '#fff'; g.font = '600 52px Menlo, monospace'; g.textAlign = 'center'; g.textBaseline = 'middle'
  for (let i = 0; i < 64; i++) g.fillText(SEGNI[i % SEGNI.length], (i % 8) * 64 + 32, Math.floor(i / 8) * 64 + 34)
  const t = new THREE.CanvasTexture(c); t.anisotropy = 8; return t
}
export const comuni = chiaro => ({ uT: { value: 0 }, uGlitch: { value: 0 }, uSegni: { value: atlante() }, uMisura: { value: 1 }, uMezzo: { value: new THREE.Vector3() }, uChiaro: { value: chiaro ? 1 : 0 }, uPx: { value: 1 } })

const CASO = 'float caso(float n){ return fract(sin(n * 127.1) * 43758.5453); } float caso2(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }'
const VERT = `
uniform float uT, uGlitch; uniform mat4 uLocale; uniform vec3 uMezzo; varying vec3 vN, vV, vL, vC, vNl, vMondo; varying vec2 vUvM; ${CASO}
void main(){
  vec4 w = modelMatrix * vec4(position, 1.); vMondo = w.xyz; vec4 mv = viewMatrix * w;
  mv.x += uGlitch * (caso(floor(w.y * 11.) + floor(uT * 24.)) - .5) * .55;
  vN = normalize(normalMatrix * normal); vNl = normalize(mat3(uLocale) * normal); vV = normalize(-mv.xyz);
  vL = (uLocale * vec4(position, 1.)).xyz - uMezzo; vC = vec3(.62); vUvM = vec2(0.);
  #ifdef USE_COLOR
    vC = color.rgb;
  #endif
  #ifdef CON_MAPPA
    vUvM = uv;
  #endif
  gl_Position = projectionMatrix * mv;
}`
const FRAG = `
uniform float uT, uLuce, uP, uBase, uAlto, uIpotesi, uMisura, uChiaro, uPx; uniform sampler2D uSegni; varying vec3 vN, vV, vL, vC, vNl; varying vec2 vUvM; ${CASO}
${TAGLIO_GLSL}
#ifdef CON_MAPPA
uniform sampler2D uMappa;
#endif
#ifdef CON_COLORE
uniform vec3 uColore;
#endif
void main(){
  if (viaDalTaglio()) discard;
  float alt = (vL.y - uBase) / uAlto, fronte = mix(-.06, 1.12, uP) + (caso2(floor(vL.xz * 26. / uMisura) + floor(vL.y * 26. / uMisura)) - .5) * .1 * step(uP, .995);
  if (alt > fronte) discard; // il pezzo si materializza dal basso
  vec3 c = vC;
  #ifdef CON_MAPPA
    c = texture2D(uMappa, vUvM).rgb;
  #endif
  vec3 N = normalize(vN) * (gl_FrontFacing ? 1. : -1.);
  float lum = sqrt(dot(c, vec3(.3, .59, .11))), luce = dot(N, normalize(vec3(.45, .65, .6))) * .5 + .5, orlo = pow(1. - abs(dot(N, normalize(vV))), 2.2);
  float nasce = (1. - smoothstep(0., .07, fronte - alt)) * step(uP, .995), giro = fract(uT * .16), y = vL.y / uMisura + .5;
  float banda = smoothstep(.05, 0., abs(y - giro * 1.3 + .15));
  vec3 col; float a;
  #if STILE == 1
    float riga = .74 + .26 * sin(gl_FragCoord.y * 1.9 / uPx - uT * 6.), tremo = .95 + .05 * sin(uT * 43.) * sin(uT * 11.);
    vec3 fondo = mix(vec3(.02, .16, .34), vec3(.5, .92, 1.), lum * luce * 1.1), caldo = mix(vec3(.4, .16, .02), vec3(1., .8, .42), lum * luce * 1.2);
    col = mix(fondo, caldo, uLuce) * (.85 + uLuce * .3) + mix(vec3(.2, .75, 1.), vec3(1., .6, .2), uLuce) * (orlo * .75 + banda * .35);
    col *= riga * tremo; a = .62;
  #elif STILE == 2
    vec3 n = abs(vNl); vec2 q = n.y > .7 ? vL.xz : (n.x > n.z ? vL.zy : vL.xy); q *= 36. / uMisura;
    vec2 cella = floor(q), d = fract(q); float col0 = caso(cella.x + 17.), corsa = fract(cella.y / 19. + uT * (.12 + col0 * .3) + col0 * 7.);
    float scia = pow(1. - corsa, 2.4), k = floor(caso2(cella + floor(uT * (1. + col0 * 3.))) * 64.);
    float s = texture2D(uSegni, (vec2(mod(k, 8.), 7. - floor(k / 8.)) + d) / 8.).a;
    vec3 verde = mix(vec3(.1, .95, .42), vec3(1., .78, .3), uLuce);
    col = verde * (.06 + .2 * lum * luce) + verde * s * (.22 + scia) + vec3(.75, 1., .85) * s * smoothstep(.93, 1., 1. - corsa) + verde * (orlo * .3 + banda * .18); a = .82;
  #else
    float passo = y * 44., l = abs(fract(passo) - .5) / max(fwidth(passo), 1e-4), quota = 1. - smoothstep(.4, 1.5, l); // una curva di livello ogni fetta
    vec3 cielo = mix(vec3(.03, .05, .16), vec3(.24, .36, .78), lum * luce);
    col = mix(cielo, vec3(.62, .34, .12) * (.4 + lum * luce), uLuce) + mix(vec3(.5, .66, 1.), vec3(1., .8, .45), uLuce) * (quota * .42 + banda * .55) + vec3(.58, .36, 1.) * orlo * .7; a = .78;
  #endif
  #ifdef CON_COLORE
    col = mix(mix(col, uColore * (dot(col, vec3(.4)) + .16) * 1.4, .85), col, uLuce); a = .86;
  #endif
  col += (nasce + orloTaglio() * .3) * vec3(.8, 1., 1.);
  if (uIpotesi > .5) { float tr = smoothstep(.35, .5, abs(fract((vL.x + vL.y + vL.z) * 9. / uMisura) - .5) * 1.4); float f = .3 + .35 * tr + .25 * uLuce; col *= f; a *= f * .8; } // le ipotesi restano un tratteggio
  if (uChiaro > .5) { a = uIpotesi > .5 ? .45 : .93; col = (col * .8 + .02) * a; } // su sfondo chiaro la luce non si somma: serve corpo
  gl_FragColor = vec4(col, a);
}`

export function materiali(o, { stile, uniformi, unita, locale, colore }) {
  const g = o.geometry, mappa = o.material.map, colori = !!g.attributes.color
  if (!g.attributes.normal) g.computeVertexNormals()
  const parte = { uLuce: { value: 0 }, uP: { value: 1 }, uBase: { value: 0 }, uAlto: { value: 1 }, uIpotesi: { value: unita.ipotesi ? 1 : 0 }, uLocale: { value: locale }, ...(mappa && { uMappa: { value: mappa } }), ...(colore && { uColore: { value: new THREE.Color().setStyle(colore, THREE.LinearSRGBColorSpace) } }) }
  const m = new THREE.ShaderMaterial({ vertexShader: VERT, fragmentShader: FRAG, uniforms: { ...uniformi, ...parte }, vertexColors: colori, side: THREE.DoubleSide,
    defines: { STILE: NUMERO[stile], ...(mappa && { CON_MAPPA: '' }), ...(colore && { CON_COLORE: '' }) }, transparent: true, depthWrite: true, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1,
    blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor })
  // prima solo la profondità: si vede la superficie davanti, non un groviglio di facce sovrapposte
  const fondo = m.clone(); fondo.uniforms = m.uniforms; fondo.colorWrite = false; fondo.blending = THREE.NoBlending; fondo.transparent = true
  return { m, fondo, parte }
}

// La pedana da cui nasce il modello, con il fascio (ologramma) o le orbite (spazio)
export function pedana(stile, uniformi, raggio) {
  const gruppo = new THREE.Group(), mat = (fragmentShader, extra) => new THREE.ShaderMaterial({ uniforms: { ...uniformi, uOnda: gruppo.onda }, transparent: true, depthWrite: false, side: THREE.DoubleSide,
    vertexShader: 'varying vec2 q; void main(){ q = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }', fragmentShader, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor, ...extra })
  gruppo.onda = { value: 0 }
  const tinta = { ologramma: '.35, .85, 1.', codice: '.15, 1., .48', spazio: '.62, .7, 1.' }[stile]
  const disco = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), mat(`uniform float uT, uOnda, uChiaro; varying vec2 q;
    float anello(float r, float c, float s){ return smoothstep(s + fwidth(r), s, abs(r - c)); }
    void main(){ vec2 p = q * 2. - 1.; float r = length(p), a = atan(p.y, p.x); if (r > 1.) discard;
      float v = anello(r, .97, .004) + anello(r, .74, .003) * .6 + anello(r, .5, .002) * .4;
      v += step(.9, r) * step(r, .945) * step(.5, fract(a * 11.459 + uT * .12)) * .5;
      v += step(.77, r) * step(r, .85) * step(.72, fract(a * .6366 - uT * .09)) * .75;
      v += anello(r, uOnda, .02) * (1. - uOnda) * step(.001, uOnda) * 2. + smoothstep(1., .1, r) * .16;
      vec3 c = vec3(${tinta}); float f = min(v, 1.4) * .75; gl_FragColor = uChiaro > .5 ? vec4(c * .45 * f, f) : vec4(c * f, f * .35); }`))
  disco.rotation.x = -Math.PI / 2; disco.scale.setScalar(raggio); gruppo.add(disco)
  if (stile === 'ologramma') {
    const alto = raggio * 1.5, fascio = new THREE.Mesh(new THREE.CylinderGeometry(raggio * 1.02, raggio * 0.72, alto, 64, 1, true), mat(`uniform float uT, uChiaro; varying vec2 q; ${CASO}
      void main(){ float s = .5 + .5 * caso(floor(q.x * 90.)) * sin(uT * 2. + floor(q.x * 90.)), f = pow(1. - q.y, 2.6) * (.1 + .16 * s); gl_FragColor = vec4(vec3(${tinta}) * f * (uChiaro > .5 ? .5 : 1.), uChiaro > .5 ? f : f * .2); }`))
    fascio.position.y = alto / 2; gruppo.add(fascio)
  }
  if (stile === 'spazio') for (const [r, x, z, v] of [[1.12, 0.5, 0.2, 0.35], [1.28, -0.35, 0.4, -0.22]]) {
    const orbita = new THREE.Group(), linea = new THREE.Mesh(new THREE.TorusGeometry(raggio * r, raggio * 0.0035, 6, 160), new THREE.MeshBasicMaterial({ color: 0xa9baff, transparent: true, opacity: 0.6 }))
    const luna = new THREE.Mesh(new THREE.SphereGeometry(raggio * 0.028, 16, 12), new THREE.MeshBasicMaterial({ color: 0xffd9a0 })); luna.position.x = raggio * r
    linea.add(luna); orbita.rotation.set(Math.PI / 2 + x, z, 0); orbita.add(linea); orbita.gira = v; orbita.linea = linea; orbita.position.y = raggio * 1.1; gruppo.add(orbita)
  }
  gruppo.aggiorna = dt => { for (const o of gruppo.children) if (o.gira) o.linea.rotation.z += o.gira * dt; if (gruppo.onda.value) gruppo.onda.value = Math.min(1, gruppo.onda.value + dt * 1.1) % 1 }
  return gruppo
}
