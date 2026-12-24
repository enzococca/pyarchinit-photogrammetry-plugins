// Stile e sfondo valgono per tutta la presentazione: deck.stile, deck.sfondo, deck.sfondoFile, deck.persona
export const STILI = {
  classico: ['Classico', 'Materiali e colori veri'],
  ologramma: ['Ologramma', 'Luce azzurra proiettata, righe e disturbi'],
  codice: ['Codice', 'Pioggia di simboli verdi sulle superfici'],
  spazio: ['Spazio', 'Rilievo luminoso, quote e orbite'],
}
export const SFONDI = {
  webcam: ['La tua stanza'], sfocato: ['Stanza sfocata'], bianco: ['Bianco'], nero: ['Nero'],
  sala: ['Sala ologrammi'], codice: ['Pioggia di codice'], spazio: ['Spazio'], curve: ['Curve di livello'], immagine: ['Una tua immagine'],
}
export const TESTA = { no: ['Non usarla'], prospettiva: ['Muove il punto di vista', 'Girando la testa vedi il modello di lato'], puntatore: ['Punta senza mani', 'Il naso indica; occhi chiusi per mezzo secondo = conferma'] }
export const COSA_FANNO = [
  ['Indice', 'evidenzia il pezzo'], ['Indice e medio', 'mostrano la scheda'], ['Pollice e indice uniti', 'spostano il pezzo; se li stacchi lo lasci'],
  ['Quattro dita di lato, pollice chiuso', 'girano il modello'], ['Palmo verso la webcam', 'sposta tutto'],
  ['Dorso verso la webcam', 'vista dal basso'], ['Mano piatta, pollice aperto', 'vista dall\'alto'],
  ['Pugno tenuto chiuso', 'ricostruisce'], ['Pugno che si apre', 'smonta tutto'],
  ['Due indici', 'allontanali per smontare, avvicinali per rimontare'], ['Due pizzichi', 'ingrandiscono e rimpiccioliscono'],
]
export const DENTRO_FANNO = [
  ['Palmo verso la webcam', 'cammini; in alto vai avanti'], ['Quattro dita di lato, pollice chiuso', 'ti guardi intorno'], ['Mano piatta, pollice aperto', 'sali di un piano'],
  ['Dorso verso la webcam', 'scendi di un piano'], ['Pugno che si apre', 'smonta il modello intorno a te'], ['Pugno tenuto chiuso', 'esci'], ['Indice, indice e medio', 'come da fuori: evidenzia, mostra la scheda'],
]
export const VOCE = { no: ['Spenta'], parola: ['Dopo "computer"', 'Es. "Computer, smonta". Consigliata: mentre parli non parte nulla per sbaglio'], diretto: ['Comandi diretti', 'Basta "smonta", detto da solo fra due pause'] }
export const GESTI = { tutti: ['Tutti i gesti'], indice: ['Solo indicare', 'Il dito indica, il resto lo fai a voce o con i tasti'] }
export const aspetto = d => {
  const stile = STILI[d.stile] ? d.stile : 'classico'
  let sfondo = SFONDI[d.sfondo] ? d.sfondo : 'webcam'
  if (sfondo === 'immagine' && !d.sfondoFile) sfondo = 'nero'
  const testa = ['prospettiva', 'puntatore'].includes(d.testa) ? d.testa : 'no'
  const voce = ['parola', 'diretto'].includes(d.voce) ? d.voce : 'no', gesti = d.gesti === 'indice' ? 'indice' : 'tutti'
  return { stile, sfondo, testa, voce, gesti, chiaro: sfondo === 'bianco' || sfondo === 'curve', persona: d.persona === 'ologramma' ? 'ologramma' : 'naturale', ritaglia: sfondo !== 'webcam' || d.persona === 'ologramma' }
}
