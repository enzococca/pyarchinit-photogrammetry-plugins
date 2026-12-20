# Terreno

[English](README.md)

**[Guida per l'utente](https://enzococca.github.io/pyarchinit-photogrammetry/it/plugins/terrain/)**: il DEM da preparare, le
analisi passo per passo, come leggere i risultati.

Un plugin di [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry): le analisi del terreno di
[WhiteboxTools](https://www.whiteboxgeo.com/) e le mappe di microrilievo di
[MorphoDEM](https://github.com/jordan-zav/MorphoDEM) sul DEM del chunk, con i risultati di nuovo nel progetto.

* **Idrologia**: depressioni aperte o riempite, accumulo di flusso, reticolo e bacini come raster, linee e poligoni.
* **Geomorfometria**: posizione topografica relativa e deviazione dalla media, geomorphons, curvature, rugosità, ore di
  luce; anche su una cella più grande di quella del DEM.
* **Depressioni e rilievi** annidati, con profondità, area, volume e allungamento.
* **Visibilità** da un punto.
* **Microrilievo**: otto mappe che fanno emergere muri bassi, terrapieni, fossi e dossi; non servono né
  WhiteboxTools né internet.
* I prodotti nel pannello *Terreno*, sovrapposti a ortofoto o DEM con palette e opacità, nel registro dei layer (sito web
  del rilievo, calcolatore raster), nel progetto QGIS, esportati in GeoTIFF e GeoPackage.

```bash
pip install "ppg-terrain @ git+https://github.com/enzococca/pyarchinit-photogrammetry-plugins#subdirectory=plugins/terrain"
ppg plugin terrain hydrology scavo.ppg --threshold 20
ppg plugin terrain geomorph scavo.ppg tpi --size 15
ppg plugin terrain relief scavo.ppg walls
ppg plugin terrain relief scavo.ppg rrim --size 15 --cell 0.5
ppg plugin terrain relief maps
```

## Microrilievo

Il programma fa il cielo visibile (sky-view factor), le aperture positiva e negativa, il rilievo locale (SLRM) e multiscala
(MSRM) e l'ombreggiatura da più direzioni: *Strumenti > DEM e terreno > Visualizzazioni del rilievo...*, `ppg relief`. Il
plugin aggiunge le otto mappe qui sotto e due scelte per cominciare che prendono il meglio di entrambi.

Si chiede una sola dimensione, in metri: la larghezza di ciò che si cerca. Da lì vengono il raggio di ricerca (2,5 volte la
dimensione), le finestre e la levigatura. Le scelte per cominciare creano tre mappe ciascuna:

| Scelta | Le mappe del programma | Quelle del plugin |
|---|---|---|
| `walls` - muri e strutture basse, 2 m | rilievo locale, rilievo multiscala | dominanza locale |
| `mounds` - dossi e fossati, 15 m | rilievo locale | differenza delle aperture, mappa rossa |

Quelle del programma vanno fra i suoi prodotti, nell'area di lavoro: il rilievo locale con un raggio di 2,5 volte la
dimensione, quello multiscala per strutture dalla dimensione a dieci volte tanto. Una già fatta con le stesse misure dallo
stesso DEM viene presa com'è. Il progetto ne tiene una per tipo, quindi **una fatta con altre misure non viene mai
sovrascritta**: il plugin crea il rilievo locale di Hesse al posto del rilievo locale, salta quello multiscala, e lo dice. Lo
stesso quando il DEM è troppo fine per le 400 celle in cui cerca il programma.

| Mappa | `relief ...` | Che cosa mostra |
|---|---|---|
| Rilievo locale di Hesse (LRM) | `lrm_hesse` | il DEM senza la pendenza del terreno, in metri, come il rilievo locale del programma, ma con il terreno preso dove non c'è rilievo: altezze migliori |
| Differenza delle aperture | `openness_diff` | positiva meno negativa: creste chiare e avvallamenti scuri, senza una luce |
| Cielo visibile lungo un asse | `svf_anisotropic` | la parte di cielo visibile, pesata lungo un asse (`--azimuth`) |
| Ombreggiature, PCA | `hillshade_pca` | ciò che più distingue sedici luci, in una mappa |
| Dominanza locale | `local_dominance` | quanto un punto guarda dall'alto ciò che ha intorno: chiaro ciò che sporge |
| Posizione topografica multiscala | `mstp` | a colori: ciò che spicca a scala piccola (blu), media (verde), grande (rosso) |
| Mappa rossa (RRIM) | `rrim` | a colori: rosso dove è ripido, chiaro sulle creste, scuro nei fossi |
| Fusione archeologica | `vat` | ombreggiatura, pendenza, apertura e cielo visibile in parti uguali: una VAT semplificata |

* `--cell` calcola sulla media del DEM in celle più grandi; le scelte per cominciare la prendono da sé quando il DEM è più
  fine del necessario.
* `--smooth`: le mappe che leggono le singole celle (tutte tranne `lrm_hesse` e `local_dominance`) levigano prima la grana del DEM, di un sesto della dimensione; 0 per
  non farlo.
* Il DEM è lavorato a riquadri, senza giunture. I vuoti restano vuoti; le mappe fatte di pendenze e orizzonti perdono
  anche l'anello di celle intorno. Entro un raggio di ricerca dal bordo del DEM le mappe vedono un lato solo: su un terreno
  in pendenza il rilievo locale vi mostra una parte della pendenza.
* Le mappe a colori sono GeoTIFF di tre bande di byte (0: nessun dato): pannello, QGIS e sito web ne mostrano i colori.
* Che cosa cambia rispetto a MorphoDEM, e perché, è in [NOTICE.md](ppg_terrain/morphodem/NOTICE.md).

Licenza: da questa versione il plugin come distribuito è sotto **GPL-3.0-or-later**, perché contiene moduli di MorphoDEM
(Jordan Zavaleta, GPL-3.0-or-later, `ppg_terrain/morphodem/` con licenza e avviso); i file propri del plugin restano sotto
GPL-2.0-or-later. WhiteboxTools è sotto licenza MIT e si scarica da whiteboxgeo.com.
