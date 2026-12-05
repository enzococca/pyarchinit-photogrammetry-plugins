# Roboflow

*[English](README.md)*

Un plugin di [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry)
(1.5.1 o successivo): gli oggetti che un modello [Roboflow](https://roboflow.com) riconosce - uno addestrato da te
sui tuoi scavi (frammenti ceramici, pietre, ossa, tessere...) o uno pubblico di Roboflow Universe - trovati
nell'ortofoto del chunk, o in un raster qualsiasi che il calcolatore raster legge, tassello per tassello.

Il plugin non ha bisogno di nulla oltre al programma: le richieste usano `urllib` di Python, quindi si installa anche
nell'applicazione impacchettata.

## Dove vanno i tasselli

| Server | Cosa succede ai tasselli |
|---|---|
| `https://serverless.roboflow.com` (predefinito) | Inviati ai server di Roboflow; ogni tassello consuma crediti dell'account. Il pannello lo dice, e una ricerca di più di 50 tasselli chiede prima conferma (`--yes` da riga di comando) |
| `http://localhost:9001`, o un dispositivo della rete locale | Il [server Roboflow Inference](https://inference.roboflow.com) (Docker) su questo computer o sul campo: i tasselli **non escono dalla rete locale**. Da usare per dati di scavo non pubblicati, o legati ad accordi con le autorità |
| Un deployment dedicato (`https://<nome>.roboflow.cloud`) | Come il serverless, su una GPU riservata |

## La API key

La chiave del workspace Roboflow (*Workspace settings > API keys*) si scrive nel pannello, dove resta **solo per la
sessione**, oppure si legge dalla variabile d'ambiente `ROBOFLOW_API_KEY`. Il plugin non la salva mai - né nel
progetto, né nelle impostazioni, né nel record di una ricerca, né nel log - e la toglie da ogni messaggio di errore.
Da riga di comando si legge solo da `ROBOFLOW_API_KEY`, mai dagli argomenti.

## Una ricerca

* **cosa**: un modello, `progetto/versione` (rilevamento oggetti o segmentazione di istanze - un modello di
  classificazione dice che cos'è un tassello intero, non dove, e viene rifiutato), oppure un Workflow,
  `workspace/workflow`, con il nome del suo input immagine;
* **il raster**: l'ortofoto, o un raster qualsiasi del chunk;
* **dove**: tutto il raster, un poligono che disegni, o la parte visibile nella vista 2D;
* la **confidenza minima** (0,40), le **classi** da tenere (tutte se vuoto), l'**area** minima e massima;
* la **risoluzione**: quella delle immagini con cui il modello è stato addestrato, così gli oggetti hanno la
  dimensione che conosce (automatica: quella del raster, non più fine di 1 cm/px);
* i **tasselli**: 512, 640 (predefinito), 800 o 1024 px, sovrapposti di 128 px.

Un oggetto tagliato dal bordo di un tassello viene unito alla sua altra parte del tassello vicino, classe per classe
(per i riquadri, il riquadro che li contiene entrambi); i doppioni vengono scartati, tenendo il punteggio migliore.

## Che cosa dà una ricerca

| | |
|---|---|
| **Il layer** `roboflow: <nome>` | Gli oggetti colorati per classe, ciascuno con numero, classe, punteggio e area; ridisegnato su ogni raster che la vista mostra; una proposta eliminata nella vista (*Seleziona* e Canc) esce anche dalla ricerca |
| **US** | Le proposte (quelle selezionate nella vista, quelle non ancora US, o tutte; di una classe o di tutte) diventano US del chunk, del tipo scelto (US, USM...), con `roboflow_class`, `roboflow_score`, `roboflow_model`, `roboflow_run` come attributi: nel collegamento dal vivo con QGIS, numerate da *Proponi US e rapporti*, nelle schede US di PyArchInit; una sola voce di *Modifica > Annulla* per tutte |
| **Classi della nuvola densa** | I punti dentro le proposte (in pianta) prendono una classe per ogni classe del modello, `roboflow: <classe>` (codici da 200); i punti classificati a mano tengono la loro |
| **GeoPackage** | Le ricerche scelte, un layer ciascuna (`MULTIPOLYGON`: `n`, `label`, `score`, `kind`, `area_m2`, `tile`) |
| **La maschera** | Gli oggetti numerati in un GeoTIFF che il calcolatore raster trova da solo; con il programma 2.2.0 o successivo anche nel registro dei layer, colorata per classe, per il sito web del rilievo |
| **Invia a Roboflow** | I tasselli dove il modello è stato incerto (un oggetto sotto un punteggio, 0,6 di default), quelli dove ha trovato qualcosa, o tutti, riletti esattamente come il modello li ha visti, in un progetto Roboflow (`workspace/progetto`, `train`/`valid`/`test`) in un batch con il nome della ricerca: etichettali là, addestra una nuova versione del modello, rilanciala qui |

## Riga di comando

```bash
export ROBOFLOW_API_KEY=...            # mai sulla riga di comando stessa
ppg plugin roboflow status [--server URL]
ppg plugin roboflow detect PROGETTO cocci-scavo/3 [--server http://localhost:9001] [--resolution 0.005]
                          [--tile 640] [--threshold 0.4] [--classes coccio,osso] [--area X0,Y0,X1,Y1]
                          [--min-area M2] [--max-area M2] [--name NOME] [--units] [--yes] [--json]
ppg plugin roboflow detect PROGETTO mio-workspace/cocci --workflow [--image-input image]
ppg plugin roboflow list PROGETTO [--json]
ppg plugin roboflow export PROGETTO OUT.gpkg [--run NOME]
ppg plugin roboflow upload PROGETTO RICERCA mio-workspace/cocci [--which unsure|found|all] [--unsure 0.6] [--split train]
ppg plugin roboflow remove PROGETTO RICERCA
```

## Test

`pytest -q tests` con pyarchinit-photogrammetry installato: un server Roboflow finto su 127.0.0.1 risponde come l'API
ospitata (modelli, segmentazione, Workflow, upload, errori e server occupati); i test non vanno mai in rete.

Licenza: GPL-2.0-or-later. Autore: Enzo Cocca. Roboflow è un servizio di Roboflow, Inc.; questo plugin non è
realizzato né approvato da Roboflow, e il suo uso è soggetto ai termini di Roboflow e alla licenza di ciascun modello.
