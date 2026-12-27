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
| Indice e medio | ne mostrano la scheda; di nuovo, sullo stesso pezzo o nel vuoto, la chiudono (oppure la ✕) |
| Chiudere la mano sul pezzo indicato (pizzico o pugno) | lo prende; aprendola si lascia |
| Mano aperta che torce su se stessa, come avvitando | gira il modello; si può torcere più volte |
| Pugno chiuso, senza aver indicato un pezzo | tiene il modello: torcendo o spostando di lato gira, piegando il polso o alzando e abbassando si inclina; aprendo la mano resta lì |
| Due indici che si allontanano / avvicinano | smonta / rimonta, seguendo le dita (per periodi quando ce n'è più di uno) |
| Due mani chiuse, a pugno o in pizzico | allontanandole o avvicinandole ingrandisce / rimpicciolisce, insieme sposta tutto |
| Dito fermo su un pulsante | lo preme |
| Mano aperta e ferma | riposo: non fa niente |

Ricostruzione e viste dall'alto o dal basso si chiamano con i pulsanti o a voce. Da «Aspetto» si può scegliere «Solo
indicare», o «Indicare e girare».

**Tu sullo schermo**: «Tu in piccolo», `N` o «mettimi in piccolo» ti porta in basso a destra, dentro un cerchio di luce;
ancora una volta («nascondimi») sparisci, poi torni («figura intera»). Le mani lavorano sempre a tutto schermo. Mentre
Jarvis spiega ti fai piccolo da solo e poi torni. Come cominciare si sceglie in «Aspetto», alla voce «Quanto ti si
vede»; senza la tua figura intera la stanza lascia il posto a uno sfondo.
**Dentro il modello** («Entra», o `E`): si cammina fra le stanze con il palmo, si cambia piano con la mano piatta.
**Piante per fasi**: nel costruttore si aggiungono i poligoni GeoJSON delle US, o un'immagine per fase.
**Foto, video, PDF**: si allegano a un'unità nel costruttore; dalla scheda si aprono tenendo il dito sulla miniatura
(o `M`), poi si ferma e riavvia il video, si va a una pagina del PDF, si sceglie un capoverso.
**Originale e ricostruzione**: con «Materiali veri», nel pannello del modello del costruttore, si vedono le texture
invece dell'ologramma; se ci sono sia i resti sia i pezzi ricostruiti, il primo pulsante passa da «Insieme» a «Com'è
oggi» a «Ricostruita» (a voce anche «in trasparenza»), e smontando si solleva la ricostruzione mentre i resti stanno
fermi.
**Misure**: «Misura», `L` o «misura la distanza»: due punti, un'area a punti, un pezzo o tutto il modello. Se il
modello non è in metri, nel costruttore si scrive quanto vale una sua unità.
**Costruttore**: oltre al modello del progetto si aggiungono slide di testo, video, confronti prima e dopo, linee del
tempo, grafici da una tabella (scritta, incollata da Excel o da un CSV), un modello 3D da un file solo (GLB, glTF,
OBJ, STL, PLY, FBX), e si sceglie quali pezzi mostrare. Per cominciare ci sono sei bozze.
**Lettura ad alta voce**: con un PDF aperto «Leggi», `L` o «computer leggi» legge il capoverso scelto, o la pagina,
con una voce italiana installata sul computer (il testo non esce da lì); «Basta leggere» o «smetti di leggere» la
ferma.
**Mappe**: una scena «Mappa» scende dalla regione al luogo, con rilievo ed edifici; può portare i dintorni con foto e
testo, un'ortofoto (GeoTIFF o immagine) e il modello 3D posato al suo posto. «Più vicino», «Più lontano», «Intorno»
(`I`), «Satellite». Serve internet.
**Raccolta**: in «Aspetto», foto, reperti, piante, persone e PDF che non diventano slide: si chiedono a Jarvis mentre
presenti.

Il rilievo texturizzato richiede Open3D: l'applicazione impacchettata ce l'ha; con `pip` si installa
`pyarchinit-photogrammetry[mesh]`.

Il pulsante «Cosa dire» (tasto `D`, o «cosa posso dire») mostra le frasi che valgono in quel momento.

Voce (da «Aspetto»): «smonta», «rimonta», «ricostruisci», «gira», «ferma», «ingrandisci», «riduci», «vista dall'alto»,
«unità sette», «isola questo», «togli questo», «azzera». Mouse: passaggio = indicare, clic = pizzico, rotella =
zoom. Tasti: `S` smonta, `C` ricostruisce, `R` azzera, `H` nasconde i pulsanti, `F` schermo intero, `G` gira,
`Esc` indietro.

## Jarvis: parlare con la presentazione

Con una chiave OpenAI registrata nel programma (pannello *Assistente*) nella presentazione compare il pulsante
**Jarvis**. Chiedigli dello scavo e risponde in italiano muovendo il modello: mostra le unità, smonta il monumento,
cambia fase o scena, misura, passa dai resti alla ricostruzione, indica i dati di un grafico, apre gli allegati e
legge le pagine dei PDF. Conosce tutta la presentazione, non solo la scena aperta, e se serve guarda lo schermo.

- **«Portaci dalla Toscana a San Gimignano»**: apre la mappa e scende tappa per tappa.
- **«Cerca sul web…»**, **«mostrami immagini di…»**: risposte con le fonti, immagini da Wikimedia Commons con autore
  e licenza. Controllale: una ricerca può sbagliare.
- **«Quanti vasi ci sono nell'US 12?»**: interroga in sola lettura il database PyArchInit collegato e, se glielo
  chiedi, mostra la tabella. I dati personali degli inventari (compilatori, contatti) restano fuori.
- **«Fai una visita guidata di tre minuti»**: racconta lui, muovendo scene e modello. «Ferma la visita», `Esc` o una
  freccia la interrompono.
- **«Traduci in inglese»** (`U`): sottotitoli per il pubblico straniero mentre parli, anche con la voce.
- **Nel costruttore**: «aggiungi una slide sulla fondazione», «metti una mappa dall'Umbria ad Assisi», «annulla»:
  scrive lui, tu vedi e correggi.

Legge il progetto con gli stessi strumenti di sola lettura dell'assistente del programma
(allineamento, marker, DEM, nuvole, modello) e le schede US, quindi puoi chiedergli di cercare problemi e proporre
soluzioni.

**Agire sul progetto** (con il progetto aperto nel programma): può mostrare le viste, selezionare foto, disegnare le
pietre, ricostruire DEM, ortofoto, nuvole o modello, segmentare le US, esportare, eseguire uno script e salvare. Ciò
che cambia solo la vista parte subito; anche il resto parte subito (**Esegue subito**). Premendo quel pulsante, in
**Opzioni**, (**Chiede conferma**) compare invece una scheda da confermare col mouse, col dito o con `Invio` (`Esc`
rifiuta). Uno script scritto dal modello, mostrato per intero, si conferma sempre, col mouse o la tastiera. Leggilo
prima di confermare: gira con tutti i tuoi permessi. Quello che il programma sa annullare si annulla dal suo menu
*Modifica*; le finestre per salvare i file si aprono nel programma. Jarvis funziona solo nella pagina aperta dal
programma.

Le scelte qui sotto stanno in **Opzioni**, sopra il pulsante Jarvis. Gli «Appunti per Jarvis» di una scena, che nel
costruttore scrivi tu, non si vedono: lui li usa per raccontarla.

- **Microfono**: a tasto (`J`, il pulsante col mouse, o il dito fermo sopra) oppure sempre in ascolto.
- **Lingua**: italiano, inglese, spagnolo, francese, tedesco o arabo; risponde in quella qualunque lingua parli.
- **Voce**: modello completo, economico o **conversazione continua**, scelto col pulsante prima di avviarlo. Nella
  conversazione continua (GPT-Live) il microfono è sempre aperto, si può interrompere parlando e si sceglie la voce;
  costa di più e si chiude dopo dieci minuti di silenzio.
- **Foto** e **Registra** (anche a voce): immagini e filmato della presentazione con la tua voce e la sua,
  salvati in `virtualp/registrazioni` nella cartella del progetto. Il browser cattura solo dopo un clic o un
  tasto, quindi se lo chiedi a voce compare **Avvia**. Quando il browser lo chiede, scegli la scheda della
  presentazione. Nell'audio del filmato non ci sono i suoni dei video e della lettura ad alta voce.
- Con gli altri due modelli Jarvis si chiude dopo cinque minuti di silenzio; OpenAI chiude una conversazione dopo un'ora. Mentre è acceso,
  le frasi vocali fisse sono sospese.

**Cosa esce dal computer con Jarvis**: l'audio della stanza, i testi della presentazione, la schermata quando la
guarda e ciò che legge del progetto e del database, così com'è (nomi, testi, documenti, coordinate, nomi dei file),
inviati a OpenAI e pagati a consumo sulla tua chiave. Con la traduzione accesa, anche la tua voce mentre parli al
pubblico. La chiave
resta nel programma; il browser riceve solo un segreto di breve durata.

## Cosa si scarica, cosa resta sul computer

Il server risponde solo su `127.0.0.1`; webcam e microfono sono elaborati sul tuo computer (tranne con
Jarvis, qui sopra). Il modello vocale italiano (47 MB, Vosk, Apache 2.0) si scarica quando scegli **Scarica la
voce**.

Mappe e ricerche partono solo quando le usi, e i servizi vedono il tuo indirizzo di rete e ciò che chiedi: i nomi dei
luoghi vanno a OpenStreetMap (Nominatim), le zone guardate a OpenFreeMap, Mapterhorn (rilievo) ed EOX (satellite), i
dintorni e le immagini a Wikipedia e Wikimedia Commons. Il satellite è EOxCloudless: **solo per usi non commerciali**.
Le fonti restano scritte sulla mappa: lasciale visibili.

Le presentazioni stanno nella
cartella `.ppg.files` del progetto, in `virtualp/`; senza le azioni di Jarvis che confermi, il plugin i tuoi dati
li legge soltanto.

Licenza GPL-2.0-or-later; vedi [THIRD-PARTY.md](THIRD-PARTY.md) per ciò che viaggia con il plugin.
