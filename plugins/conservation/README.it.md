# Conservazione

Un plugin di [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry) (1.7.8 o successivo):
la mappatura del degrado sui prospetti del programma.

* **Lessico**: i termini del glossario ICOMOS-ISCS *Illustrated glossary on stone deterioration patterns* (2008) sono
  i codici (`ISCS.CRACK`, `ISCS.CRACK.HAIR_CRACK`, `ISCS.ALVEOLIZATION`, ...); i 27 termini della UNI 11182:2006 ne
  sono il volto italiano, ognuno collegato al termine o ai termini ICOMOS-ISCS corrispondenti (il collegamento è del
  plugin: non esiste una tabella ufficiale); i sintomi delle murature e strutturali che nessuno dei due glossari ha
  (fuori piombo, spanciamento, perdita di malta, pietre smosse, giunto aperto) sono termini locali, segnalati come
  tali; gli interventi seguono le famiglie della EN 15898. I nomi sono quelli dei glossari, le definizioni di una riga
  sono parafrasi del plugin con la fonte. Un progetto può aggiungere i suoi termini.
* **Legenda**: colori e retini sono quelli predefiniti del plugin - nessuna norma li prescrive - e si cambiano per
  progetto; vengono scritti anche come stili di QGIS.
* **Campagne**: un rilievo di una faccia (un prospetto del programma) in una data, con il rilevatore, il metodo e le
  classi EN 16096 di condizione e di urgenza scelte dal rilevatore; la classe di raccomandazione dell'intero oggetto una
  volta per data.
* **Elementi**: aree di degrado, lesioni come linee con la loro apertura, interventi, note - disegnati sul prospetto
  nei suoi metri (u, v), con estensione, intensità, le foto che li vedono e le unità stratigrafiche su cui stanno; nel
  mondo vengono adagiati sulla superficie attraverso il rilievo del prospetto.
* **Muri tracciati in pianta** (0.3.0, programma 2.0.0 o successivo): un prospetto lungo un muro tracciato in pianta
  (il prospetto del programma che segue una spezzata negli angoli) è una faccia come le altre - campagne, elementi,
  tavole e tabelle nelle sue (u, v), un elemento a cavallo di un angolo misurato sulla faccia; nel GeoPackage 3D gli
  elementi seguono la traccia attorno all'angolo (infittiti prima di essere posati); nell'IFC il muro di appoggio è
  quello del plugin murature del tratto che tiene la maggior parte di ogni elemento quando la faccia è di un suo muro
  (un elemento a cavallo di un angolo viene detto), altrimenti una fascia lungo la traccia, a facce attorno a ogni
  angolo, con lo spessore ridotto (e detto) dove dietro un angolo
  si ripiegherebbe; un rilievo successivo si costruisce sulla stessa griglia (stesso riferimento e stessa mappa di
  `u`).

* **Nell'IFC del progetto** (0.4.0, programma 2.2.0): le campagne entrano in *File > Esporta > IFC del progetto
  (IFC 4.3)* del programma (`ppg ifc-project`); i loro elementi aderiscono al muro già nel file (quello del plugin
  *Murature*, per il suo GlobalId, altrimenti il muro che li contiene dove sono) e un sostitutivo
  (`PyArchInit_StandIn`) si scrive solo se nessun muro regge il paramento; un `IfcGroup` per campagna. Il file IFC 4.3
  del plugin lo scrive il programma, con gli stessi GlobalId (come prima con un programma più vecchio). Il set ora si
  chiama `PyArchInit_Conservation` (era `Pset_PyArchInit_Conservation`: `Pset_` è di buildingSMART).
