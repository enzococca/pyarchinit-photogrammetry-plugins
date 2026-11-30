# Blender ed EMtools

*[English](README.md)*

**[Guida d'uso](https://enzococca.github.io/pyarchinit-photogrammetry/it/plugins/blender-em/)**: che cosa deve contenere il progetto, l'em.json, il progetto EM, Blender dal vivo, le camere con le foto, il ritorno da Blender, la sincronizzazione con EMtools.

Plugin di [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry)
(2.1.0 o successiva; la 0.1.3 funziona dalla 1.3.4): i **proxy 3D delle unità stratigrafiche**, il **rilievo fotogrammetrico** e le **camere
allineate con le loro foto** in [Blender](https://www.blender.org) e nell'Extended Matrix di
[EMtools](https://github.com/zalmoxes-laran/EM-blender-tools), aggiornati mentre il lavoro va avanti,
come il collegamento con QGIS tiene aggiornati i disegni; e ciò che si modella in Blender di nuovo nel
programma, come proxy delle unità con il loro volume.

| | Che cosa | Come |
|---|---|---|
| **La matrice** | l'em.json del sito, scritto da PyArchInit (*Extended Matrix → Esporta sito in em.json…*, o *Esporta progetto EM per EMStudio…* con tutto l'albero `EM/`), EMStudio o EMtools 1.6; oppure creato dal plugin dal database PyArchInit collegato (*Crea l'em.json da PyArchInit...*, dalla 0.3.0) | un em.json collegato è letto, mai modificato: le unità, i loro rapporti, le epoche e i colori, lo spostamento del progetto |
| **L'abbinamento** | ogni proxy del chunk (*Strumenti > Proxy 3D delle US*) con la sua unità | con il `node_uuid` della scheda US (un database PyArchInit collegato), altrimenti con area, tipo e numero, altrimenti con il nome; le ambiguità sono dette, non indovinate |
| **Il progetto EM** | `EM/proxies/<unità>.glb`, `RB/<chunk>/<chunk>.glb`, `ppg_scene.json` | l'albero standard di s3dgraphy e di EMtools 1.6; ogni proxy con il nome del suo nodo (`1.US12`), il nome con cui EMtools abbina un oggetto proxy |
| **Blender, dal vivo** | Blender aperto sul progetto EM con uno script del plugin | gli oggetti del manifest importati e seguiti: un proxy ricostruito è sostituito entro un secondo, tenendo il suo oggetto e il materiale che EMtools gli ha dato |
| **EMtools, dal vivo** | la selezione condivisa con EMtools 1.6 | il programma si collega al WebSocket della sincronizzazione di EMtools (porta 8788, wire 2, come EMStudio): un proxy scelto in Blender seleziona la sua unità nel pannello, un'unità scelta nel pannello seleziona e inquadra il suo proxy in Blender |
| **Camere e foto** | le camere allineate del chunk in Blender, ciascuna con dietro la sua foto | ogni foto raddrizzata con la calibrazione del suo sensore (anche i fisheye, con pycolmap) e rimpicciolita in `RB/<chunk>/foto`; la camera con la sua posa, la focale e il punto principale: guardando attraverso la camera, rilievo e proxy stanno sulla foto |
| **Da Blender** | gli oggetti modellati in Blender e mandati con *Invia al programma* (pannello PPG) | nel chunk come proxy delle loro unità (dall'id del nodo o dal nome), un PLY in doppia precisione con volume (i buchi piccoli chiusi prima), area in pianta e quote; un proxy con lo stesso nome è sostituito, e l'oggetto resta in Blender come proxy del programma |
| **Proxy in Blender** | il comando `create_proxy_for_unit` di EMtools 1.6 | per le unità scelte che non hanno proxy, EMtools crea un parallelepipedo legato al nodo, grande quanto l'unità disegnata nel chunk e con il tetto sul DEM (un'unità disegnata su un prospetto o una sezione, programma 1.10.0: centrato sulla superficie del prospetto, dalla 0.1.3), da modellare e rimandare; serve *Accept commands from EMStudio* in EMtools |

## Il progetto EM

```
<progetto>/EM/<sito>.em.json        la matrice (di PyArchInit, di EMStudio)
<progetto>/EM/proxies/<unità>.glb   un proxy per unità, con il nome del suo nodo
<progetto>/RB/<chunk>/<chunk>.glb   il rilievo (reality-based), con i suoi colori o la texture
<progetto>/RB/<chunk>/foto/         le foto raddrizzate delle camere
<progetto>/ppg_scene.json           il manifest che lo script in Blender segue
<progetto>/ppg_inbox/               ciò che Blender rimanda, finché il programma non lo prende
```

Le cartelle vengono dall'em.json (il suo progetto, o accanto a lui come fa EMtools), oppure da una
cartella scelta quando non c'è un em.json collegato; allora i proxy tengono i nomi del programma
(`US12`, `USM3`). glTF ha la Y in alto e Blender lo riporta con la Z in alto. Le coordinate sono
**spostate di un numero intero di metri**, perché un float32 tiene un quarto di metro a quattromila
chilometri: dello spostamento dell'em.json (il suo `geo_position`) quando c'è, altrimenti dell'angolo
più basso di ciò che si scrive, arrotondato per difetto. Una volta scelto lo spostamento resta, così
un aggiornamento non sposta mai ciò che Blender mostra; va nella scena (`ppg_shift`, e i
`BL_x_shift`... che EMtools legge da 3D Survey Collection, quando non sono impostati).

Un file è riscritto solo quando cambia ciò da cui viene, e **mai sopra un file che un altro
programma ha scritto o cambiato** nella stessa cartella (EMtools vi esporta i proxy modellati in
Blender): lo si dice e lo si lascia com'è. Il file di un proxy tolto dal chunk è cancellato solo se è
ancora quello scritto qui.

## Blender

*Apri in Blender* scrive il progetto EM e avvia Blender (il `.blend` più recente del progetto quando
c'è, altrimenti una scena nuova) con `blender_live.py`, che:

* importa i proxy nella collezione `PPG Proxy`, il rilievo in `PPG Rilievo` e le camere in `PPG Camere`,
  con unità, area, tipo, epoca, id del nodo e volume come proprietà di ogni oggetto;
* rilegge il manifest ogni secondo: di un proxy ricostruito cambia solo la mesh (il suo oggetto, il
  materiale di EMtools, il suo posto negli elenchi di EMtools restano), un proxy tolto è rimosso;
* **non sovrascrive mai ciò che è stato cambiato in Blender**: un oggetto i cui vertici non sono quelli
  importati è *staccato*, e il pannello (*PPG* nella barra laterale della vista 3D) lo elenca;
* carica l'em.json in EMtools 1.6 (*Carica l'em.json in EMtools*, e da solo in una scena nuova), che
  abbina i proxy alle unità per nome;
* manda al programma gli oggetti scelti (*Invia al programma*): un glTF e una descrizione in
  `ppg_inbox`, che il programma prende con *Importa da Blender*, o da solo con l'aggiornamento dal vivo;
  quando il programma riscrive il progetto, l'oggetto mandato è adottato come proxy, non duplicato.

Con *Aggiornamento dal vivo* il programma riscrive il progetto EM, in background, ogni volta che
cambiano i proxy, il modello o l'em.json. Blender è cercato dove è installato, o dove dicono *Scegli il
programma Blender...* o `PPG_BLENDER`.

## EMtools dal vivo

EMtools 1.6 ospita la sincronizzazione dell'Extended Matrix: avviala in Blender (pannello EM, *Sync*),
poi spunta *Sincronizza con EMtools* nel pannello. Il programma si collega a `127.0.0.1:8788` (un'altra
porta nelle impostazioni del plugin, `port`), dice quale matrice ha aperto (`client_info`), chiede il
grafo di EMtools (`snapshot`: senza un em.json collegato il pannello e i nomi dei proxy seguono
quello) e scambia la selezione (`select`). Con *Proxy in Blender* manda il comando
`create_proxy_for_unit` (`command`, con il suo `cmd_id` deterministico, calcolato come lo calcolano
EMtools ed EMStudio) e legge il `command_result`. Non manda mai modifiche al grafo: la matrice è di
EMtools e di EMStudio. Si ricollega da solo quando Blender riparte. EMtools 1.5 non ha la
sincronizzazione: i file, le camere, lo script dal vivo e il ritorno da Blender funzionano lo stesso.

## L'em.json da PyArchInit

Dalla 0.3.0 il plugin crea da sé l'em.json dalle schede US del database PyArchInit collegato nel programma (il
pannello *PyArchInit*), così le unità vanno in Blender e in EMtools senza uscire dal programma: *Crea l'em.json
da PyArchInit...* (menu, pannello, voce *Progetto EM (Blender)*) prende il sito del progetto (altrimenti quello
dei proxy, quello mostrato nel pannello PyArchInit o quello scelto), chiede dove scrivere `<sito>.ppg.em.json`, mai il nome del file di PyArchInit o di EMtools,
(accanto al progetto, accanto all'em.json già collegato, in `EM/` se è stata scelta la cartella di un
progetto EM) e lo collega al chunk; il
pannello, l'esportazione, Blender e il sito web lo usano poi come ogni em.json. Scrive la parte di *Esporta sito
in em.json* di PyArchInit che il plugin legge ed EMtools mostra:

* un'**unità** per scheda US: id il `node_uuid` della scheda (altrimenti `<sito>_<us>_<unita_tipo>`, come
  PyArchInit), nome `<area>.<unita_tipo><us>` (`1.USM2`), la descrizione stratigrafica, e `us`, `area`,
  `unita_tipo`, `sito`, `node_uuid` e i periodi in `data`;
* un'**epoca** per periodo e fase (`periodizzazione_table` e quelli nominati dalle schede): id
  `epoch_<periodo>_<fase>` (una scheda con il periodo e senza fase va all'unica fase di quel periodo, altrimenti
  al periodo stesso), con il nome da `datazione_estesa`, altrimenti `descrizione`, altrimenti *Periodo P
  fase F* (un'etichetta di due periodi diventa *(periodo P, fase F)*, come in PyArchInit), le date e un colore;
  `has_first_epoch` verso il primo periodo di ogni unità, `survive_in_epoch` verso i successivi fino all'ultimo;
* i **rapporti** delle schede (`rapporti`) come archi, con la tabella del programma: *Copre* / *Coperto da* →
  `overlies`, *Taglia* / *Tagliato da* → `cuts`, *Riempie* / *Riempito da* → `fills`, *Si appoggia a* / *Gli si
  appoggia* → `abuts`, `>` / `<` → `is_after`, *Uguale a* → `equals`, *Si lega a* → `bonded_to` (e le parole
  inglesi e tedesche). Un fatto dichiarato in tutte e due le schede (*Copre 2* nella US 1, *Coperto da 1* nella
  US 2) è un solo arco, detto dall'unità più recente.

Un'unità senza rapporti o senza periodo è scritta lo stesso (senza archi, senza epoca). Ciò che non può
diventare un arco è elencato alla fine, mai indovinato: un'unità di un altro sito (o di un'area lasciata fuori
con `--area`), un'unità senza scheda, un rapporto che la tabella non conosce. Un rapporto senza area cerca nelle
altre aree del sito quando la sua non ha quell'unità, come fa PyArchInit. Un numero di due schede (US 2 e USM 2
della stessa area) segue l'esportazione di PyArchInit - il tipo scritto nel rapporto se c'è, altrimenti la prima
scheda - e la scelta è elencata. Una scheda scritta due volte tiene la prima, con i rapporti di tutte e due; un
`node_uuid` copiato in una seconda scheda resta alla prima (la seconda ha un id di nodo suo, e l'abbinamento dei
proxy non usa un uuid di due schede). I cicli dell'ordine nel tempo (US 1 copre US 2 che copre US 3 che copre US
1, o un'unità sopra una a cui è *uguale*) sono segnalati e gli archi scritti come dichiarati: la matrice la
corregge l'archeologo, in PyArchInit. Un file che c'è già non è mai sovrascritto senza chiedere (la riga di
comando vuole `--force`).

