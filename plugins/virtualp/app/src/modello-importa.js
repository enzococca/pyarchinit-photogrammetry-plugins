// Un modello 3D in un file solo (GLB, glTF, OBJ, STL, PLY, FBX) -> un GLB per ogni pezzo, come quelli di pyarchinit-photogrammetry
import * as THREE from 'three'
import { GLTFExporter } from 'three/addons/exporters/GLTFExporter.js'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { api, indirizzo } from './archivio.js'
import { carica, unico } from './importa.js'

const MASSIMO = 300
export const nomeFile = (nome, usati) => { const base = String(nome ?? '').normalize('NFC').replace(/[^\p{L}\p{N} _-]+/gu, '-').replace(/^[-\s]+|[-\s]+$/g, '').slice(0, 60) || 'Parte'; let n = base; for (let i = 2; usati.has(n.toLowerCase()); i++) n = `${base} ${i}`; usati.add(n.toLowerCase()); return n }
async function lettoreGltf() {
  const { DRACOLoader, DRACO_GLTF_CONFIG } = await import('three/addons/loaders/DRACOLoader.js'), { MeshoptDecoder } = await import('three/addons/libs/meshopt_decoder.module.js')
  return new GLTFLoader().setDRACOLoader(new DRACOLoader().setDecoderPath(DRACO_GLTF_CONFIG)).setMeshoptDecoder(MeshoptDecoder)
}
async function apri(file) {
  const tipo = file.name.split('.').pop().toLowerCase(), pietra = () => new THREE.MeshStandardMaterial({ color: 0xcdbfa6, roughness: 0.85, side: THREE.DoubleSide })
  if (tipo === 'glb' || tipo === 'gltf') return (await (await lettoreGltf()).parseAsync(await file.arrayBuffer(), '')).scene
  if (tipo === 'fbx') return new (await import('three/addons/loaders/FBXLoader.js')).FBXLoader().parse(await file.arrayBuffer(), '')
  if (tipo === 'obj') { const o = new (await import('three/addons/loaders/OBJLoader.js')).OBJLoader().parse(await file.text()); o.traverse(m => { if (m.isMesh) m.material = pietra() }); return o }
  if (tipo === 'stl' || tipo === 'ply') { // disegno tecnico e rilievo tengono l'alto sull'asse Z
    const g = tipo === 'stl' ? new (await import('three/addons/loaders/STLLoader.js')).STLLoader().parse(await file.arrayBuffer()) : new (await import('three/addons/loaders/PLYLoader.js')).PLYLoader().parse(await file.arrayBuffer())
    if (!g.index && tipo === 'ply' && !g.getAttribute('normal') && g.getAttribute('position').count % 3) throw new Error('Questo PLY è una nuvola di punti: serve una superficie (mesh).'); if (!g.getAttribute('normal')) g.computeVertexNormals()
    const m = new THREE.Mesh(g, pietra()); if (g.getAttribute('color')) { m.material.vertexColors = true; m.material.color.set(0xffffff) } m.name = file.name.replace(/\.[^.]+$/, ''); m.rotation.x = -Math.PI / 2; return new THREE.Group().add(m)
  }
  throw new Error('Scegli un file .glb, .gltf, .obj, .stl, .ply o .fbx.')
}
const haMaglie = o => { let si = false; o.traverse(x => { if (x.isMesh) si = true }); return si }
// i pezzi: il primo livello che si divide. Restituisce [{nome, oggetto}] già al loro posto nel mondo
export function dividi(radice) {
  radice.updateMatrixWorld(true); let nodo = radice, figli = nodo.children.filter(haMaglie)
  while (!nodo.isMesh && figli.length === 1) { nodo = figli[0]; figli = nodo.children.filter(haMaglie) }
  const scelti = !figli.length || figli.length > MASSIMO ? [[nodo, true]] : [...(nodo.isMesh ? [[nodo, false]] : []), ...figli.map(f => [f, true])]
  return scelti.map(([o, tutto]) => { const c = o.clone(tutto), g = new THREE.Group(); o.matrixWorld.decompose(c.position, c.quaternion, c.scale); g.add(c)
    const ossa = []; g.traverse(x => { if (x.isSkinnedMesh) ossa.push(x) }); for (const x of ossa) { const geo = x.geometry.clone(); geo.deleteAttribute('skinIndex'); geo.deleteAttribute('skinWeight'); const m = new THREE.Mesh(geo, x.material); m.position.copy(x.position); m.quaternion.copy(x.quaternion); m.scale.copy(x.scale); m.add(...x.children); x.parent.add(m); x.removeFromParent() }
    return { nome: o.name, oggetto: g } })
}
async function salva(id, progetto, pezzi, avanza) {
  const scrive = new GLTFExporter(), lato = pezzi.length <= 4 ? 4096 : pezzi.length <= 20 ? 2048 : 1024, usati = new Set(), nomi = []
  for (const [i, p] of pezzi.entries()) {
    avanza(`Preparo il pezzo ${i + 1} di ${pezzi.length}…`); const nome = nomeFile(p.nome || (pezzi.length > 1 ? `Parte ${i + 1}` : 'Modello'), usati)
    await carica(id, `${progetto}/EM/proxies/${nome}.glb`, new Blob([await scrive.parseAsync(p.oggetto, { binary: true, onlyVisible: false, maxTextureSize: lato })])); nomi.push(nome)
  }
  return nomi
}
export async function modelloUnico(id, file, avanza) {
  avanza('Apro il modello…')
  const radice = await apri(file).catch(e => { console.error(e); throw /^(Questo|Scegli)/.test(e.message) ? e : new Error(/\.gltf$/i.test(file.name) ? 'Questo .gltf ha bisogno di altri file: esporta il modello in .glb, che li tiene tutti insieme.' : 'Questo modello non si apre: prova a esportarlo in .glb.') })
  if (!haMaglie(radice)) throw new Error('In questo file non ci sono superfici da mostrare.')
  const titolo = file.name.replace(/\.[^.]+$/, '').replace(/[-_]+/g, ' ').trim(), progetto = `modelli/${nomeFile(titolo, new Set()).replace(/ /g, '-')}-${unico()}`
  return { progetto, titolo, parti: await salva(id, progetto, dividi(radice), avanza) }
}
// un modello sdraiato: un quarto di giro attorno all'asse orizzontale, in una copia nuova
export async function raddrizza(id, progetto, parti, avanza) {
  const legge = await lettoreGltf(), nuovo = `${progetto.replace(/-[a-z0-9]+$/, '')}-${unico()}`, giro = new THREE.Matrix4().makeRotationX(-Math.PI / 2), pezzi = []
  for (const nome of parti) { const g = (await legge.loadAsync(indirizzo(id, `${progetto}/EM/proxies/${nome}.glb`))).scene; g.applyMatrix4(giro); pezzi.push({ nome, oggetto: new THREE.Group().add(g) }) }
  await salva(id, nuovo, pezzi, avanza); return nuovo
}
export const pezziDi = (id, progetto) => api('GET', `presentazioni/${id}/${progetto.split('/').map(encodeURIComponent).join('/')}`)