* **Confronto**: due campagne della stessa faccia - nello stesso chunk, o un rilievo successivo in un altro chunk il
  cui prospetto è costruito sullo stesso riferimento (`compare.ensure_elevation`, anche lungo un muro tracciato in
  pianta) - per termine l'area guadagnata e persa,
  le lesioni nuove, più lunghe o più larghe, le aree trattate che mostrano di nuovo degrado, il cambiamento di colore
  dell'ortofoto in CIELAB (`change.tif`) e, con due rilievi, il cambiamento del rilievo (`relief_change.tif`, cm);
  tabelle e una pagina PDF in `<prospetto>/compare_<A>_<B>/`. I due chunk devono essere già allineati dal programma
  (*Allinea chunk*): il plugin lo verifica (marker sulle due facce entro 1 cm, altrimenti uno spostamento delle
  ortofoto per correlazione di fase sotto 2 px) e altrimenti rifiuta, senza scrivere niente.
* **Prospetti di restauro** (0.5.0, programma 1.7.8): su un solo disegno del muro le pietre originali (quelle del plugin
  *Murature*, sul rilievo precedente), le parti restaurate e quelle perse fra due rilievi in due chunk allineati, e le
  ipotesi ricostruttive come contorni tratteggiati (con le epoche da *Blender ed EMtools* 0.5.0). *Restauro: proponi*
  trova le parti restaurate e perse dai due rilievi, come proposte da accettare o scartare; *Prospetto di restauro*
  scrive la tavola A3, un DXF con un layer per stato, la tabella delle aree e una relazione A4 con il metodo. Se
  l'allineamento dei due rilievi non si può verificare (a distanza di anni, senza marker in comune, il muro rifatto) il
  plugin dice quanto i due rilievi concordano e quale soglia serve, e va avanti solo se l'operatore lo accetta: la
  relazione lo scrive.
* **Legenda di una vista stampata** (programma successivo alla 2.5.1): su una tavola di *Stampa vista...* le aree, le lesioni
  e gli interventi hanno il nome del loro termine, non il codice, e le parti restaurate e perse stanno fra gli stati del
  restauro. La spunta *Mostra originale e ipotesi sul prospetto* (all'inizio spenta) mostra nella vista anche le pietre
  originali e le ipotesi ricostruttive, così la tavola ha i quattro stati. Le pietre sono quelle che *Prospetto di
  restauro* propone per prime. Con un programma precedente la spunta non c'è e non cambia niente.

* **Sito web** (0.2.0, programma 1.10.0 o successivo): quando il programma costruisce il sito web di un rilievo
  (*File > Esporta > Sito web*, `ppg web build`), il livello *Degrado* sulla pianta (le aree di degrado con i colori
  della legenda del progetto, una spunta per termine; su un muro il tratto che ciascuna copre lungo la traccia della
  faccia, su un pavimento l'area stessa) e le schede *Degrado: riepilogo* (per campagna e termine: elementi,
  estensione, quota della faccia) e *Campagne di conservazione* (data, metodo, quota della faccia con degrado, lesione
  più aperta, classi EN 16096; il rilevatore non è pubblicato). Il programma li porta nel sistema del sito (locale di
  default) e ripulisce ogni testo. Dove l'aggancio del sito del programma dice il sistema del sito (`site_hook` 2) le
  aree vanno sui disegni dei loro prospetti, nei loro (u, v), con le quote in quelle del sito, e le parole nelle due
  lingue. Niente con un programma più vecchio.

La guida: [Conservazione](https://enzococca.github.io/pyarchinit-photogrammetry/it/plugins/conservation/) (il sorgente
è in `docs/` qui finché non passa nella documentazione del programma; la tabella della legenda la genera
`scripts/legend_table.py`). `proof/run_proof.py` fa girare i rilevatori, una campagna, gli esiti e l'IFC su un
prospetto vero e scrive un `LEGGIMI.md` con i numeri e i tempi; copia prima il progetto e non scrive mai
l'originale.

Il plugin scrive solo `chunk.meta["conservation"]` e i file sotto `<dati del chunk>/conservation/<prospetto>/`.

Licenza: GPL-2.0-or-later.
