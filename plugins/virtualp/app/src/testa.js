// La testa come puntatore (o come punto di vista) e gli occhi come conferma. Attiva solo se scelta nell'aspetto.
import { FaceLandmarker, FilesetResolver } from '@mediapipe/tasks-vision'
import { Filtro } from './gesti.js'

// matrice 4x4 per colonne di MediaPipe -> gradi. destra > 0 quando chi parla gira verso la destra dello schermo a specchio
export function direzione(m) {
  const [x, y, z] = [m[8], m[9], m[10]] // dove punta il naso
  return { destra: (-Math.atan2(x, z) * 180) / Math.PI, su: (Math.atan2(y, Math.hypot(x, z)) * 180) / Math.PI }
}

const CHIUSI = 0.55, APERTI = 0.35
export class Occhi { // occhi chiusi di proposito: più a lungo di un battito, meno di un pisolino
  da = null; chiusi = false
  legge(sinistro, destro, ora) {
    const m = Math.min(sinistro, destro)
    if (!this.chiusi && m > CHIUSI) { this.chiusi = true; this.da = ora }
    else if (this.chiusi && m < APERTI) { this.chiusi = false; const ms = ora - this.da; return ms > 380 && ms < 1500 }
    return false
  }
}

export async function seguiTesta(video, puntatori, modo) {
  const file = await FilesetResolver.forVisionTasks(new URL('wasm', document.baseURI).href)
  const opzioni = delegate => ({ baseOptions: { modelAssetPath: new URL('models/face_landmarker.task', document.baseURI).href, delegate }, runningMode: 'VIDEO', numFaces: 1, outputFaceBlendshapes: true, outputFacialTransformationMatrixes: true })
  const rete = await FaceLandmarker.createFromOptions(file, opzioni('GPU')).catch(() => FaceLandmarker.createFromOptions(file, opzioni('CPU')))
  const fx = new Filtro(0.7, 0.008), fy = new Filtro(0.7, 0.008), occhi = new Occhi()
  let ultimo = -1, zero = null, prove = [], premuto = 0, fermo = null
  const stato = { destra: 0, su: 0, centra() { zero = null; prove = [] } }
  stato.passo = ora => {
    if (video.readyState < 2 || video.currentTime === ultimo) return
    ultimo = video.currentTime
    const e = rete.detectForVideo(video, ora), m = e.facialTransformationMatrixes?.[0]?.data
    if (!m) { puntatori.attivi.delete('testa'); stato.destra *= 0.9; stato.su *= 0.9; return }
    const d = direzione(m)
    if (!zero) { // la posizione di riposo è quella del primo secondo
      prove.push(d); if (prove.length < 20) return
      zero = { destra: prove.reduce((s, p) => s + p.destra, 0) / prove.length, su: prove.reduce((s, p) => s + p.su, 0) / prove.length }
    }
    stato.destra = d.destra - zero.destra; stato.su = d.su - zero.su
    if (modo !== 'puntatore') return
    const f = Object.fromEntries((e.faceBlendshapes?.[0]?.categories ?? []).map(c => [c.categoryName, c.score]))
    if (occhi.legge(f.eyeBlinkLeft ?? 0, f.eyeBlinkRight ?? 0, ora)) premuto = ora
    let x = fx.next(Math.min(innerWidth, Math.max(0, innerWidth * (0.5 + stato.destra / 44))), ora), y = fy.next(Math.min(innerHeight, Math.max(0, innerHeight * (0.5 - stato.su / 28))), ora)
    if (occhi.chiusi) { fermo ??= { x, y }; x = fermo.x; y = fermo.y } else if (ora - premuto > 200) fermo = null; else if (fermo) { x = fermo.x; y = fermo.y } // chiudendo gli occhi il cursore non scivola
    if (puntatori.viste.some(v => v.tipo === 'indica' || v.tipo === 'pizzico')) { puntatori.attivi.delete('testa'); return } // le mani hanno la precedenza
    puntatori.attivi.set('testa', { id: 'testa', x, y, pizzico: ora - premuto < 90, mano: true, testa: true })
  }
  return stato
}