## Sul sito web

Con il programma 2.1.0 o successivo, il sito web del rilievo (`ppg web build`, il pannello *Pubblica sul
web*) colora i volumi delle US (prodotto `proxies`) secondo le epoche dell'em.json collegato al chunk, con
una legenda e un interruttore per epoca: ogni unità va nel gruppo della sua prima epoca (`has_first_epoch`),
con il colore che le dà l'em.json (`#rrggbb`, altrimenti uno del programma). Le epoche sono ordinate per
inizio; uno stesso nome in due grafi (un sito diviso per saggio) resta in due gruppi, con il nome del grafo.
Le unità senza epoca, o assenti dalla matrice, tengono i colori del programma nel gruppo *Senza gruppo*. Al
sito vanno solo i nomi delle epoche, i loro colori e tipo, numero e area delle unità: niente della scena di
Blender (`ppg_scene.json`, i percorsi del progetto EM, il sistema di riferimento o lo shift dell'em.json).
Un chunk senza em.json collegato (o con uno illeggibile) si pubblica come prima; quello che EMtools manda
dal vivo non viene usato. Con un programma più vecchio il plugin funziona come la 0.1.3.

## Uso

* *Plugin > Blender ed EMtools*: il pannello, *Collega l'em.json del sito...*, *Crea l'em.json da
  PyArchInit...*, *Esporta nel progetto
  EM*, *Apri in Blender (aggiornato dal vivo)*, *Importa i proxy da Blender*, *Scegli il programma
  Blender...*; nel pannello anche *Proxy in Blender* e gli interruttori *Aggiornamento dal vivo*,
  *Sincronizza con EMtools*, *Camere e foto*; la voce *Progetto EM
  (Blender)* sotto il chunk nell'area di lavoro.
* Riga di comando:

  ```bash
  ppg plugin blender-em status scavo.ppg --emjson Scavo/EM/Scavo.em.json
  ppg plugin blender-em export scavo.ppg --emjson Scavo/EM/Scavo.em.json
  ppg plugin blender-em export scavo.ppg --out Scavo --no-survey
  ppg plugin blender-em export scavo.ppg --cameras --photo-side 3000   # con le camere e le foto
  ppg plugin blender-em open scavo.ppg            # l'em.json collegato al chunk
  ppg plugin blender-em take scavo.ppg            # i proxy mandati da Blender, nel chunk
  ppg plugin blender-em emjson scavo.ppg --db pyarchinit_DB_folder/scavo.sqlite   # l'em.json da PyArchInit
  ppg plugin blender-em emjson scavo.ppg --config config.cfg --site Scavo --area 1 --out EM/Scavo.ppg.em.json --force
  ppg plugin blender-em blender                   # i Blender trovati
  ```

Niente oltre ciò che il programma porta con sé: l'em.json è letto e scritto come JSON, il WebSocket parlato con
la libreria standard, le foto raddrizzate con pycolmap e OpenCV, i buchi chiusi con numpy (senza
networkx, che il programma impacchettato non ha), lo script dal vivo gira nel Python di Blender.

## Test

```bash
pip install -e .
pytest -q tests
PPG_TEST_BLENDER=/percorso/di/blender pytest -q tests/test_blender_live.py   # o un Python con bpy
```

I test con Blender (o con il modulo `bpy`) fanno il giro completo: esportazione, importazione nella
scena, un proxy modellato e mandato, preso dal programma e adottato da Blender senza duplicarlo; le
camere registrate sulle foto raddrizzate. La sincronizzazione gira contro un host che parla il
protocollo di EMtools, con il `cmd_id` controllato sul valore che dà EMtools 1.6.

Licenza: GPL-2.0-or-later, come il programma in cui il plugin gira. Autore: Enzo Cocca.
