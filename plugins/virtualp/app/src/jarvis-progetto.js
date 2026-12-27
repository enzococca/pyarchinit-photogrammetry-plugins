// La memoria di Jarvis: tutto il progetto, non solo la scena aperta. Funzioni senza browser, provate in test/jarvis.test.js;
// carica() legge i file delle scene e il testo dei PDF allegati.
import { pulita } from './comandi-voce.js'
import { haStrati, unitaDellaScena } from './modello-dati.js'
import { unitaDellaPianta } from './pianta.js'
import { comeScena } from './raccolta.js'
import { leggiTabella, scrivi } from './tabella.js'

const taglia = (t, n) => (t.length > n ? `${t.slice(0, n)}…` : t)
export const datiUnita = u => ({ sigla: u.sigla, definizione: u.definizione || undefined, descrizione: taglia(u.descrizione || '', 1200) || undefined, fase: u.fase?.nome, ipotesi: u.ipotesi || undefined, volume_m3: u.volume ?? undefined, rapporti: Object.keys(u.rapporti ?? {}).length ? u.rapporti : undefined, altro: u.voci ?? undefined, allegati: u.media?.length ? u.media.map(m => m.titolo || m.file?.split('/').at(-1)) : undefined })
// scena del file + il suo JSON -> {titolo, tipo, note, voci: [{titolo, dati}]}
export function voceScena(s, json) {
  const esce = { titolo: s.titolo ?? '', tipo: s.tipo, note: '', voci: [] }, metti = (titolo, dati) => titolo && esce.voci.push({ titolo, dati })
  const punti = (p, dove) => (p.punti ?? []).forEach(x => metti(x.titolo, { nota: x.titolo, testo: x.testo, su: dove }))
  if (s.tipo === 'slide') { if (s.testo) esce.note = s.testo; punti(s, s.titolo) }
  else if (s.tipo === 'schermate') for (const v of s.schermate ?? []) { metti(v.titolo, { immagine: v.titolo, testo: v.testo }); punti(v, v.titolo) }
  else if (s.tipo === 'mappa') { esce.note = `Mappa a tappe: ${(s.tappe ?? []).map(t => t.nome).join(', ')}.`; for (const t of s.tappe ?? []) metti(t.nome, { luogo: t.per_esteso ?? t.nome, latitudine: t.lat, longitudine: t.lon }); for (const l of s.luoghi ?? []) metti(l.titolo, { luogo_vicino: l.testo, latitudine: l.lat, longitudine: l.lon, fonte: l.fonte }) }
  else if (s.tipo === 'grafico') { const t = leggiTabella(s.tabella); esce.note = [`Grafico${s.unita ? `, valori in ${s.unita}` : ''}.`, s.fonte && `Fonte: ${s.fonte}.`].filter(Boolean).join(' '); (t.etichette ?? []).forEach((e, i) => metti(e, Object.fromEntries(t.serie.map(x => [x.nome, scrivi(x.valori[i], s.unita)])))) }
  else if (s.tipo === 'tempo') { esce.note = 'Linea del tempo.'; for (const e of s.eventi ?? []) metti(e.titolo || e.data, { data: e.data, testo: e.testo }) }
  else if (s.tipo === 'confronto') { esce.note = `Confronto fra due immagini: ${s.prima?.titolo || 'Prima'} e ${s.dopo?.titolo || 'Dopo'}.`; for (const v of [s.prima, s.dopo]) if (v?.titolo) metti(v.titolo, { immagine: v.titolo, testo: v.testo }) }
  else if (json) {
    const em = s.tipo === 'pianta' ? { unita: unitaDellaPianta(json, s) } : unitaDellaScena(json, s)
    for (const u of em.unita) metti(`${u.sigla}${u.definizione ? `, ${u.definizione}` : ''}`, datiUnita({ ...u, media: s.media?.[u.nome] }))
    const fasi = [...new Set(em.unita.map(u => u.fase?.nome).filter(Boolean))]
    esce.misurabile = em.unita.some(u => s.tipo === 'modello' || u.poligoni) || undefined
    esce.note = [em.nome, haStrati(s, em.unita) && 'I resti veri (rilievo) e la ricostruzione ipotetica nella stessa scena, con i materiali veri.', fasi.length && `Fasi: ${fasi.join(', ')}.`].filter(Boolean).join(' ')
  }
  if (s.luogo) metti('Dove si trova', { luogo: s.luogo.per_esteso ?? s.luogo.nome, latitudine: s.luogo.lat, longitudine: s.luogo.lon })
  if (s.righe?.length) esce.note = [esce.note, ...s.righe].filter(Boolean).join('. ')
  if (s.appunti) esce.voci.push({ titolo: 'Appunti di chi presenta', dati: { appunti: s.appunti } })
  return esce
}
// il materiale della visita guidata: i dati di tutte le scene, prima quelli della scena aperta
export function materiale(progetto, aperta, massimo = 110000) {
  const per = Math.floor(massimo / Math.max(1, progetto.length))
  return [...progetto.keys()].sort((a, b) => (b === aperta) - (a === aperta) || a - b).map(i => { const s = progetto[i]; return `## Slide ${i + 1}: ${s.titolo || 'senza titolo'} (${s.tipo}${i === aperta ? ', aperta adesso' : ''})\n${s.note}\n${taglia(s.voci.map(v => `- ${v.titolo}: ${taglia(JSON.stringify(v.dati), 700)}`).join('\n'), per)}` }).join('\n\n')
}
// sta nelle istruzioni: che cosa c'è, scena per scena, solo i nomi
export function panoramica(progetto) {
  return progetto.map((s, i) => `Slide ${i + 1}, ${s.titolo || 'senza titolo'}. ${s.note}${s.voci.length ? ` Contiene: ${taglia(s.voci.map(v => v.titolo).join('; '), 1500)}` : ''}`).join('\n')
}
const VUOTE = new Set('il lo la i gli le l un uno una di del della dei delle dello degli a al alla ai alle da dal dalla in nel nella nei con su sul sulla per tra fra e o che chi cosa come quando dove perché è sono ha hanno si mi ti ci questo questa quale quali progetto'.split(' '))
const radice = p => (p.length > 4 ? p.replace(/[aeiouàèéìòù]+$/, '') : p) // rapporto e rapporti, saggio e saggi
const parole = t => pulita(t).split(' ').filter(p => p && !VUOTE.has(p)).map(radice)
export function cerca(progetto, domanda, quanti = 6) {
  const chieste = [...new Set(parole(domanda))]; if (!chieste.length) return { errore: 'Dimmi che cosa cercare' }
  const tutte = [...progetto, ...(progetto.raccolta ? [progetto.raccolta] : [])].flatMap((s, i) => [{ titolo: s.titolo, dati: s.note && { nota: s.note } }, ...s.voci].filter(v => v.dati).map(v => { v.parole ??= [new Set(parole(v.titolo)), new Set(parole(JSON.stringify(v.dati)))]; return { slide: s === progetto.raccolta ? undefined : i + 1, scena: s.titolo, v } }))
  const rara = new Map(chieste.map(p => [p, Math.log(1 + tutte.length / (1 + tutte.filter(x => x.v.parole[1].has(p)).length))]))
  const voti = tutte.map(x => ({ x, voto: chieste.reduce((s, p) => s + (x.v.parole[0].has(p) ? 2.5 : x.v.parole[1].has(p) ? 1 : 0) * rara.get(p), 0) })).filter(r => r.voto > 0).sort((a, b) => b.voto - a.voto)
  return voti.length ? { trovati: voti.slice(0, quanti).map(({ x }) => ({ slide: x.slide, scena: x.scena, titolo: x.v.titolo, dati: x.v.dati })) } : { errore: `Nel progetto non trovo "${domanda}"`, scene: progetto.map((s, i) => `${i + 1}. ${s.titolo}`) }
}

