# Terreno

[English](README.md)

**[Guida per l'utente](https://enzococca.github.io/pyarchinit-photogrammetry/it/plugins/terrain/)**: il DEM da preparare, le
analisi passo per passo, come leggere i risultati.

Un plugin di [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry) (1.3.4 o successivo): le analisi del terreno di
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
dimensione, quello multiscala per strutture dalla dimensione a dieci volte tanto. Una chiesta dal plugin con le stesse
misure, da un DEM il cui contenuto non è cambiato, viene presa com'è; altrimenti è rifatta. Il progetto ne tiene una per tipo, quindi **una fatta con altre misure non viene mai
sovrascritta**: il plugin crea il rilievo locale di Hesse al posto del rilievo locale, salta quello multiscala, e lo dice. Lo
stesso quando il DEM è troppo fine per le 400 celle in cui cerca il programma. Una scelta fermata o fallita a metà lascia il progetto
com'era.

| Mappa | `relief ...` | Che cosa mostra |
|---|---|---|
| Rilievo locale di Hesse (LRM) | `lrm_hesse` | il DEM senza la pendenza del terreno, come il rilievo locale del programma, ma con il terreno preso dove il rilievo è nullo: per controllare se il fosso accanto a un muro è vero, il suo alone falso è circa la metà; per trovare i muri usa quello del programma |
| Differenza delle aperture | `openness_diff` | positiva meno negativa: creste chiare e avvallamenti scuri, senza una luce |
| Cielo visibile lungo un asse | `svf_anisotropic` | la parte di cielo visibile, pesata lungo un asse (`--azimuth`) |
| Ombreggiature, PCA | `hillshade_pca` | ciò che più distingue sedici luci, in una mappa |
| Dominanza locale | `local_dominance` | quanto un punto guarda dall'alto ciò che ha intorno: chiaro ciò che sporge |
| Posizione topografica multiscala | `mstp` | a colori: ciò che spicca a scala piccola (blu), media (verde), grande (rosso) |
| Mappa rossa (RRIM) | `rrim` | a colori: rosso dove è ripido, chiaro sulle creste, scuro nei fossi |
| Fusione archeologica | `vat` | ombreggiatura, pendenza, apertura e cielo visibile in parti uguali: una VAT semplificata |

**Tutti e due i rilievi locali danno meno dell'altezza vera**: su un muro largo quanto la dimensione circa il 70 % quello di
Hesse, l'80 % quello del programma. Le altezze si misurano sul DEM, non su queste mappe. Su un terreno molto liscio, in pendenza e
curvo, quello di Hesse non trova rilievo nullo a portata e mostra gradini e gobbe che non ci sono: usa quello del programma. Anche il centro di un dosso più
largo di cinque volte la dimensione si abbassa di colpo: indica la dimensione del dosso.

* `--cell` calcola sulla media del DEM in celle più grandi; le scelte per cominciare la prendono da sé quando il DEM è più
  fine del necessario. Le mappe del programma (rilievo locale e multiscala) restano sempre sulle celle del DEM. Una ricerca
  troppo ampia per la memoria passa da sé a una cella più grande, e lo dice.
* Le dimensioni sono in metri anche con un DEM in piedi; le altezze restano nell'unità del DEM, che si
  suppone quella orizzontale del suo CRS.
* `--smooth`: le mappe che leggono le singole celle (tutte tranne `lrm_hesse` e `local_dominance`) levigano prima la grana del DEM, di un sesto della dimensione; 0 per
  non farlo.
* Il DEM è lavorato a riquadri, senza giunture. I vuoti restano vuoti; le mappe fatte di pendenze e orizzonti perdono
  anche l'anello di celle intorno. Entro un raggio di ricerca dal bordo del DEM le mappe vedono un lato solo: su un terreno
  in pendenza il rilievo locale vi mostra una parte della pendenza.
* Le mappe a colori sono GeoTIFF di tre bande di byte (0: nessun dato): pannello, QGIS e sito web ne mostrano i colori.
* Che cosa cambia rispetto a MorphoDEM, e perché, è in [NOTICE.md](ppg_terrain/morphodem/NOTICE.md).

Licenza: da questa versione il plugin come distribuito è sotto **GPL-3.0-or-later**, perché contiene moduli di MorphoDEM
(Jordan Zavaleta, GPL-3.0-or-later, `ppg_terrain/morphodem/` con licenza e avviso) e `relief_filters.py`, che ne è un adattamento; gli altri file del
plugin si possono usare anche sotto GPL-2.0-or-later. WhiteboxTools è sotto licenza MIT e si scarica da whiteboxgeo.com.
