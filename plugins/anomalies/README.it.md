# Mappa delle anomalie

*[English](README.md)*

Un plugin di [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry) 2.2.0 o successivo.

Legge i livelli di evidenza che gli altri plugin pubblicano nel registro dei livelli del programma: le mappe dei crop
mark di Sentinel-2, le griglie geofisiche georeferenziate e il rilievo relativo del DEM. Li incrocia su una griglia.
Per ogni fonte calcola uno z-score robusto (tolto il fondo, `(r - mediana) / (1.4826 MAD)`). Una fonte vede qualcosa
dove il punteggio supera la soglia (z >= 2), allargata della sua tolleranza di posizione. I livelli di uno stesso
gruppo contano come un voto solo. Il plugin calcola poi una concordanza pesata per bersaglio, muri o fossati.
Un'anomalia è un insieme di celle dove almeno due fonti concordano e la concordanza è almeno 0,5. Tutte le soglie si
possono cambiare.

* I file vanno in `<dati del chunk>/anomalies/<mappa>/`:
  * `concordance.tif`: muri e fossati, float32.
  * `count.tif`: quante fonti concordano.
  * `support.tif`: quante fonti coprono la cella.
  * `sources.tif`: quali gruppi concordano, un bit per gruppo.
  * `anomalies.gpkg`: i poligoni, con concordanza, fonti e verifica con i carotaggi.
* La concordanza torna nel registro come livello derivato.
* I carotaggi vengono da un livello di validazione del registro. Un carotaggio è positivo se incontra un'unità
  archeologica entro 2 m di profondità; la profondità si può cambiare. Il plugin dà la tabella di confusione (VP, FP,
  FN, VN, precisione, richiamo) e la stessa tabella per ogni fonte.
* I poligoni si vedono sulla vista nel livello *Anomalie concordanti*, e ogni mappa è una voce dell'albero del
  progetto.
* Il pannello regola per ogni livello soglia, peso, tolleranza e segni. Sceglie l'area: l'unione dei livelli,
  l'estensione del DEM o dell'ortofoto, oppure un poligono disegnato in pianta. Sceglie anche le maschere (per
  esempio, depositi oltre 0,5 m).
* Le anomalie termiche e gli indici multispettrali del programma si possono aggiungere come evidenza. Sono proposti
  non spuntati.
* Niente va sul sito web se l'utente non lo sceglie esplicitamente, dopo un avviso: le anomalie mostrano siti non
  scavati, e pubblicarle può favorire scavi clandestini.
* Da riga di comando: `ppg plugin anomalies layers|run|list|export|site|remove PROGETTO.ppg ...`. `run` accetta
  `--area` (union, products, `drawing:<id>` o `x0,y0,x1,y1`) e `--masks`. `site MAPPA on` pubblica solo con `--yes`.

Licenza GPL-2.0-or-later.