export async function carica(deck, url) {
  const letti = new Map(), json = f => { if (!letti.has(f)) letti.set(f, fetch(url(f)).then(r => (r.ok ? r.json() : null)).catch(() => null)); return letti.get(f) }
  const progetto = await Promise.all(deck.scene.map(async s => { try { return voceScena(s, s.progetto ? await json(`${s.progetto}/${s.tipo === 'pianta' ? 'pianta' : 'em'}.json`) : null) } catch (e) { console.error(e); return { titolo: s.titolo ?? '', tipo: s.tipo, note: '', voci: [] } } }))
  progetto.raccolta = comeScena(deck.raccolta, deck.ambito)
  // il testo dei PDF arriva dopo, senza far aspettare
  const pdf = [...new Map(deck.scene.flatMap((s, i) => Object.values(s.media ?? {}).flat().filter(m => /\.pdf$/i.test(m.file ?? '')).map(m => [m.file, { m, dove: progetto[i] }])).concat((deck.raccolta ?? []).filter(m => /\.pdf$/i.test(m.file ?? '')).map(m => [m.file, { m, dove: progetto.raccolta }]))).values()]
  if (pdf.length) (async () => {
    const { pdfjs, RISORSE_PDF } = await import('./documento.js'), { capoversi } = await import('./capoversi.js'), lib = await pdfjs()
    for (const { m, dove } of pdf) {
      const compito = lib.getDocument({ url: url(m.file), ...RISORSE_PDF })
      try {
        const doc = await compito.promise
        for (let n = 1; n <= Math.min(doc.numPages, 60); n++) {
          const p = await doc.getPage(n), v = p.getViewport({ scale: 1 }), t = await p.getTextContent()
          capoversi(t.items.filter(x => x.str).map(x => { const q = lib.Util.transform(v.transform, x.transform), h = Math.hypot(q[2], q[3]); return { x: q[4], y: q[5] - h * 0.85, w: x.width, h, testo: x.str } })).forEach((c, k) => dove.voci.push({ titolo: `${m.titolo || m.file.split('/').at(-1)}, pagina ${n}, capoverso ${k + 1}`, dati: { documento: m.titolo || m.file.split('/').at(-1), pagina: n, capoverso: k + 1, testo: taglia(c.testo, 900) } }))
          p.cleanup()
        }
      } catch (e) { console.error(e) } finally { compito.destroy() }
    }
  })().catch(e => console.error(e))
  return progetto
}
