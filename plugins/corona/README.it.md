# CORONA

*[English](README.md)*

Un plugin di [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry) 2.2.0 o successivo.

Fa ortofoto e DEM storici dalle fotografie stereo declassificate CORONA (KH-4, KH-4A e KH-4B, 1962-1972), sito per
sito, con [NASA Ames Stereo Pipeline](https://github.com/NeoGeographyToolkit/StereoPipeline) (ASP). Il DEM mostra il
terreno com'era prima delle arature, delle costruzioni e delle dighe moderne. È allineato a un DEM moderno e la sua
accuratezza è misurata, mai presunta.

## Passi

1. **Ames Stereo Pipeline.** ASP è un programma a parte, con licenza Apache-2.0. Il plugin scarica una volta la
   versione ufficiale (macOS arm64 e x86_64, Linux x86_64 e aarch64; lo SHA-256 dell'archivio viene controllato).
   ASP non funziona in un percorso con spazi o simboli: va nella cartella del plugin o, se quel percorso ne ha, in
   `~/.ppg-corona/asp` (il plugin lo dice). Si usa un ASP proprio quando `PPG_ASP` lo indica, o quando
   `parallel_stereo` è nel PATH. ASP non esiste per Windows: su Windows serve WSL o Linux.
2. **Scansioni e coppia.** Aggiungi le scansioni scaricate da USGS Earth Explorer: NITF (`.ntf`), oppure GeoTIFF o
   IMG con i loro angoli. Il nome dà missione, camera e fotogramma (`DS1117-9999DF501`: avanti `F`, indietro `A`).
   Gli angoli vengono dall'intestazione NITF (IGEOLO), dai GCP di un GeoTIFF o dai metadati di Earth Explorer. Il
   plugin trova le coppie avanti/indietro dello stesso passaggio che si sovrappongono.
3. **Riquadro del sito.** Un riquadro di pochi km (da 1 a 30 km di lato; 8 km di base): un centro in longitudine e
   latitudine, o un riquadro disegnato su un chunk in un sistema proiettato. I prodotti sono fatti nel sistema del
   chunk quando è in metri, altrimenti nel fuso UTM del sito. Un riquadro vicino al bordo dei fotogrammi, o più
   grande di 12 km, riceve un avviso.
4. **DEM di riferimento.** Copernicus GLO-30, scaricato dal suo archivio pubblico su AWS, o un DEM proprio (quello
   del chunk o un GeoTIFF in qualunque sistema di riferimento, in metri o piedi; quote EGM2008, EGM96 o
   ellissoidiche). Per l'elaborazione è portato a quote
   ellissoidiche.
5. **Elaborazione.** In background, con avanzamento e annullamento; un'elaborazione interrotta riprende da dove si
   era fermata (*Riprendi* nel pannello, `--resume RUN`).
   * Le scansioni a 1/16: le camere panoramiche (optical bar) dagli angoli, la compensazione, un DEM grezzo di tutta
     la striscia allineato al riferimento.
   * La focale e il moto del film rifiniti, con le quote del riferimento.
   * Il riquadro a piena risoluzione: un primo passaggio a 4 m con un margine, poi le camere allineate e un
     passaggio finale a 2 m.
   * Sperimentale, spenta di base (`--distortion`): la correzione della deformazione del film (camere CSM linescan, `jitter_solve` con punti di
     controllo ricavati dal DEM di riferimento). Con la sua verifica richiede circa 35 minuti in più su un riquadro
     di 8 km. I DEM e l'ortofoto corretti sono consegnati solo se migliorano la metà del riquadro tenuta fuori dal
     controllo; altrimenti entrambe le cifre vanno nella nota.

   Ogni strumento scrive il suo log in `logs/` (`NN-strumento.log`, con il comando).
6. **Prodotti.** In `<cartella del chunk>/corona/<run>/products/`, tutti con quote sul geoide EGM2008:
   * `corona_ortho.tif`: l'ortofoto, 2 m.
   * `corona_dem5.tif` e `corona_dem10.tif`: i DEM, 5 m e 10 m.
   * `corona_diff.tif`: CORONA meno il riferimento, con una legenda divergente da -10 a +10 m.
   * `README.txt`: la nota, le cifre e i crediti.

   Ogni prodotto entra nel registro dei livelli (`corona:<run>_<tipo>`) con la sua nota. Ogni elaborazione è una
   voce dell'albero del progetto. I file di lavoro (circa 11 GB per un riquadro di 8 km) si possono rimuovere una
   volta fatti i prodotti.

## Accuratezza

Ogni prodotto porta le cifre misurate per esso:

* l'NMAD della differenza dal riferimento sul terreno stabile (pendenza sotto i 5 gradi) nel riquadro;
* il peggiore NMAD e scarto medio della verifica sulle metà, per il modello consegnato. Il riferimento di una metà
  del riquadro è tolto, il riquadro è allineato (e la deformazione del film corretta) con l'altra metà, e il DEM è
  misurato sulla metà tolta, in quattro modi. La verifica non rifà l'orientamento dell'intera striscia a 1/16
  (allineamento, focale e moto del film), che ha usato il riferimento di entrambe le metà: su terreno davvero mai
  visto le cifre possono essere un po' peggiori.

Sulla coppia di prova (KH-4B, un riquadro di 8,5 x 9 km su terreno dolcemente ondulato):

* prima dell'allineamento: scarto di circa 50 m, NMAD circa 11 m;
* modello panoramico (consegnato): NMAD 2,6 m nel riquadro, e 3,1-3,5 m con scarti medi fino a
  5,3 m sulle metà di verifica;
* deformazione del film corretta: NMAD 2,2 m nel riquadro su cui è adattata, ma 2,9-5,7 m sulle metà di
  verifica, con scarti medi fino a 4,7 m: non migliore sul terreno che non aveva visto, perciò non consegnata;
* lontano dal riquadro (oltre pochi km): errori di 15 m e più.

Le cifre valgono solo vicino al riquadro allineato. Le differenze da un DEM moderno comprendono gli errori del
riferimento (Copernicus GLO-30 è un modello di superficie, con edifici e alberi) e i cambiamenti reali dagli anni
Sessanta. Su terreno accidentato, in ombra profonda o con pochi dettagli, aspettati di peggio.

La camera panoramica CORONA è modellata con il modello optical bar di ASP, sviluppato per il KH-9 e documentato
anche per il KH-4B. I valori di base sono quelli dei KH-4/4A/4B: focale 609,6 mm, scansioni a 7 micron,
convergenza di circa 30 gradi tra la camera avanti e quella indietro. Per il KH-4B è sperimentale: la calibrazione
della camera non è pubblica, e il moto del film e la focale sono ricavati dalle fotografie stesse. KH-4 e KH-4A hanno
la stessa ottica; la loro risoluzione al suolo è più grossolana (7,6 m e 2,7 m), e così i loro DEM.

## Riga di comando

```
ppg plugin corona status
ppg plugin corona install
ppg plugin corona scans CARTELLA
ppg plugin corona run PROGETTO.ppg --forward AVANTI.ntf --aft INDIETRO.ntf --centre LON LAT --size 8 [--date AAAA-MM-GG]
        [--box XMIN YMIN XMAX YMAX --crs EPSG:...] [--reference DEM.tif --datum egm2008] [--no-distortion]
        [--work CARTELLA] [--resume RUN]
ppg plugin corona list|clean|remove PROGETTO.ppg [RUN]
```

## Crediti

Ames Stereo Pipeline: Beyer, R. A., Alexandrov, O., e McMichael, S. (2018). The Ames Stereo Pipeline: NASA's open
source software for deriving and processing terrain data. *Earth and Space Science*, 5, 537-548,
doi:10.1029/2018EA000409. Apache-2.0.

Copernicus DEM GLO-30: produced using Copernicus WorldDEM-30 (c) DLR e.V. 2010-2014 and (c) Airbus Defence and Space
GmbH 2014-2018, provided under COPERNICUS by the European Union and ESA; all rights reserved.

Immagini CORONA: per gentile concessione dello U.S. Geological Survey.

Licenza GPL-2.0-or-later.
