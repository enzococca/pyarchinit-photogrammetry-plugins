// em.json -> unità, fasi e rapporti pronti da mostrare. Senza browser: provato in test/.

const IPOTESI = new Set(['USVS', 'USVN', 'VSF', 'SERUSVS', 'SERUSVN', 'SERVSF'])
const RAPPORTI = { // [visto da chi parte, visto da chi arriva]
  overlies: ['Copre', 'Coperto da'], cuts: ['Taglia', 'Tagliato da'], fills: ['Riempie', 'Riempito da'],
  abuts: ['Si appoggia a', 'Gli si appoggia'], is_bonded_to: ['Si lega a', 'Si lega a'],
  equals: ['Uguale a', 'Uguale a'], is_after: ['Posteriore a', 'Anteriore a'],
}
const testo = v => (v && typeof v === 'object' ? v.default ?? Object.values(v)[0] ?? '' : v ?? '')

export function leggiEm(doc) {
  const graphs = doc.graphs ?? { g: doc.graph }
  const g = graphs[doc.active_graph_id] ?? Object.values(graphs)[0]
  if (!g?.nodes) throw new Error('em.json senza grafo')
  const fasi = new Map(), unita = new Map()
  for (const n of g.nodes) {
    if (n.node_type === 'EpochNode') fasi.set(n.id, { id: n.id, nome: testo(n.name), periodo: testo(n.data?.periodo) || n.id, inizio: n.data?.start_time == null ? NaN : +n.data.start_time, fine: +n.data?.end_time, colore: n.data?.color ?? n.data?.fill_color })
  }
  const tipi = /^(US|USVs|USVn|SF|VSF|RSF|serSU|serUSD|serUSVn|serUSVs|serVSF|USD|TSU|UL|USN|USNt)$/
  for (const n of g.nodes) {
    if (!tipi.test(n.node_type)) continue
    const d = n.data ?? {}, tipo = d.unita_tipo || n.node_type
    unita.set(n.id, { id: n.id, nome: testo(n.name) || n.id, sigla: d.us ? `${tipo} ${d.us}` : testo(n.name), tipo,
      definizione: d.definizione || d.d_stratigrafica || '', descrizione: testo(n.description), volume: d.volume ?? null,
      ipotesi: [tipo, n.node_type].some(t => IPOTESI.has(String(t).toUpperCase())) || d.virtual === true, fase: null, rapporti: {} })
  }
  // una fase senza data: allora conta per tutte l'ordine in cui sono scritte
  if ([...fasi.values()].some(f => !Number.isFinite(f.inizio))) [...fasi.values()].forEach((f, i) => { f.inizio = i })
  for (const e of g.edges ?? []) {
    const a = unita.get(e.source)
    if (a && e.edge_type === 'has_first_epoch') { a.fase ??= fasi.get(e.target) ?? null; continue }
    const b = unita.get(e.target), r = RAPPORTI[e.edge_type]
    if (!a || !b || !r) continue
    ;(a.rapporti[r[0]] ??= []).push(b.sigla)
    ;(b.rapporti[r[1]] ??= []).push(a.sigla)
  }
  return { nome: testo(g.name), unita: [...unita.values()] }
}

// Le unità da mostrare in una scena: quelle che hanno un proxy (scena.parti), con i testi
// riscritti nel costruttore (scena.schede). Un proxy senza unità nell'em.json, o senza em.json, vale da sé.
export function unitaDellaScena(doc, scena) {
  const em = doc ? leggiEm(doc) : { nome: '', unita: [] }
  if (scena.parti) {
    const note = new Map(em.unita.map(u => [u.nome, u]))
    em.unita = scena.parti.map(nome => note.get(nome) ?? { id: nome, nome, sigla: nome, tipo: '', definizione: '', descrizione: '', volume: null, ipotesi: false, fase: null, rapporti: {} })
  }
  em.unita = em.unita.map(u => ({ ...u, ...Object.fromEntries(Object.entries(scena.schede?.[u.nome] ?? {}).filter(([, v]) => v)) }))
  return em
}

// Spostamento di ogni parte nella vista smontata: in alto secondo la quota,
// e in fuori se la parte è lontana dall'asse del monumento.
export function smonta(parti) {
  const min = Math.min(...parti.map(p => p.centro[1])), max = Math.max(...parti.map(p => p.centro[1]))
  const altezza = max - min || 1
  const cx = parti.reduce((s, p) => s + p.centro[0], 0) / parti.length
  const cz = parti.reduce((s, p) => s + p.centro[2], 0) / parti.length
  const ordine = [...parti].sort((a, b) => a.centro[1] - b.centro[1])
  return new Map(ordine.map((p, i) => {
    const dx = p.centro[0] - cx, dz = p.centro[2] - cz, fuori = Math.hypot(dx, dz) > altezza * 0.15 ? 0.6 : 0
    return [p.id, [dx * fuori, (altezza * 1.0 * i) / Math.max(1, parti.length - 1), dz * fuori]]
  }))
}

// Con più periodi si separano i periodi, non i pezzi: il più antico resta in basso, i senza data in cima.
// Un'unità che dura più periodi va con il primo.
export function smontaPerPeriodo(parti) {
  const periodi = new Map()
  for (const p of parti) {
    const f = p.unita.fase
    if (f) periodi.set(f.periodo, Math.min(f.inizio, periodi.get(f.periodo) ?? Infinity))
  }
  if (periodi.size < 2) return smonta(parti)
  const ordine = [...periodi.keys()].sort((a, b) => periodi.get(a) - periodi.get(b))
  const y = parti.map(p => p.centro[1]), passo = (Math.max(...y) - Math.min(...y) || 1) * 0.6
  return new Map(parti.map(p => [p.id, [0, passo * (p.unita.fase ? ordine.indexOf(p.unita.fase.periodo) : ordine.length), 0]]))
}

// Ordine di costruzione: per fase, poi dal basso; le ipotesi chiudono la loro fase
export function ordineCostruzione(parti) {
  const k = p => [p.unita.fase?.inizio ?? Infinity, p.unita.ipotesi ? 1 : 0, p.base]
  return [...parti].sort((a, b) => { const x = k(a), y = k(b); return x[0] - y[0] || x[1] - y[1] || x[2] - y[2] })
}
