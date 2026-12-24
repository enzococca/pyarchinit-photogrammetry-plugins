# Plugin di pyarchinit-photogrammetry

*[English](README.md)*

I plugin di [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry)
(dalla 1.1) e il loro indice, `index.json`, che il programma legge in *Strumenti > Plugin* e con
`ppg plugins available`.

| Plugin | Cosa fa |
|---|---|
| [`geoarchaeology`](plugins/geoarchaeology) - Geoarcheologia | Sondaggi, carote e sezioni di scavo (CSV di collari e intervalli) sul rilievo: colonne stratigrafiche, superfici di contatto e spessori per kriging (variogramma adattato ai minimi quadrati pesati, kriging ordinario o universale, la varianza di kriging; IDW con pochi sondaggi), sotto il DEM e in ordine; sezioni disegnate sulla vista o per i sondaggi, con i log proiettati; modello 3D delle unità con i volumi, ritagliato sulle US disegnate; GeoPackage, GeoTIFF, DXF, PLY/OBJ, CSV, nel progetto QGIS |
| [`geophysics`](plugins/geophysics) - Geofisica | Griglie geofisiche - magnetometria, resistività, time slice GPR, EM - importate da Surfer GRD, XYZ/CSV, GeoTIFF o cartelle di slice, georeferenziate con i marker o le coordinate dei picchetti, filtrate (despike, destripe, passa-alto, clip, riempimento), sovrapposte a ortofoto e DEM con opacità, esportate in GeoTIFF, Surfer GRD e GeoPackage, nel progetto QGIS |
| [`terrain`](plugins/terrain) - Terreno | Analisi del terreno sul DEM con WhiteboxTools (scaricato una volta): reticolo e bacini, posizione topografica, geomorphons, curvature, rugosità e ore di luce, depressioni e rilievi annidati con profondità e volume, visibilità; mappe di microrilievo per muri bassi, dossi e fossi (moduli di MorphoDEM; distribuito sotto GPL-3.0-or-later); pioggia e allagamento: dove l'acqua ristagna, dopo quante ore, dove tracima (lidar-rs, scaricato una volta); sovrapposti a ortofoto e DEM, esportati in GeoTIFF e GeoPackage, nel progetto QGIS |
| [`gis-archive`](plugins/gis-archive) - Archivio GIS | Il rilievo del progetto - quote, curve di livello, US disegnate, sezioni, pietre, marker, DEM e ortofoto - in un database GIS diverso da PyArchInit: GeoPackage, PostgreSQL/PostGIS o SpatiaLite |
| [`powerlines`](plugins/powerlines) - Linee elettriche | Linee elettriche aeree nella nuvola densa: ogni conduttore come catenaria con lunghezza, freccia, franco dal suolo e distanza dall'ostacolo più vicino, i pali, i punti di cavi e pali classificati (14, 15); esportazioni GeoPackage, DXF e CSV |
| [`spirula`](plugins/spirula) - Spirula | Gaussian splatting 3D delle foto allineate con [Spirula Studio](https://github.com/harry7557558/spirula-studio) (Vulkan: GPU NVIDIA, AMD, Intel e Apple): lo splat come prodotto del chunk, una mesh da esso, il visualizzatore |
| [`terrio`](plugins/terrio) - terrio | Nuvole di punti di qualsiasi formato (LAS, LAZ, COPC, EPT, PLY, E57, anche dal web) nel progetto, classificazione del terreno con i filtri SMRF, CSF e PMF, raster di riferimento dal web come versioni del DEM o dell'ortofoto, esportazioni E57, EPT, PMTiles e MBTiles, con [terrio](https://github.com/opengeos/terrio) (Rust puro, senza GDAL o PDAL) |
| [`blender-em`](plugins/blender-em) - Blender ed EMtools | I proxy 3D delle unità stratigrafiche e il rilievo in un progetto Extended Matrix (`EM/proxies/<unità>.glb`, `RB/`), con i nomi dei nodi dell'em.json di PyArchInit o EMStudio, che EMtools abbina per nome, o dell'em.json che il plugin crea dal database PyArchInit collegato (unità, rapporti, epoche); Blender aperto sul progetto e aggiornato dal vivo quando i proxy cambiano (ciò che è stato cambiato in Blender non è mai sovrascritto); le camere allineate in Blender con le foto raddrizzate; ciò che si modella in Blender di nuovo nel chunk come proxy delle unità, con il loro volume; la selezione condivisa dal vivo con [EMtools](https://github.com/zalmoxes-laran/EM-blender-tools) 1.6 tramite il suo WebSocket di sincronizzazione, e il suo comando che crea il proxy di un'unità; dalla 0.4.0, su richiesta, l'assistente del programma costruisce in Blender la parte perduta di una struttura come ipotesi ricostruttiva, che accetti come unità virtuale della matrice, mostrata come ipotesi o con aspetto realistico (la muratura delle fotografie dell'unità che completa, luce diurna) |
| [`samgeo`](plugins/samgeo) - Samgeo | Quello che scrivi trovato nell'ortofoto o in un altro raster con Grounding DINO + SAM 2.1 oppure SAM 3 opzionale (SamGeo3): proposte da controllare, poi US, classi della nuvola densa, GeoPackage o maschera. SAM 3 richiede accesso approvato da Meta, accettazione della sua licenza separata e token Hugging Face personale |
| [`geoai`](plugins/geoai) - GeoAI | Impara classi di segmentazione dai disegni US verificati con RGB e bande opzionali DEM, multispettrali o termiche, da sole o combinate; valuta su un'area separata e applica il modello come proposte da controllare, esportare o convertire in US. Condivide l'ambiente AI con Samgeo |
| [`underwater`](plugins/underwater) - Subacqueo | Rilievi sott'acqua: i colori ripristinati con la distanza di ogni pixel dalle mappe di profondità (sul modello di Sea-thru: retrodiffusione e attenuazione per canale, stimate sul rilievo) o una correzione rapida prima dell'allineamento (rosso compensato, bilanciamento del bianco, CLAHE); foto mosse, velate e piatte valutate ed escluse; fotogrammi nitidi e ben distanziati da video e da sequenze di immagini veloci dei ROV, scelti per movimento e nitidezza; calibrazioni Kalibr; registri di profondità (sensore di pressione del ROV, CSV del computer subacqueo, UDDF, AQUALOC) associati per ora che mettono in bolla e in scala il chunk (Z = -profondità), lo scarto di tempo stimato, posizioni note (USBL) che lo collocano |
| [`landscape`](plugins/landscape) - Paesaggio nel tempo | Come cambia negli anni la superficie rilevata, con [Landlab](https://landlab.csdms.io): creep del suolo e acqua che scorre (erosione e deposito SPACE) sul DEM del chunk, scenari per tell in mattoni crudi, versante in terra e scavo esposto; superficie finale, erosione e deposito, area drenata, istantanee, bilancio dei volumi, la superficie finale come versione del DEM, il confronto con il DEM di una fase successiva. Scenari, non previsioni |
| [`shipwreck`](plugins/shipwreck) - Relitto | Il disegno tecnico di uno scafo scavato dal suo modello 3D: sistema della nave, stazioni, sezioni trasversali, longitudinali e orizzontali tagliate dal modello, il livello dell'acqua con una correzione della rifrazione dichiarata, piano di costruzione, piano delle linee d'acqua, profilo e pianta sull'ortofoto (SVG, PDF, PNG, DXF), catalogo dei legni con le misure. Misura, non ricostruisce |
| [`masonry`](plugins/masonry) - Murature | Muri, edifici e torri in pietra rilevati per facce: prospetti su piani, cilindri e lati di torri poligonali; strapiombo, spanciamento, sezioni orizzontali e asse di una torre tonda misurati sul modello; pietre, filari e malta con il tipo che le misure suggeriscono; rapporti fra USM proposti dalla geometria da verificare; tavole in scala, DXF, IFC del muro, PyArchInit. Richiede il programma 1.7.0 |
| [`flightplan`](plugins/flightplan) - Piani di volo | Piani di volo del drone progettati prima di andare sul campo: area, camera, GSD e quota, sovrapposizioni, strisciate, scatti, tempi e batterie, volo che segue il terreno sul DEM del chunk, copertura prevista, target GNSS come discese; i file che leggono i droni (KMZ WPML DJI e DJI Fly, Litchi, QGroundControl, Mission Planner, Parrot) con KML, GeoPackage e la scheda del volo; dopo il volo, il piano confrontato con le foto e la copertura ottenuta |
| [`roboflow`](plugins/roboflow) - Roboflow | Gli oggetti che un modello o un Workflow [Roboflow](https://roboflow.com) riconosce (addestrato sui tuoi scavi, o da Roboflow Universe) trovati nell'ortofoto tassello per tassello, sul serverless di Roboflow o su un server Inference locale dove i tasselli non escono dal computer; la API key solo per la sessione o da `ROBOFLOW_API_KEY`, mai salvata; proposte colorate per classe da controllare, poi US, classi della nuvola densa, GeoPackage, maschera; i tasselli dove il modello è incerto di nuovo in un progetto Roboflow da etichettare per addestrare la versione successiva. Niente oltre al programma |
| [`corona`](plugins/corona) - CORONA | Ortofoto e DEM storici dalle scansioni stereo declassificate CORONA KH-4, KH-4A e KH-4B (NITF di USGS Earth Explorer), su un riquadro di pochi km attorno al sito, con [NASA Ames Stereo Pipeline](https://github.com/NeoGeographyToolkit/StereoPipeline) (scaricato una volta): coppie avanti/indietro trovate dai nomi, la camera panoramica compensata e allineata a Copernicus GLO-30 o a un DEM proprio, correzione facoltativa della deformazione del film; ortofoto 2 m, DEM 5 e 10 m, la differenza dal riferimento, ciascuno con l'NMAD misurato sul terreno stabile, nel registro dei livelli. Serve il programma 2.2.0 |
| [`giornale-scavo`](plugins/giornale-scavo) - Giornale di Scavo | I punti RTK dell'app Giornale di Scavo (iPhone, Android) dallo ZIP del sito: target sui loro marker come punti di controllo o di verifica, quote e reperti come punti 3D, limiti come unità stratigrafiche; le schede US con i rapporti in PyArchInit |
| [`virtualp`](plugins/virtualp) - VirtualP | Presentazioni dal vivo di uno scavo nel browser: la ricostruzione che si smonta e rimonta con le mani o con la voce, sopra la webcam; preparate dalle unità del progetto |

## Installare un plugin

* Dal programma: *Strumenti > Plugin...*, il plugin nell'elenco in basso, *Installa / aggiorna*,
  poi *Riavvia ora*. Funziona anche nell'applicazione impacchettata, che non ha pip.
* Da terminale: `ppg plugins install gis-archive`, poi `ppg plugins list`.
* Con pip, nell'ambiente Python del programma:

  ```bash
  pip install "ppg-gis-archive @ git+https://github.com/enzococca/pyarchinit-photogrammetry-plugins#subdirectory=plugins/gis-archive"
  ```

I plugin girano con gli stessi permessi del programma: l'indice elenca solo plugin controllati, e
il programma installa una wheel solo se il suo SHA-256 è quello scritto nell'indice.

## Scrivere un plugin

La guida è [docs/plugins.md](https://github.com/enzococca/pyarchinit-photogrammetry/blob/main/docs/plugins.md)
nel repository del programma; [`template/`](template) è un plugin da cui partire (azioni di menu,
lavoro in background con la barra di avanzamento, un comando, un formato di esportazione,
impostazioni, test). `ppg plugins new NOME` (o *Strumenti > Plugin... > Nuovo plugin...* nel programma)
scrive lo stesso progetto col tuo nome, le parti che scegli e i suoi test, pronto per `pip install -e .`.

## Proporre un plugin

Un plugin può stare nel suo repository o qui, in `plugins/`.

* **Nel tuo repository.** Costruisci una wheel solo Python (`python -m build --wheel`), allegala a
  una release e apri una pull request che aggiunge la sua voce a `index.json`. La voce si ricava
  dalla wheel:

  ```bash
  python scripts/make_entry.py https://github.com/tu/ppg-cosa/releases/download/v0.1.0/ppg_cosa-0.1.0-py3-none-any.whl --write
  ```

* **Qui.** Una pull request che aggiunge `plugins/<nome>/` (pacchetto, `pyproject.toml`,
  `README.md`, test, `entry.json` con titolo, descrizione e testi italiani). Dopo l'unione, le versioni
  si pubblicano come release di GitHub con il tag `<nome>-v<versione>`: il workflow `release` costruisce
  la wheel, la allega alla release e scrive da solo la voce in `index.json` su `main` (testi da
  `entry.json`): il programma mostra la nuova versione al prossimo *Aggiorna l'elenco*.

I campi di una voce sono descritti nello [schema](schema/index.schema.json) e nel
[README inglese](README.md#submitting-a-plugin): `name` è il nome dell'entry point, `api` la
versione dell'API dei plugin, `min_app` la versione minima del programma, `requires` i moduli che
il plugin importa oltre a quelli del programma e non sa procurarsi da solo (terrio, che scarica la sua
wheel da PyPI, dice `[]`), `i18n` titolo e descrizione in altre lingue (per
esempio `{"it": {"title": "Archivio GIS", "description": "..."}}`).

Ogni pull request passa dal workflow `checks`: formato dell'indice, il `__version__` di ogni plugin di
questo repository confrontato con la versione del suo `pyproject.toml` (devono coincidere: il programma
mostra la versione dichiarata dal plugin accanto a quella dell'indice), poi ogni wheel viene scaricata
(hash, versione, entry point, nessun percorso fuori dalla sua cartella) e il plugin viene avviato
con il programma; i plugin di questo repository eseguono i loro test, PostGIS compreso. In locale:

```bash
pip install jsonschema
python scripts/check_index.py --load        # con pyarchinit-photogrammetry installato
```

I plugin devono avere una licenza compatibile con la GPL (girano dentro un programma GPL); quelli di
questo repository sono GPL-2.0-or-later, tranne `landscape`, `mesh-tools` e `terrain`, che contengono o usano codice GPL-3 e
sono GPL-3.0-or-later.

Licenza: GPL-2.0-or-later (`landscape`, `mesh-tools` e `terrain`: GPL-3.0-or-later, vedi i loro README). Autore: Enzo Cocca.
