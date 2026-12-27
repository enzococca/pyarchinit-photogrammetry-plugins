// Ritaglia chi parla dal video e lo disegna sopra lo sfondo scelto, tutto su questo computer.
import { FilesetResolver, ImageSegmenter } from '@mediapipe/tasks-vision'
import { misuraSagoma, quantaPersona } from './sagoma.js'

const VERT = `#version 300 es
in vec2 p; out vec2 uv; uniform vec2 k; void main(){ uv = vec2(-p.x, -p.y) * k * .5 + .5; gl_Position = vec4(p, 0., 1.); }`
const FRAG = `#version 300 es
precision highp float; in vec2 uv; out vec4 o; uniform sampler2D video, maschera; uniform float t, olo, righe; uniform vec3 tinta;
float h(float n){ return fract(sin(n * 91.7) * 4375.5); }
void main(){
  vec2 q = uv;
  if (olo > .5) { float g = step(.985, h(floor(t * 9.))); q.x += g * (h(floor(uv.y * 40.) + floor(t * 30.)) - .5) * .05; }
  float m = 0.; vec2 e = 1. / vec2(textureSize(maschera, 0)); // bordo morbido
  for (int i = -1; i <= 1; i++) for (int j = -1; j <= 1; j++) m += texture(maschera, q + vec2(i, j) * e * .8).r / 9.;
  float a = smoothstep(.6, .9, m);
  vec3 c = texture(video, q).rgb;
  if (olo > .5) {
    float l = dot(c, vec3(.3, .59, .11)), bordo = smoothstep(.6, .8, m) * (1. - smoothstep(.85, .99, m));
    float s = .78 + .22 * sin(gl_FragCoord.y * righe - t * 7.), f = .95 + .05 * sin(t * 41.) * sin(t * 13.);
    c = (tinta * (.12 + 1.15 * pow(l, .85)) + vec3(.5) * pow(l, 3.) + tinta * bordo * .9) * s * f; a *= .9;
  }
  o = vec4(c * a, a);
}`

export async function ritaglia(video, tela, { ologramma, tinta }) {
  const file = await FilesetResolver.forVisionTasks(new URL('wasm', document.baseURI).href)
  const opzioni = delegate => ({ baseOptions: { modelAssetPath: new URL('models/persona.tflite', document.baseURI).href, delegate }, runningMode: 'VIDEO', outputConfidenceMasks: true, outputCategoryMask: false })
  const rete = await ImageSegmenter.createFromOptions(file, opzioni('GPU')).catch(() => ImageSegmenter.createFromOptions(file, opzioni('CPU')))
  const g = tela.getContext('webgl2', { premultipliedAlpha: true, antialias: false }); if (!g) throw new Error('WebGL2 non disponibile')
  const prog = g.createProgram()
  for (const [tipo, testo] of [[g.VERTEX_SHADER, VERT], [g.FRAGMENT_SHADER, FRAG]]) { const s = g.createShader(tipo); g.shaderSource(s, testo); g.compileShader(s); if (!g.getShaderParameter(s, g.COMPILE_STATUS)) throw new Error(g.getShaderInfoLog(s)); g.attachShader(prog, s) }
  g.linkProgram(prog); g.useProgram(prog)
  g.bindBuffer(g.ARRAY_BUFFER, g.createBuffer()); g.bufferData(g.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), g.STATIC_DRAW)
  const p = g.getAttribLocation(prog, 'p'); g.enableVertexAttribArray(p); g.vertexAttribPointer(p, 2, g.FLOAT, false, 0, 0)
  const u = n => g.getUniformLocation(prog, n)
  const [tv, tm] = [0, 1].map(i => { const x = g.createTexture(); g.activeTexture(g.TEXTURE0 + i); g.bindTexture(g.TEXTURE_2D, x); for (const [a, b] of [[g.TEXTURE_MIN_FILTER, g.LINEAR], [g.TEXTURE_MAG_FILTER, g.LINEAR], [g.TEXTURE_WRAP_S, g.CLAMP_TO_EDGE], [g.TEXTURE_WRAP_T, g.CLAMP_TO_EDGE]]) g.texParameteri(g.TEXTURE_2D, a, b); return x })
  g.uniform1i(u('video'), 0); g.uniform1i(u('maschera'), 1); g.uniform1f(u('olo'), ologramma ? 1 : 0); g.uniform3fv(u('tinta'), tinta)
  g.pixelStorei(g.UNPACK_ALIGNMENT, 1)
  let ultimo = -1, media = null, byte, volta = 0
  // tela, nuova e misure servono a chi porta la figura dentro il modello; piccola: basta una definizione minore
  const fonte = { tela, nuova: false, misure: null, piccola: false, misura: false }
  const disegna = ora => {
    if (video.readyState < 2 || video.currentTime === ultimo) return
    ultimo = video.currentTime
    const esito = rete.segmentForVideo(video, ora), m = esito.confidenceMasks[0], v = m.getAsFloat32Array()
    if (media?.length !== v.length) { media = Float32Array.from(v); byte = new Uint8Array(v.length) }
    for (let i = 0; i < v.length; i++) { media[i] += (v[i] - media[i]) * 0.65; byte[i] = media[i] * 255 } // un po' di memoria: il bordo non sfarfalla
    g.activeTexture(g.TEXTURE1); g.bindTexture(g.TEXTURE_2D, tm); g.texImage2D(g.TEXTURE_2D, 0, g.R8, m.width, m.height, 0, g.RED, g.UNSIGNED_BYTE, byte)
    esito.close()
    g.activeTexture(g.TEXTURE0); g.bindTexture(g.TEXTURE_2D, tv); g.texImage2D(g.TEXTURE_2D, 0, g.RGB, g.RGB, g.UNSIGNED_BYTE, video)
    const w = innerWidth, h = innerHeight, d = fonte.piccola ? Math.min(1, 1280 / w) : Math.min(devicePixelRatio, 2)
    if (tela.width !== Math.round(w * d) || tela.height !== Math.round(h * d)) { tela.width = Math.round(w * d); tela.height = Math.round(h * d) }
    const s = Math.max(w / video.videoWidth, h / video.videoHeight) // come object-fit: cover, a specchio
    g.uniform2f(u('k'), w / (video.videoWidth * s), h / (video.videoHeight * s)); g.uniform1f(u('t'), (ora / 1000) % 1000); g.uniform1f(u('righe'), 2.1 / d)
    g.viewport(0, 0, tela.width, tela.height); g.clearColor(0, 0, 0, 0); g.clear(g.COLOR_BUFFER_BIT); g.drawArrays(g.TRIANGLES, 0, 3); fonte.nuova = true
    if ((fonte.piccola || fonte.misura) && volta++ % 4 === 0) {
      const q = misuraSagoma(media, m.width, m.height)
      if (q) { // dal video allo schermo: a specchio e ritagliato come object-fit: cover
        const fx = (video.videoWidth * s) / w, fy = (video.videoHeight * s) / h, su = y => Math.min(1, Math.max(0, 0.5 + (y - 0.5) * fy)), alto = su(q.alto), basso = su(q.basso)
        if (basso - alto > 0.08) fonte.misure = { x: 0.5 + (0.5 - q.x) * fx, alto, basso, parte: quantaPersona((basso - alto) * h, q.larga * fx * w, basso > 0.97) }
      }
    }
  }
  return Object.assign(disegna, { fonte })
}
