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
export const PRESENZE = { intera: ['A figura intera', 'Mentre Jarvis spiega ti fai piccolo da solo, poi torni'], piccola: ['Piccolo, in basso a destra', 'Esci da un cerchio di luce e lasci libera la scena'], nascosta: ['Non ti si vede', 'Restano le tue mani: i gesti funzionano come sempre'] }
export const TESTA = { no: ['Non usarla'], prospettiva: ['Muove il punto di vista', 'Girando la testa vedi il modello di lato'], puntatore: ['Punta senza mani', 'Il naso indica; occhi chiusi per mezzo secondo = conferma'] }
export const COSA_FANNO = [
  ['Indice', 'evidenzia il pezzo'], ['Indice e medio', 'mostrano la scheda; rifacendolo sullo stesso pezzo, o nel vuoto, si chiude'],
  ['Chiudi la mano sul pezzo che indichi', 'lo prendi e ti segue; apri la mano e lo lasci. Va bene pizzicare o chiudere il pugno'],
  ['Mano aperta che torce su se stessa', 'gira il modello, come avvitando: torci più volte per continuare. Destra e sinistra girano in versi opposti'],
  ['Pugno chiuso, senza indicare un pezzo', 'tiene il modello: torci o sposta per girarlo, piega il polso o alza e abbassa per inclinarlo. Apri la mano e resta lì'],
  ['Due mani chiuse', 'allontanale o avvicinale per ingrandire e rimpicciolire, muovile insieme per spostare tutto'],
  ['Due indici', 'allontanali per smontare, avvicinali per rimontare'], ['Mano aperta ferma', 'riposo: non fa niente'],
  ['Ricostruzione e viste', 'con i pulsanti o a voce: "ricostruisci", "vista dall\'alto", "vista dal basso"'],
]
export const DENTRO_FANNO = [
  ['Palmo verso la webcam', 'cammini; in alto vai avanti'], ['Mano aperta che torce su se stessa', 'ti guardi intorno'], ['Mano piatta, pollice aperto', 'sali di un piano'],
  ['Dorso verso la webcam', 'scendi di un piano'], ['Indice, mano che si chiude', 'come da fuori'], ['Uscire', 'pulsante, tasto E o a voce: "esci"'],
]
export const VOCE = { no: ['Spenta'], parola: ['Dopo "computer"', 'Es. "Computer, smonta". Consigliata: mentre parli non parte nulla per sbaglio'], diretto: ['Comandi diretti', 'Basta "smonta", detto da solo fra due pause'] }
export const GESTI = { tutti: ['Tutti i gesti'], gira: ['Indicare e girare', 'Il dito indica, la mano che torce su se stessa gira il modello'], indice: ['Solo indicare', 'Il dito indica, il resto lo fai a voce o con i tasti'] }
export const aspetto = d => {
  const stile = STILI[d.stile] ? d.stile : 'classico'
  let sfondo = SFONDI[d.sfondo] ? d.sfondo : 'webcam'
  if (sfondo === 'immagine' && !d.sfondoFile) sfondo = 'nero'
  const testa = ['prospettiva', 'puntatore'].includes(d.testa) ? d.testa : 'no'
  const voce = ['parola', 'diretto'].includes(d.voce) ? d.voce : 'no', gesti = ['indice', 'gira'].includes(d.gesti) ? d.gesti : 'tutti'
  return { stile, sfondo, testa, voce, gesti, presenza: PRESENZE[d.presenza] ? d.presenza : 'intera', chiaro: sfondo === 'bianco' || sfondo === 'curve', persona: d.persona === 'ologramma' ? 'ologramma' : 'naturale', ritaglia: sfondo !== 'webcam' || d.persona === 'ologramma' }
}
