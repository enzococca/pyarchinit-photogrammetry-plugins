# Geoarcheologia

*[English](README.md)*

**[Guida d'uso](https://enzococca.github.io/pyarchinit-photogrammetry/it/plugins/geoarchaeology/)**: i dati da raccogliere, come compilare le tabelle CSV, i passi nel programma, come leggere i risultati.

Plugin di [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry)
(1.3.3 o successiva): i log di trivellate manuali, carotaggi meccanici e sezioni di scavo
trasformati in superfici e in un modello 3D dei depositi, sullo stesso terreno del rilievo
fotogrammetrico (il DEM e l'ortofoto del chunk).

* **Sondaggi** da CSV: una tabella dei collari (id, x, y nel sistema di riferimento del chunk, quota
  della bocca, profondità) e una degli intervalli (id, da e a in metri dalla bocca, l'unità - un
  numero di US o un'unità litologica -, descrizione, colore, litologia), oppure una tabella sola con
  entrambi. Nomi delle colonne in italiano o in inglese come si scrivono sul campo
  (`Sigla sondaggio`, `Quota s.l.m. (m)`, `Codice US`, `US n.`, `Da (cm)`... oppure `Hole ID`,
  `Elevation (m a.s.l.)`, `From (cm)`, `Context No.`...), unità di misura convertite; un nome che il
  campo lo indovina soltanto (`codice`, `h`, `tetto`/`letto` con dentro delle quote, distinte dalle
  profondità in base ai valori) viene preso quando non c'è niente di più chiaro, e viene segnalato.
  Separatore virgola, punto e virgola o tabulazione; numeri letti nel contesto del file (punto o
  virgola decimale, separatori delle migliaia); un file separato da virgole con virgole decimali
  senza virgolette viene ricomposto dove si può fare in un modo solo. Gli intervalli si possono dare
  anche in quote (`quota_tetto`, `quota_letto`). Colori come notazioni Munsell (anche `2,5Y 5/2`),
  `#rrggbb`, `r,g,b` o a parole in italiano o in inglese (`bruno rossastro`,
  `light yellowish brown`). Codici delle unità confrontati in una forma sola (`US 1`, `US1`, `us 1`
  e, quando un solo tipo ha quel numero, `1`), mostrati come sono scritti più spesso. I collari senza
  quota la prendono dal DEM; quelli che l'hanno vengono confrontati con esso. Sovrapposizioni, vuoti,
  unità fuori ordine, righe e colori lasciati fuori vengono segnalati, con le righe dei file.
* **Ordine delle unità** dai log (un'unità sopra un'altra in un sondaggio sta sopra di essa, i
  disaccordi vanno alla maggioranza), oppure dato a mano.
* **Unità archeologiche ed esito dei sondaggi** (dalla 0.3.0, *Unità archeologiche...*,
  `ppg plugin geoarchaeology archaeological scavo.ppg US3,US5 --max-depth 2`): le unità spuntate sono
  archeologiche, le altre naturali o sterili; un'unità importata dopo resta non valutata. Un sondaggio è
  *positivo* quando incontra un'unità archeologica con il tetto entro la profondità massima (2 m dalla
  bocca per difetto: i ritrovamenti più profondi non contano contro una prospezione di superficie),
  *negativo* quando tutte le unità fino a quella profondità sono valutate non archeologiche e il log
  la copre senza vuoti, *sconosciuto* quando un'unità entro quella profondità non è valutata, il log ha un vuoto o il
  log o il foro si fermano prima (una trivellata di 0,5 m non dice nulla dei 2 m). Il pannello riporta i
  conteggi e le unità non valutate; un nome di unità sbagliato nel comando viene rifiutato e non cambia
  nulla.
* **Il registro dei layer** (dalla 0.3.0, con il programma 2.2.0 o successivo): i sondaggi entrano nel
  registro del progetto come `geoarchaeology:validation`, un insieme di punti (ruolo `validation`, il
  file `geoarchaeology/validation.geojson` nella cartella del chunk, nel sistema del chunk) con id, x, y,
  profondità, esito, profondità della prima unità archeologica e unità incontrate: la carta delle
  anomalie verifica su di essi le sue anomalie. I punti non vengono mai proposti al sito web pubblico.
  Ogni superficie di contatto e ogni spessore (e le superfici del modello implicito) entrano come layer
  di contesto, che il sito web e la calcolatrice raster possono usare. Il file e i record seguono i
  sondaggi, i flag e le superfici, e se ne vanno con loro; con un programma più vecchio non cambia nulla.
* **Colonne stratigrafiche**: un sondaggio con le sue descrizioni, oppure un pannello di più
  sondaggi su un asse comune delle quote con i tetti della stessa unità collegati; le unità nel
  loro colore (il colore Munsell del log quando c'è) con il retino della litologia nominata
  (argilla, limo, sabbia, ghiaia, pietre, mattone crudo, cenere, torba, organico: prima la colonna
  della litologia, poi la descrizione, e decide il nome principale - `ghiaia sabbiosa` è ghiaia,
  `sandy gravel` anche); SVG e PNG con matplotlib, un pannello in un file suo (`colonne_S1-S2-S3`).
* **Superfici di contatto per kriging**, scritto in NumPy: per il tetto di ogni unità il
  semivariogramma sperimentale, un modello sferico, esponenziale o gaussiano con effetto pepita
  adattato ai minimi quadrati pesati (pesi di Cressie), kriging ordinario o kriging universale con
  una deriva lineare (un contatto che pende attraverso il sito). Con `auto` un modello o una
  deriva non vincono per un guadagno trascurabile dell'errore leave-one-out: fra quelli entro il 5 %
  dell'errore minore si prende il più stabile (sferico, esponenziale, senza deriva prima che con,
  gaussiano per ultimo), e ogni modello provato viene riportato con il suo errore. La varianza di
  kriging è la seconda banda; inverso della distanza sotto i 5 sondaggi. Un sondaggio che finisce
  sopra un contatto tiene il contatto sotto il proprio fondo. Sulla griglia del DEM (o con una
  cella data), NaN fuori dall'inviluppo dei sondaggi più un margine.
* **Ogni contatto nel suo modo**: per *quota* (un contatto con una forma sua: il suolo naturale
  sotto un tell, un piano sepolto) o per *profondità* dal terreno, appesa al DEM (un contatto che
  segue il terreno: la base dell'humus, gli strati drappeggiati su un rilievo). Il modo `auto`,
  predefinito, prende la profondità quando le profondità del contatto variano fra i sondaggi meno
  della metà delle sue quote (la dispersione attorno a un piano), la quota altrimenti; il modo si
  può fissare per alcune unità (`--mode auto,US2=depth,US5=elevation`, il campo *Per unità* del
  dialogo, `modes={"US 2": "depth"}`). Il registro dice il modo di ogni contatto e perché.
* **Pila coerente**: dove due contatti si incrociano cede quello con la varianza di kriging
  maggiore (in ogni colonna la regressione pesata sulle varianze che tiene i contatti in ordine:
  un suolo naturale ben determinato non viene spinto giù da un contatto incerto sopra di esso);
  nessuno sale sopra il terreno (il DEM). Un'unità che manca in un log manca anche intorno: i
  sondaggi votano la sua presenza con l'inverso della distanza, e dove vincono quelli senza e i
  due contatti non distinguono uno spessore da nessuno (sotto due deviazioni standard del loro
  kriging) il suo tetto e la sua base sono una sola superficie; niente unità sottili spurie fra i
  sondaggi. Le celle spostate vengono contate (abbassate al terreno, abbassate da un contatto
  sopra, alzate da uno sotto) e la correzione è la terza banda (positiva abbassata, negativa
  alzata). **Spessori** (isopache) fra contatti consecutivi, con il volume sommato sulle celle col
  DEM (quelle dove il terreno è la superficie dei collari sono riportate a parte) e dove l'unità
  manca.
* **Sezioni** lungo una traccia disegnata sull'ortofoto o sul DEM (il disegno del programma,
  prestato al plugin: due o più vertici, doppio clic o Invio per finire), digitata, o per i sondaggi
  scelti: il profilo del terreno e di ogni
  contatto, le unità colorate fra di essi, i sondaggi entro una distanza proiettati sulla traccia
  con i loro log e la distanza dalla traccia; in scala (scelta per un foglio A0 quando non data,
  come le sezioni del programma) con un'esagerazione verticale; SVG, PNG, DXF (coordinate di
  sezione, unità come campiture del loro colore) e CSV del profilo. Dove matplotlib non sa scrivere
  SVG o PDF (l'applicazione desktop fino alla 1.3.0 ha solo il backend del PNG), sezioni e colonne
  vengono scritte solo in PNG, e il plugin lo dice.
* **Modello 3D delle unità**: un solido chiuso per unità fra il suo tetto e il tetto dell'unità
  sotto (l'ultima fino a un fondo: il fondo più basso dei sondaggi, tenuto un margine - il 5 %
  della loro altezza - sotto il tetto più basso dell'ultima unità, perché il solido non abbia
  buchi), costruito sulla griglia come il programma costruisce i proxy delle unità stratigrafiche;
  un'unità il cui codice corrisponde a US disegnate nel chunk viene ritagliata sui loro poligoni.
  Un PLY per unità (doppia precisione, colorato), un OBJ con un oggetto e un materiale per unità, i
  volumi per unità in un CSV (sulle celle col DEM, le altre nelle loro colonne). Alla fine le unità
  si vedono insieme nella vista 3D del programma, ognuna nel suo colore (`unita_vista.ply`, se si
  vuole separate in verticale); il pannello le fa rivedere, apre la cartella del modello o fa delle
  unità il modello di un nuovo chunk del progetto (*Apri come modello di un nuovo chunk*), dove il
  pulsante *Taglia* della vista 3D del programma le taglia e chiude ogni unità sul taglio nel suo
  colore.
* **Il modello implicito, su richiesta** (LoopStructural, MIT, in un processo separato; vedi sotto): il terreno come
  campi scalari in 3D invece che superfici z(x, y). Che cosa aggiunge: tagli e riempimenti come documenti di scavo
  (una fossa o un fossato attraversano gli strati, con il contorno della US disegnata, un fondo che passa per ogni
  base misurata, il volume come intervallo fra fondo piatto, a conca e a V), pareti sottosquadro dalle righe segnate
  `wall`, contatti visti in pochi sondaggi che prendono la forma degli strati intorno, contatti e giaciture da file
  CSV, le quote del programma con il numero di una US. Dove i sondaggi senza un'unità prevalgono su quelli che l'hanno, l'unità non c'è, con la stessa regola del kriging. Superfici, solidi, volumi accanto a quelli del kriging sulle stesse celle,
  sezioni, esportazioni e QGIS passano per gli stessi prodotti. Il kriging resta il metodo predefinito: sugli strati
  semplici è buono come l'implicito o migliore, e il leave-one-out dei due metodi è mostrato affiancato. Scheda
  *Implicito* del pannello, con lo stato di ogni passo (LoopStructural, segni, modello, verifica).
  * *Discordanze*: la base di uno strato segnata come erosiva (l'unità riempie ciò che ha eroso: ogni unità più
    antica finisce alla sua base, una superficie calcolata sul primo contatto più antico di ogni sondaggio sotto di
    essa) o in onlap (poggia sull'unità più antica sotto); le serie si dividono lì. Senza segni il modello è quello di
    prima.
  * *Faglie*: una traccia disegnata sulla pianta, l'inclinazione, il lato della linea verso cui immerge, il rigetto
    (o stimato dai contatti dei due lati) e la più antica unità che la sigilla. Il tetto si sposta in blocco; tagli e
    riempimenti non vengono spostati. *Che cosa taglia che cosa* (letto da LoopStructural) è confrontato con la
    colonna, solo con avvisi.
  * *Verifica dei dati*: lo scarto del modello a ogni contatto (metri in verticale) e l'angolo a ogni giacitura (i
    punti della base di un'erosione come righe a sé, *base erosiva*; in una serie fagliata anche il tetto), e le
    righe che LoopStructural ha scartato, in una tabella accanto al leave-one-out dell'unità, in
    `implicit/verification.csv` (*Esporta CSV...*), nel resoconto e come layer `scarti_modello` per QGIS (le faglie come
    `faglie`).
  * *Solutore*: automatico per impostazione (il solutore nativo di loop-interpolation se lo hai installato,
    altrimenti quello Python, come prima; un calcolo nativo che fallisce viene rifatto in Python e il resoconto dice quale ha lavorato),
    elementi di ogni campo (20000 per impostazione) e una precisione facoltativa in metri (`position_tolerance`: il
    solutore si ferma quando le superfici sono note entro quella; solo col solutore Python, e limita l'errore del
    solutore, non quello del modello). *Prova i solutori* misura i due solutori su un campo sintetico e il resoconto
    mostra tempo e memoria di picco.
* Il pannello *Geoarcheologia* (con il programma 1.3.4 un pannello a sé accanto all'area di lavoro, da *Vista > Pannelli*; prima una scheda del dock del progetto): sondaggi, superfici e sezioni in tre
  tabelle, i sondaggi come layer di punti della vista (id, quota, profondità, unità), una superficie
  (la quota, la varianza o la correzione - questa su una rampa divergente attorno a zero, celle
  abbassate e alzate distinte) o uno spessore sopra l'ortofoto o il DEM con palette e opacità, una
  sezione per i sondaggi nell'ordine in cui sono stati scelti, le tracce delle sezioni come layer
  (sondaggi e tracce ridisegnati su ogni raster che la vista mostra),
  le esportazioni, il progetto QGIS (superfici, sondaggi e sezioni; anche per un chunk in un sistema
  locale). *File > Esporta > Dai plugin > Sondaggi e superfici geoarcheologiche (GeoPackage)*.
* `ppg plugin geoarchaeology import|list|order|archaeological|surfaces|section|model|model-chunk|logs|implicit|implicit-data|implicit-mark|implicit-fault|implicit-verification|implicit-status|implicit-install|implicit-benchmark|export|remove PROGETTO ...`;
  `ppg plugin geoarchaeology help` stampa le opzioni di ogni comando.

```bash
pip install "ppg-geoarchaeology @ git+https://github.com/enzococca/pyarchinit-photogrammetry-plugins#subdirectory=plugins/geoarchaeology"
ppg plugin geoarchaeology import scavo.ppg collari.csv intervalli.csv
ppg plugin geoarchaeology surfaces scavo.ppg --model auto --trend auto --mode auto
ppg plugin geoarchaeology surfaces scavo.ppg --mode "auto,US2=depth,US5=elevation"
ppg plugin geoarchaeology section scavo.ppg --through S1,S4,S7 --exaggeration 5
ppg plugin geoarchaeology section scavo.ppg --coords "500100,4500800;500180,4500860"
ppg plugin geoarchaeology logs scavo.ppg S1 S2 S3 S4
ppg plugin geoarchaeology model scavo.ppg
ppg plugin geoarchaeology model-chunk scavo.ppg
ppg plugin geoarchaeology export scavo.ppg geoarcheologia.gpkg
```

Una tabella dei collari e una degli intervalli:

```text
sondaggio;x;y;quota;profondita
S1;500102,5;4500803,1;101,25;4,2
S2;500130,0;4500811,7;;3,6

sondaggio;da;a;us;descrizione;colore
S1;0;0,3;1;humus;10YR 3/2
S1;0,3;1,6;2;limo sabbioso;10YR 5/4
S1;1,6;4,2;3;argilla grigia;2.5Y 5/2
```

Tutto sta in `chunk.meta["geoarchaeology"]` e in `<dati del chunk>/geoarchaeology/` (`sources/`
le tabelle lette, `sondaggi.gpkg` sondaggi, intervalli e sezioni, `surfaces/`, `sections/`,
`logs/`, `model/`, `implicit/`). Nessuna dipendenza oltre a quelle del programma (NumPy, SciPy, rasterio,
shapely, ezdxf, matplotlib con l'interfaccia; colour-science per i colori Munsell quando c'è).

## Come gira LoopStructural

LoopStructural e quello che gli serve (pandas, scikit-image, scikit-learn) non vengono mai importati dal programma: ogni
modello gira in un processo separato (`implicit_worker.py`, avviato per percorso), con i dati in una cartella di lavoro e i
risultati sostituiti solo alla fine, così un errore o un annullamento lasciano il modello attuale com'è. Il Python che lo
esegue è

* il Python del programma, se LoopStructural vi è installato;
* altrimenti un ambiente che il plugin crea su richiesta con [uv](https://github.com/astral-sh/uv) (Python 3.12, circa
  300 MB, nella cartella dei dati del plugin, `PPG_GEOARCH_LOOP_ENV` per metterlo altrove): il pulsante *Installa
  LoopStructural* o `ppg plugin geoarchaeology implicit-install`. L'applicazione impacchettata funziona così.

VTK resta fuori (`--no-deps`): LoopStructural lo usa solo per disegnare, e il worker mette un segnaposto al posto di pyvista.
LoopStructural 1.12 è fissato con loop-common 0.2 e loop-interpolation 0.3. Il solutore nativo
(`loop-interpolation-core`, l'extra `loop-interpolation[native]`) non si installa mai da solo: *Installa il solutore
nativo* (o `implicit-install --native`) lo aggiunge all'ambiente del plugin, solo da wheel (macOS, Linux x86-64 e
aarch64, Windows x64). Il pulsante non compare su Windows ARM64, che non ha la wheel, né quando LoopStructural è nel
Python del programma, che il plugin non modifica; se fallisce l'ambiente resta com'era. Un ambiente installato dalla
0.3.x (LoopStructural 1.10) non si usa: il pannello chiede di installare di nuovo LoopStructural (un clic, aggiorna
l'ambiente sul posto) e fino ad allora il modello si costruisce come prima, senza verifica dei dati, rapporti,
discordanze, faglie e solutore nativo. Se dopo la costruzione i layer per QGIS non si possono scrivere, il modello resta
e un avviso dice perché. Su un campo sintetico di 100000 elementi ha preso qui circa un quarto del tempo e della memoria del solutore
Python; `implicit-benchmark` lo misura sul tuo computer.

```bash
ppg plugin geoarchaeology implicit-install
ppg plugin geoarchaeology implicit-install --native
ppg plugin geoarchaeology implicit-data scavo.ppg --contacts contatti.csv --orientations giaciture.csv
ppg plugin geoarchaeology implicit-mark scavo.ppg --unconformity US4=erode --unconformity US6=onlap
ppg plugin geoarchaeology implicit-fault scavo.ppg F1 --trace "x1,y1;x2,y2" --dip 60 --side destra --sealed-by US2
ppg plugin geoarchaeology implicit scavo.ppg --solver auto --elements 40000 --precision 0.01
ppg plugin geoarchaeology implicit-verification scavo.ppg scarti.csv
ppg plugin geoarchaeology implicit-benchmark
ppg plugin geoarchaeology implicit-status scavo.ppg
```

Licenza: GPL-2.0-or-later.
