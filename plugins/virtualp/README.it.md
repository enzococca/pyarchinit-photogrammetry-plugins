# VirtualP

Presentazioni dal vivo di uno scavo, guidate con le mani davanti alla webcam e con la voce. *[English](README.md)*

Il plugin trasforma le unità di un progetto (i loro proxy, con l'aspetto materico quando c'è) in una presentazione
che si apre nel browser: il modello sta accanto a te, indichi un'unità per leggerne la scheda, smonti per periodi e
ricostruisci per fasi.

## Uso

1. Crea i volumi delle US con il pannello **Proxy US** e salva il progetto.
2. **Plugin > VirtualP > Presenta in VirtualP**. Con un database PyArchInit collegato arrivano anche schede, fasi e
   rapporti stratigrafici.
3. Nella pagina del browser, **Presenta** e consenti la webcam. **Prova con il mouse** funziona senza.

Se il chunk ha un modello, ne arriva anche la parte intorno alle unità, texturizzata e ferma: è lo stato di fatto, e
i volumi delle unità reali ci stanno sopra come un velo. La scheda di un'unità mostra le foto allegate in PyArchInit
(le prime quattro).

**Apri l'esempio** apre una torre inventata, per provare i gesti. Da riga di comando:
`ppg plugin virtualp PROGETTO.ppg [--chunk NOME] [--no-open]`.

## Gesti

| Gesto | Modello 3D |
|---|---|
| Indice | evidenzia un'unità |
| Indice e medio | ne mostrano la scheda |
| Pollice e indice uniti | la spostano; staccandoli si lascia |
| Quattro dita di lato, pollice chiuso | girano il modello |
| Palmo verso la webcam | sposta tutto |
| Dorso verso la webcam | vista dal basso |
| Mano piatta, pollice aperto | vista dall'alto |
| Pugno tenuto chiuso (circa 1 s) | ricostruisce per fasi |
| Pugno che si apre prima | smonta (per periodi quando ce n'è più di uno) |
| Due indici che si allontanano / avvicinano | smonta / rimonta, seguendo le dita |
| Due pizzichi che si allontanano / avvicinano | ingrandisce / rimpicciolisce |
| Dito fermo su un pulsante | lo preme |

**Dentro il modello** («Entra», o `E`): si cammina fra le stanze con il palmo, si cambia piano con la mano piatta.
**Piante per fasi**: nel costruttore si aggiungono i poligoni GeoJSON delle US, o un'immagine per fase.
**Foto, video, PDF**: si allegano a un'unità nel costruttore; dalla scheda si aprono tenendo il dito sulla miniatura
(o `M`), poi si ferma e riavvia il video, si va a una pagina del PDF, si sceglie un capoverso.
**Lettura ad alta voce**: «Leggi», `L` o «computer leggi» legge il capoverso scelto, o la pagina, con una voce italiana
installata sul computer (il testo non esce da lì); «Basta leggere» o «smetti di leggere» la ferma.

Il rilievo texturizzato richiede Open3D: l'applicazione impacchettata ce l'ha; con `pip` si installa
`pyarchinit-photogrammetry[mesh]`.

Il pulsante «Cosa dire» (tasto `D`, o «cosa posso dire») mostra le frasi che valgono in quel momento.

Voce (da «Aspetto»): «smonta», «rimonta», «ricostruisci», «gira», «ferma», «ingrandisci», «riduci», «vista dall'alto»,
«unità sette», «isola questo», «togli questo», «azzera». Mouse: passaggio = indicare, clic = pizzico, rotella =
zoom. Tasti: `S` smonta, `C` ricostruisce, `R` azzera, `H` nasconde i pulsanti, `F` schermo intero, `G` gira,
`Esc` indietro.

## Jarvis: parlare con la presentazione

Con una chiave OpenAI registrata nel programma (pannello *Assistente*) nella presentazione compare il pulsante
**Jarvis**. Chiedigli dello scavo e risponde in italiano muovendo il modello: mostra le unità, smonta il
monumento, cambia fase o scena, apre gli allegati e legge le pagine dei PDF. Legge il progetto con gli stessi
strumenti di sola lettura dell'assistente del programma (allineamento, marker, DEM, nuvole, modello) e le schede
US, quindi puoi chiedergli di cercare problemi e proporre soluzioni.

**Agire sul progetto** (con il progetto aperto nel programma): può mostrare le viste, selezionare foto, disegnare
le pietre, ricostruire DEM, ortofoto, nuvole o modello, segmentare le US, esportare, eseguire uno script e salvare.
Ciò che cambia solo la vista parte subito; anche il resto parte subito (**Esegue subito**). Premendo quel pulsante
(**Chiede conferma**) compare invece una scheda da confermare col mouse, col dito o con `Invio` (`Esc` rifiuta).
Uno script scritto dal modello, mostrato per intero, si conferma sempre, col mouse o la tastiera. Leggilo prima di confermare: gira con tutti i tuoi permessi. Quello che il programma sa
annullare si annulla dal suo menu *Modifica*; le finestre per salvare i file si aprono nel programma. Jarvis
funziona solo nella pagina aperta dal programma.

- **Microfono**: a tasto (`J`, il pulsante col mouse, o il dito fermo sopra) oppure sempre in ascolto.
- **Lingua**: italiano, inglese, spagnolo, francese, tedesco o arabo; risponde in quella qualunque lingua parli.
- **Voce**: modello completo o economico, scelto col pulsante prima di avviarlo.
- **Foto** e **Registra** (anche a voce): immagini e filmato della presentazione con la tua voce e la sua,
  salvati in `virtualp/registrazioni` nella cartella del progetto. Il browser cattura solo dopo un clic o un
  tasto, quindi se lo chiedi a voce compare **Avvia**. Quando il browser lo chiede, scegli la scheda della
  presentazione. Nell'audio del filmato non ci sono i suoni dei video e della lettura ad alta voce.
- Jarvis si chiude dopo cinque minuti di silenzio; OpenAI chiude una conversazione dopo un'ora. Mentre è acceso,
  le frasi vocali fisse sono sospese.

**Cosa esce dal computer con Jarvis**: l'audio della stanza e ciò che legge del progetto, così com'è (nomi,
testi, documenti, coordinate, nomi dei file), inviati a OpenAI e pagati a consumo sulla tua chiave. La chiave
resta nel programma; il browser riceve solo un segreto di breve durata.

## Cosa si scarica, cosa resta sul computer

Il server risponde solo su `127.0.0.1`; webcam e microfono sono elaborati sul tuo computer (tranne con
Jarvis, qui sopra). L'unico download è il
modello vocale italiano (47 MB, Vosk, Apache 2.0), quando scegli **Scarica la voce**. Le presentazioni stanno nella
cartella `.ppg.files` del progetto, in `virtualp/`; senza le azioni di Jarvis che confermi, il plugin i tuoi dati
li legge soltanto.

Licenza GPL-2.0-or-later; vedi [THIRD-PARTY.md](THIRD-PARTY.md) per ciò che viaggia con il plugin.
