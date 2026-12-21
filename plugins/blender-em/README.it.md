# Blender ed EMtools

*[English](README.md)*

**[Guida d'uso](https://enzococca.github.io/pyarchinit-photogrammetry/it/plugins/blender-em/)**: che cosa deve contenere il progetto, l'em.json, il progetto EM, Blender dal vivo, le camere con le foto, il ritorno da Blender, la sincronizzazione con EMtools, le ricostruzioni su richiesta.

Plugin di [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry)
(2.1.0 o successiva, 2.4.0 per le ricostruzioni su richiesta; la 0.1.3 funziona dalla 1.3.4): i **proxy 3D delle unità stratigrafiche**, il **rilievo fotogrammetrico** e le **camere
allineate con le loro foto** in [Blender](https://www.blender.org) e nell'Extended Matrix di
[EMtools](https://github.com/zalmoxes-laran/EM-blender-tools), aggiornati mentre il lavoro va avanti,
come il collegamento con QGIS tiene aggiornati i disegni; e ciò che si modella in Blender di nuovo nel
programma, come proxy delle unità con il loro volume. Dalla 0.4.0 l'assistente del programma vi costruisce anche, su richiesta,
**ipotesi ricostruttive**, che accetti come unità virtuali della matrice o scarti.

| | Che cosa | Come |
|---|---|---|
| **La matrice** | l'em.json del sito, scritto da PyArchInit (*Extended Matrix → Esporta sito in em.json…*, o *Esporta progetto EM per EMStudio…* con tutto l'albero `EM/`), EMStudio o EMtools 1.6; oppure creato dal plugin dal database PyArchInit collegato (*Crea l'em.json da PyArchInit...*, dalla 0.3.0) | un em.json collegato è letto, mai modificato: le unità, i loro rapporti, le epoche e i colori, lo spostamento del progetto |
| **L'abbinamento** | ogni proxy del chunk (*Strumenti > Archeologia > Proxy 3D delle US*) con la sua unità | con il `node_uuid` della scheda US (un database PyArchInit collegato), altrimenti con area, tipo e numero, altrimenti con il nome; le ambiguità sono dette, non indovinate |
| **Il progetto EM** | `EM/proxies/<unità>.glb`, `RB/<chunk>/<chunk>.glb`, `ppg_scene.json` | l'albero standard di s3dgraphy e di EMtools 1.6; ogni proxy con il nome del suo nodo (`1.US12`), il nome con cui EMtools abbina un oggetto proxy |
| **Blender, dal vivo** | Blender aperto sul progetto EM con uno script del plugin | gli oggetti del manifest importati e seguiti: un proxy ricostruito è sostituito entro un secondo, tenendo il suo oggetto e il materiale che EMtools gli ha dato |
| **EMtools, dal vivo** | la selezione condivisa con EMtools 1.6 | il programma si collega al WebSocket della sincronizzazione di EMtools (porta 8788, wire 2, come EMStudio): un proxy scelto in Blender seleziona la sua unità nel pannello, un'unità scelta nel pannello seleziona e inquadra il suo proxy in Blender |
| **Camere e foto** | le camere allineate del chunk in Blender, ciascuna con dietro la sua foto | ogni foto raddrizzata con la calibrazione del suo sensore (anche i fisheye, con pycolmap) e rimpicciolita in `RB/<chunk>/foto`; la camera con la sua posa, la focale e il punto principale: guardando attraverso la camera, rilievo e proxy stanno sulla foto |
| **Da Blender** | gli oggetti modellati in Blender e mandati con *Invia al programma* (pannello PPG) | nel chunk come proxy delle loro unità (dall'id del nodo o dal nome), un PLY in doppia precisione con volume (i buchi piccoli chiusi prima), area in pianta e quote; un proxy con lo stesso nome è sostituito, e l'oggetto resta in Blender come proxy del programma |
| **Proxy in Blender** | il comando `create_proxy_for_unit` di EMtools 1.6 | per le unità scelte che non hanno proxy, EMtools crea un parallelepipedo legato al nodo, grande quanto l'unità disegnata nel chunk e con il tetto sul DEM (un'unità disegnata su un prospetto o una sezione, programma 1.10.0: centrato sulla superficie del prospetto, dalla 0.1.3), da modellare e rimandare; serve *Accept commands from EMStudio* in EMtools |
| **Le ricostruzioni** | l'assistente costruisce in Blender ciò che chiedi e lo propone come unità virtuale (USVs, USVn, VSF) | con [rust-blender-mcp](https://github.com/EL4CTEO/rust-blender-mcp), installato su richiesta; accettata, va in `<sito>.recon.em.json` e nel chunk come proxy ([sotto](#ricostruzioni-su-richiesta)) |

## Il progetto EM

```
<progetto>/EM/<sito>.em.json        la matrice (di PyArchInit, di EMStudio)
<progetto>/EM/proxies/<unità>.glb   un proxy per unità, con il nome del suo nodo
<progetto>/RB/<chunk>/<chunk>.glb   il rilievo (reality-based), con i suoi colori o la texture
<progetto>/RB/<chunk>/foto/         le foto raddrizzate delle camere
<progetto>/ppg_scene.json           il manifest che lo script in Blender segue
<progetto>/EM/<sito>.recon.em.json  le unità virtuali accettate, aggiunte alla matrice quando è letta
<progetto>/recon.json               le ricostruzioni proposte, accettate e scartate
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

* importa i proxy nella collezione `PPG Proxy`, il rilievo in `PPG Rilievo` (le facce che nessuna fotografia ha visto, grigie nella
  texture, con i colori dei punti del rilievo, come sul sito web) e le camere in `PPG Camere`,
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

## Ricostruzioni su richiesta

L'assistente del programma può costruire in Blender, su richiesta, la parte perduta di una struttura: legge la matrice e misura i
resti, costruisce l'ipotesi accanto a essi e la propone come **unità virtuale** dell'Extended Matrix. Decidi tu: solo ciò che
accetti entra nella matrice e nel chunk. Servono pyarchinit-photogrammetry 2.4.0 o successivo, Blender 4.2 o successivo, un em.json
collegato al chunk e *rust-blender-mcp*, un programma libero che collega l'assistente a Blender. Il resto del plugin funziona senza.

### Installazione

Nel pannello, sotto *Ricostruzioni*, **Installa rust-blender-mcp...** dice che cosa sta per fare e chiede prima di farlo:

* scarica la versione 0.5.7 di [rust-blender-mcp](https://github.com/EL4CTEO/rust-blender-mcp) (6-7 MB, licenza Apache-2.0) dalla
  sua release su GitHub, ne controlla lo SHA-256 e la tiene nella cartella dei dati del plugin, `bin/rust-blender-mcp-0.5.7`;
* installa e attiva nel tuo Blender l'estensione **Blender MCP (Rust)**, che da allora parte con Blender. L'installatore di
  rust-blender-mcp tiene anche una copia di sé in una sua cartella del tuo account.

Blender deve essere chiuso. *Controlla l'installazione* mostra che cosa trova rust-blender-mcp. Per toglierlo: in Blender, *Modifica >
Preferenze > Estensioni*, rimuovi *Blender MCP (Rust)*; poi cancella la cartella del plugin qui sopra. **Windows su ARM**:
rust-blender-mcp non c'è per quel sistema; lì le ricostruzioni fatte su un altro computer si possono rivedere e accettare, non costruire.

### Come si chiede

1. *Apri in Blender*: l'assistente costruisce solo nel Blender aperto dal programma. Uno rimasto aperto da una sessione precedente
   non viene riconosciuto: salva e chiudilo prima.
2. Se vuoi, seleziona un'unità in Blender, poi chiedi nel pannello *Assistente*. Di' l'altezza, la forma e l'epoca, quando le conosci:
    * «Rialza il muro USM 12 fino a 2,40 m dalla sua base, con la pianta che ha. È di età romana.»
    * «Chiudi l'apertura tra USM 4 e USM 5 con un arco a tutto sesto spesso 30 cm, impostato sulla loro sommità.»
    * «Completa la struttura circolare di cui resta USM 8: stesso centro, spessore e altezza.»
    * «Ricostruisci il piano di calpestio antico nell'area di US 20: il terreno del rilievo 30 cm più in basso.»
    * «Ricostruisci la torre in due fasi: alta 4 m nella prima, rialzata a 6 m nella seconda.»
    * «Rialza la torre circolare USM 9 fino a 7 m dalla base, con la stessa scarpa che hanno i resti.»
    * «Rialza i muri della stanza USM 14 fino a 3 m, con le facce esterne inclinate di 5 gradi verso l'interno e quelle interne a piombo.»
    * «Rialza la torre ovale USM 101 fino a 6 m: faccia esterna un'ellisse di semiassi 7,5 e 5 m, quello lungo a 60 gradi, muro spesso 0,8 m.»
    * «Costruisci il recinto lungo USM 102 con la sommità 1,5 m sopra il terreno del rilievo.»
    * «Mettici intorno delle palme e un canale, per ambientare la scena.»
3. Ogni ipotesi compare nel pannello come una scheda: tipo, epoca, che cosa completa o su che cosa poggia, dimensioni, volume, su che
   cosa si basa e che cosa è supposto. Correggi il tipo, l'epoca, l'area, o di' che è un'aggiunta posteriore.
4. **Accetta**: diventa un'unità della matrice (USVs, USVn o VSF, con il primo numero libero) e la sua geometria un proxy del chunk.
   Con un database PyArchInit collegato si può scrivere anche la sua scheda US: una scheda che c'è già non viene mai cambiata.
   **Ritocca in Blender** seleziona i suoi oggetti perché tu ci lavori; **Aggiorna da Blender** porta nel chunk la nuova forma.
   **Scarta** toglie i suoi oggetti da Blender, e lì un Ctrl+Z li rimette. **Ritira** toglie un'ipotesi accettata dalla matrice e
   dal chunk. Quando più ipotesi non hanno altro da scegliere, **Accetta le N pronte...** le accetta insieme dopo averne mostrato i nomi: con
   *Realistico* acceso gli aspetti per il sito si preparano una volta sola alla fine, e si dividono lo spazio che il sito concede. Ciò che va storto con una non
   ferma le altre ed è detto con il suo nome; dopo *Annulla* leggi quante sono state accettate, e nessun aspetto viene preparato.

Chiedere di nuovo di un'ipotesi non ancora accettata («falla più alta») la sostituisce, e tiene ciò che avevi scelto.

Muri, torri, tratti di cerchio, muri ovali e archi li fa il plugin con le misure che dà il modello, sulla pianta dei resti: sono solidi chiusi, con il
loro volume. Le stanze dentro i muri restano vuote e, se i resti sono in più tratti, si alzano tutti; i tratti che si toccano sono tenuti a un
millimetro o due l'uno dall'altro dove si toccano, perché un taglio fatto poi in Blender (una porta, un corridoio) lasci il solido chiuso.
Un muro ovale si dà con il centro, i due semiassi esterni, l'azimut di quello lungo e lo spessore, uguale tutto intorno. La sommità di un muro
è in piano se la richiesta non dice altro: può salire da un punto a un altro (i muri laterali di una rampa), stare su un piano per tre punti, o
seguire l'altezza del rilievo, di un proxy o di un terreno fatto prima, tanti metri più su (un recinto 2 m sopra il terreno); non insieme a una
scarpa. Quando un taglio lascia aperto un solido la risposta lo dice subito, con l'altro modo di tagliare da provare.

**Sulla testa dei resti.** Ciò che si ricostruisce non copre ciò che esiste. Un muro, un anello o un ovale può *poggiare sui resti di
un'unità*: dillo all'assistente («rialza il muro USM 12 fino a 4 m partendo dalla testa dei resti»; il campo è `on` dello strumento `solid`, e a mano
si usano gli stessi strumenti). Il solido è allora solo ciò che manca:

* la sua base è la testa dei resti, pietra per pietra, letta dal modello del rilievo ogni 2,5 cm (dal proxy quando in Blender non c'è il
  rilievo) dopo avere tolto piante e punte più sottili di 25 cm, o di metà di un muro più sottile, e vi entra di 2,5 cm, perché non passi luce. Giunti
  e buchi più stretti di 25 cm sono scavalcati, non riempiti;
* le sue facce sono verticali, sulla pianta che hai dato. Dove i resti sono più in fuori ne resta in vista una risega; dove sono più in dentro la
  pianta rientra con loro in un metro circa di muro, per tutta l'altezza, perché non sporga mai da loro più di 5 cm. Un paramento sulla pianta che hai
  disegnato resta la faccia del muro anche se il nucleo dietro è più alto, purché il paramento sia conservato per più di quanto il nucleo lo supera;
  su resti più bassi di così - una fondazione, uno zoccolo - il muro va con la faccia più alta, e quelli restano in vista;
* dove il muro non c'è più - una breccia, un tratto intero - parte dal terreno. `z` è la quota più bassa a cui può scendere e la sommità.

Dietro un paramento più basso del resto, la scheda dice di quanto i resti sono più alti e quanto rientrano: se quella è una faccia vera, disegna la pianta su di essa, o il solido la copre. Quando il volume
del solido dista più del 25 % da ciò che manca sulla sua pianta (quella ricalcata, con `trace`), la proposta ti avverte: la pianta è più larga dei resti o fuori posto, o il solido è venuto male. Guardalo in Blender.

Un muro che segue una linea si dà con `path`: i suoi punti, lo spessore, chiuso o no. Un solo percorso attraverso i tratti e le lacune di un recinto fa
un muro solo. Il proxy dell'unità resta com'è; l'ipotesi lo completa nella parte *mancante*, e il suo volume è solo quella. Sulla scheda: per quanto
del contorno c'è sotto una faccia conservata, la luce al piede e quanto il solido entra (95 % e massimo, letti ogni centimetro e mezzo lungo il suo piede finito, sul rilievo com'è, giunti compresi; esclusi estremità rotte e angoli).
La risega è contata fino alla faccia conservata più esterna, anche un paramento più basso quando è conservato per più di quanto è sotto la testa. Non vale per archi, muri a scarpa,
inclinati o con la sommità in pendenza. Le sue misure sono in metri: anche il progetto deve esserlo. Ciò che il rilievo ha tra i resti e supera la sommità data resta dentro il solido.

Verticale è la scelta se non dici altro: i resti pendono e si gonfiano perché si sono mossi, o perché il muro era a scarpa, e il plugin non può
sapere quale dei due, quindi non porta la loro pendenza nell'ipotesi. Scegli la pianta che meglio si adatta alla testa, perché risega e sporgenza siano piccole: la scheda dà tutte e due
(mediana, 95 % e massimo). Chiedi facce che *seguono i resti* (`faces: "follow"`) quando la loro pendenza è quella dell'edificio: partono dal bordo
delle facce conservate e vanno alla pianta un centimetro ogni quattro di altezza, senza gradini.

Chiedi la pianta *ricalcata sui resti* (`faces: "trace"`: «rialza il muro sul suo bordo vero, non su un anello regolare») quando il muro non è mai stato regolare come la pianta che
disegni. La pianta fa allora da guida, entro 90 cm: è spostata sul bordo conservato come una curva regolare, senza le singole pietre, e le facce vi sono verticali. Di un muro che
gira attorno a un luogo si ricalcano **tutte e due le facce**, così è spesso quanto lo mostra il rilievo, dove è sottile e dove è grosso (da due terzi dello spessore dato a 40 cm in più). La faccia interna si
legge dove la superficie scende al riempimento; una testa più sottile di due terzi del muro è una sola faccia rimasta in piedi, e lì, come dove la faccia interna è sepolta o
scomparsa, la nuova va da ciò che è conservato prima a ciò che è conservato dopo. Dove è caduta la metà esterna, la faccia esterna è
rimessa alla distanza da quella interna che ha accanto alla rottura. La scheda dice di quanto si è spostata la pianta, lo spessore minimo, mediano e massimo (lontano da estremità,
angoli e bracci), per quanti metri la faccia interna non è stata letta e per quanti quella esterna è caduta. Una pianta che si sposterebbe più di 1,3 m, o cambierebbe molto una stanza, è rifiutata: disegnala più vicina. Dove lungo il muro corre un gradino più basso, disegna la guida vicino al bordo giusto: se gli sta tutta entro 35 cm non passa al gradino.

**Quanto copre.** A ogni proposta il plugin guarda le facce conservate delle unità che l'ipotesi completa o su cui poggia - linee in piano da 360
punti, fuori e dentro, e se il solido è entro 80 cm davanti a loro - e avverte quando ne nasconde più del 2 %. Le estremità rotte di un muro, contro cui va ciò che manca, non contano.
I resti più bassi di 30 cm non hanno facce da guardare: la risposta dice che non sono stati misurati. Una rampa o una scala contro
un muro ne nasconde una parte: sta a te dire se è giusto.

Se la proposta della parte mancante, fatta di un solo solido, ne nasconde più del 15 %, il plugin prova per conto suo, senza costruire niente, lo stesso solido da altre quote di partenza, sulla testa dei resti, e con la pianta ricalcata sul
bordo conservato. Se uno di questi ne nasconde la metà o meno, la proposta è rifiutata una volta e l'assistente riceve quella costruzione già pronta, con le due percentuali. Lo stesso vale per un solido che
non copre niente perché resta sospeso sopra i resti per più del 35 % della sua pianta. Un solido che parte più in alto può restare
sopra il terreno dove i resti sono più bassi: la risposta dice per quanti metri. Se vuoi proprio che i resti siano coperti, dillo, e la proposta è presa com'è.

**Piante regolari.** Il contorno che un rilievo dà di un muro è irregolare, e alzato com'è disegnerebbe scanalature per tutta l'altezza. I muri sono
regolari: la pianta presa da un'unità diventa, contorno per contorno, lati dritti con spigoli vivi, un cerchio o un'ellisse, o una curva liscia se nessuno di
questi va bene e il contorno non ha lati dritti, ogni vano con la sua forma; i lati quasi paralleli o quasi in squadra lo diventano. Senza che tu lo chieda si fa solo se nessun
punto della pianta si sposta di più di 10 cm. La risposta e la scheda dicono lo scarto massimo e quello medio dai resti. Una rientranza o una
sporgenza profonda meno di 10 cm si perde con il resto: chiedi «la pianta com'è nei resti» per tenere ogni irregolarità.

Se una forma regolare sposterebbe la pianta di più, la pianta resta com'è, e la risposta e la scheda dicono di quanto e dove, per esempio «fino a 31 cm sul lato nord
della faccia esterna, a 3,2 m dal capo ovest: forse una rientranza o una sporgenza, o una pietra caduta; così le irregolarità dei resti salgono per tutta l'altezza». Guarda lì. Se è costruita, lascia la pianta com'è; se è uno spigolo caduto o un vuoto, premi **Regolarizza la pianta (sposta fino a 31 cm a N)** sulla
scheda della proposta. Puoi farlo solo tu: il modello no, qualunque cosa dica la richiesta, e la risposta ti dice del pulsante. Il solido viene rifatto al suo posto, come farebbe un ritocco,
la scheda dice che è una tua scelta, il registro la conserva, e in Blender un solo Ctrl+Z la annulla. Allora la forma sta entro 10 cm da almeno tre quarti di ogni contorno (meno per un vano piccolo), e in nessun punto oltre 50 cm, o
oltre metà dello spessore del muro, e la scheda dice che può aver chiuso una rientranza o una sporgenza. Una pianta disegnata con pochi vertici non si tocca.

**Vani riempiti.** A volte un modello copia i vertici di una pianta e ne perde i vani. Se una proposta chiude vani dell'unità che completa, al modello viene detto una volta,
e se la ripete la scheda dice «Riempie 2 vani della pianta di 1.USM2». Solai, tetti e volte, per il nome o per la forma, non si
contano; un blocco costruito in filari sottili sì. Puoi accettarla lo stesso.

**Muri a scarpa.** Ciò che si rialza parte dalla pianta della *sommità* dei resti, il livello più alto dove sono ancora interi, e non dal
loro piede, che in un muro inclinato è più largo. Lì l'assistente legge di quanti gradi sono inclinate le facce esterne e quelle interne, dai
contorni a nove altezze nei due terzi superiori - il crollo al piede resta fuori -, con la differenza fra un tratto e l'altro; su meno di
30 cm di altezza, o se i tratti differiscono di più di 5 gradi, dice che la scarpa non si misura: dalla tu. Se le facce sono inclinate in modo diverso - una sola delle due di un muro dritto - dice da quanti gradi a quanti, perché una sola scarpa non le descrive. Non dà un numero neppure per una scarpa che cambia quanto è grande lei stessa, o che fa rientrare le facce
meno di due maglie del rilievo. **Conta dove è disegnato il contorno dell'unità**: su di esso il programma ritaglia il proxy dal modello di elevazione. Disegnato al piede del muro,
lascia le facce come sono nel rilievo; disegnato sul bordo della sommità, i lati sono quelli del taglio, verticali qualunque cosa faccia il muro, e la risposta dice che da lì non si leggono
né scarpa né pendenza: dalle tu. Pilastrini e tratti di muro che finiscono sotto la sommità, o più sottili di 10 cm quando le facce sono inclinate, non sono nella pianta, e la risposta dice quanti sono. Dove un anello - tondo o ovale, anche quando nessun cerchio gli si adatta - è perso per più di un quarto del giro, ciò che resta non distingue la pendenza dalla
scarpa: nessuna pendenza viene detta, le facce vicino ai capi della lacuna - che lì scendono - restano fuori, e se un lato delle facce è inclinato in modo diverso la risposta lo dice («da 4 a 12 gradi»)
e non dà un numero per l'altro. Con una lacuna più stretta pendenza e scarpa possono ancora essere dette, senza quelle stesse facce. Puoi dare la scarpa che vuoi,
per le facce esterne e per quelle interne: ogni faccia è piana e ha quell'inclinazione. Le facce interne sono quelle intorno
a una stanza, o quelle di un muro curvo che guardano verso il suo centro: di un muro dritto isolato sono tutte esterne, anche le due testate, e si inclinano allo stesso modo. Le estremità di un tratto di cerchio restano a piombo. Se le facce si incontrassero prima della sommità chiesta, il solido non si fa e
viene detta l'altezza a cui si ferma. Il contorno di un rilievo, fatto di lati di pochi centimetri, viene per questo semplificato, al più di 10 cm (meno in
un muro sottile), e la risposta dice di quanto.

**Torri che pendono.** Se una torre pende tutta intera, come dove ha ceduto il terreno, pendenza e scarpa vengono dette separate («pende di circa 7 gradi verso est; scarpa 5 gradi»; in un rilievo dall'alto, che non vede ciò che è a sbalzo, con un grado o due di errore per le piante tonde, ovali e di un solo vano). Coi muri dritti - a L, a U, con più vani - ciò che si vede può essere pendenza o scarpa:
allora non dà la scarpa, e dice da quanti a quanti gradi («pende fra 4 e 8 gradi verso est; dal rilievo non si distingue la pendenza dalla scarpa»); un intervallo il cui massimo è più
del doppio del minimo non dice nulla, e nessuna pendenza viene detta. Ciò che vi si rialza sta diritto, come dicono la risposta e la scheda, anche quando dai le misure invece del nome
dell'unità. Solo tu lo fai seguire l'inclinazione, col pulsante **Segui l'asse dei resti (7,5° verso NE)** sulla scheda della proposta, che c'è quando il rilievo dà la pendenza con un numero;
le direzioni sono azimut, in gradi da nord in senso orario. Il modello non può, qualunque cosa dica la richiesta, e la sua risposta ti dice del pulsante. Come per la pianta regolarizzata, il
solido viene rifatto al suo posto, la scheda dice che è una tua scelta, e in Blender un solo Ctrl+Z la annulla.

Il modello non lo inclina nemmeno dopo. Su un solido alzato su resti che pendono una rotazione che non sia attorno a z, una mesh che sostituisce la sua, un modificatore che lo piega, un'estrusione di sbieco vengono rifiutati - anche su ciò da cui dipende, e su una sua copia -, e la risposta ti dice del pulsante; quello che hai fatto pendere tu non viene più girato, specchiato o scalato in modo diverso sui tre assi. Girarlo attorno a z, spostarlo, aprirgli una porta si può: ma i pulsanti rifanno il solido com'era quando è stato alzato, e toglierebbero la modifica. Perciò dopo una modifica del modello la scheda non li offre più, e la risposta lo dice: per riaverli il solido va tolto e rifatto, e poi modificato di nuovo. Spostato, la scheda non dice più nemmeno quanto la pianta dista dai resti. Per la stessa ragione i pulsanti non ci sono sui solidi fatti con una versione precedente del plugin. Nemmeno un'istanza di una collezione lo mostra una seconda volta, perché girata lo mostrerebbe inclinato: il modello non crea l'istanza di una collezione che contiene un solido alzato su resti che pendono, né mette un tale solido in una collezione che un'istanza già mostra (le istanze fatte dal modello sono riconosciute da un loro contrassegno; quelle che fai tu a mano in Blender no), e lo duplica.

Anche un ritocco fatto da te a mano andrebbe perso con i pulsanti. Per questo di ogni solido la proposta ricorda il numero di triangoli e le dimensioni di quando è stato alzato: se in Blender non sono più quelli, i pulsanti restano spenti e dicono perché; annullato il ritocco tornano attivi. Lo stesso accade se l'assistente toglie un solido e lo rifà con lo stesso nome, in un'altra forma: i pulsanti dicono che è stato cambiato dopo che è stato fatto, e una nuova proposta dell'assistente li rimette a posto. Un ritocco che non cambia né gli uni né le altre - il solido solo spostato, o girato - non è riconosciuto, e il pulsante lo rimette dov'era.

Una ricostruzione accettata dice come sono fatti i suoi solidi adesso: se dopo l'accettazione un solido non porta più ciò che lo diceva alzato diritto, o inclinato per tua scelta, o con la pianta regolarizzata - perché è stato rifatto, o cambiato dal modello -, la scheda smette di dirlo quando Blender viene riletto, e **Aggiorna da Blender** lo toglie anche dal documento dell'ipotesi nella matrice. Un ritocco a mano che lascia il solido com'è per Blender non cambia ciò che la scheda dice.

Un piano antico è steso sul rilievo alla distanza che dici. **Uno più basso del rilievo ne è coperto**, come dal proxy dello
strato che ha sopra: per vederlo nascondili in Blender (l'occhio nell'elenco degli oggetti). Le ipotesi sono forme semplici, all'inizio di un
solo colore: mostrano ciò che si suppone, non l'aspetto che aveva. Vedi *Ipotesi o realistico* qui sotto.

### Ipotesi e contesto illustrativo

Ciò che è proposto come unità è un'**ipotesi**: va nella collezione `PPG Ricostruzioni` di Blender, una collezione per
epoca, e nella vista 3D del programma è in trasparenza. Piante, acqua, campi, persone vanno in `PPG Contesto ambientale`: sono
**illustrativi**, aiutano a leggere la scena e non sono mai proposti, né scritti nella matrice, nel chunk o in PyArchInit. Dal pannello si
possono nascondere o svuotare.

Le unità virtuali sono scritte in un file loro, `<sito>.recon.em.json`, accanto all'em.json del sito, che non viene toccato: PyArchInit
ed EMtools possono riscriverlo senza perderle. Un'unità dello stesso tempo di quella che completa ha nella matrice il rapporto
`has_same_time`; la scheda US lo dice a parole e non come *Si lega a* o *Uguale a*, che affermano un legame fisico.

### Ipotesi o realistico

*Aspetto*, nel pannello, vale per tutta la scena. **Ipotesi**, quello di partenza, dà a ogni ricostruzione il colore della sua
epoca. **Realistico** la mostra con la **muratura dei resti**: dalle fotografie del modello, sul tratto migliore dell'unità che completa, il
plugin ricava un campione che si ripete senza giunture e lo mette sull'ipotesi in scala, con i filari in piano e alla quota di quelli
veri. La prima volta servono una decina di secondi per unità su un modello di un milione di facce; si può annullare. Cambia solo come Blender mostra le ricostruzioni: la matrice, i volumi, la scheda
US, l'IFC e la vista 3D del programma restano quelli dell'ipotesi; il sito web mostra l'aspetto solo delle ipotesi
il cui aspetto è stato preparato per lui ([Sul sito web](#gli-aspetti-delle-ipotesi)).

Puoi anche chiederlo all'assistente: «mostra le ricostruzioni con un aspetto realistico», «torna ai colori semplici». Gira lo stesso interruttore, per ciò che è già
proposto o accettato, e dice quali ricostruzioni non hanno fotografie buone e restano com'erano.

* **Materiale**, sulla scheda, con *Realistico* acceso: *Come 1.USM2* per ogni unità completata o su cui poggia, poi intonaco, terra cruda, legno, foglie di
  palma, terreno, acqua. La muratura di un'unità su cui soltanto poggia - una scala o una rampa che non completa nulla - non si prende da sola:
  la scegli tu, o la chiede la richiesta. Un'unità senza fotografie adatte è in elenco ma non si può scegliere, e sotto c'è il motivo. Il plugin parte dalla prima muratura
  usabile, altrimenti dall'intonaco (dal terreno per una superficie); l'assistente può proporne un altro, ma la tua scelta vale di più e
  resta quando accetti, ritocchi o ritiri l'ipotesi.
* *Dettaglio basso* vuol dire che le fotografie mostrano poco da vicino; *campione piccolo*, sotto i 3 m circa, che la ripetizione può vedersi. Il cielo che una fotografia lascia lungo il bordo di un muro resta fuori dalla muratura.
* **La muratura ricostruita è un po' più chiara di quella dei resti**, della stessa tinta, e **una sottile linea scura di stacco**,
  di due o tre centimetri, corre dove li incontra: è voluto, come in un restauro, perché ciò che è aggiunto si distingua da ciò che è
  stato trovato. La chiarezza è misurata sui resti come li mostra il modello, al sole e in ombra, e va un gradino oltre; la linea la
  disegna il materiale e non cambia la forma (un'ipotesi che sta davanti ai resti senza toccarli la ha lungo il bordo inferiore).
* **I proxy delle unità che il modello fotografico mostra si nascondono da soli**, perché lo coprirebbero con il loro colore; non se il modello
  manca o è nascosto, e mai le ipotesi accettate. Si vedono invece i proxy di ciò che è stato scavato, come il riempimento di una fossa o di una buca di
  palo, la fossa di fondazione, un pavimento rimosso anche di 3 cm: il modello ne ha solo il taglio o quello che c'era sotto. Se ne rimostri uno nascosto
  con il suo occhio resta visibile. Tornando a *Ipotesi* ognuno è come l'avevi lasciato.
* **Luce del giorno**: se la scena non ha luci tue e ha il mondo iniziale di Blender, nelle viste *Rendered* ci sono un sole morbido da sud-ovest, alto 45
  gradi, e un cielo (*PPG Sole*, *PPG Cielo*), uguali per i resti e per le ipotesi. La lampada che Blender mette in ogni scena nuova, se è
  com'era, intanto è spenta. *Ipotesi* toglie sole e cielo, con i cambiamenti che ci hai fatto, e rimette il tuo mondo e la lampada: per un cielo che
  resti crea un mondo nuovo. Con luci o un mondo tuoi il plugin non tocca niente.
* Piante, acqua e terreno del contesto hanno il loro materiale nel riquadro *Ambiente*, in tutti e due gli aspetti; con *Ipotesi* è smorzato. Quello che
  scegli tu, *Nessuno* compreso, l'assistente non lo cambia, nemmeno se rifà l'oggetto; un oggetto tolto da Blender perde il suo.
* **Salva immagine...** salva la vista 3D di Blender in PNG, 1600 o 3200 pixel sul lato lungo. Nell'angolo c'è scritto *Ricostruzione
  ipotetica*, con le unità, quante altre forme non proposte si vedono, l'aspetto e la data; le stesse parole sono nei dati del file. Non ci sono coordinate, cartelle, nomi di
  persone o la tua richiesta. Non sostituisce un file senza chiedere. Una vista *Rendered* con Cycles viene renderizzata apposta, da dove guardi e con quello
  che vedi: in quel mentre, al massimo un minuto o poco più, Blender non risponde. Le impostazioni e l'ultimo render del tuo file restano com'erano.

Limiti dell'aspetto realistico:

* Il contorno resta quello della forma costruita: spigoli dritti, senza pietre sporgenti.
* Su un muro tondo o ovale che si restringe verso l'alto la muratura è stesa a fasce di circa un metro, ciascuna con le pietre della
  larghezza giusta a metà altezza: in una torre di 4 m di raggio, alta 10 m, con la scarpa del 10 %, una pietra è larga o stretta circa
  del 2 % al più rispetto al vero (stesa tutta insieme arriverebbe al 14 %); sono valori calcolati, non misurati su un'immagine.
* Oltre 60.000 facce, o su una forma fatta di migliaia di pezzi staccati, la muratura è proiettata da tre lati: i filari non girano attorno al muro.
* Mentre sposti o modifichi un oggetto la muratura si muove con lui; i filari tornano alla loro quota quando si ferma.
* Un Ctrl+Z in Blender può riportare la scena all'aspetto di prima: il pannello continua a dire *Realistico*. Premi *Ipotesi* e poi *Realistico* per rimetterlo.

### Riservatezza

* **Al modello** vanno la tua richiesta e ciò che legge per rispondere: nomi, tipi, epoche, descrizioni (i primi 200 caratteri) e
  rapporti delle unità, nomi e misure degli oggetti in Blender, con le coordinate nel sistema traslato del progetto. Con un modello su
  questo computer non esce niente.
* **Non** vanno la traslazione, quindi nemmeno dov'è il sito, né i percorsi dei tuoi file, le foto, le texture o un'immagine della
  scena: l'assistente la guarda a parole. Le regole di riservatezza dell'assistente valgono come per ogni altra domanda.
* Il modello non può eseguire Python in Blender, né leggere o scrivere file. Scrive solo nelle due collezioni qui sopra: i proxy, il
  rilievo, le camere e tutto il resto del file per lui sono in sola lettura.
* Blender e rust-blender-mcp partono senza le variabili d'ambiente che il programma ha ricevuto in confidenza: quelle che nel nome hanno
  KEY, TOKEN, SECRET o PASSWORD (le chiavi dei modelli, di un database, del web). Un file .blend esegue gli script di chi l'ha fatto.
* **Che cosa resta nel progetto.** La tua richiesta, parola per parola, è conservata solo in `recon.json`, nella cartella del progetto
  EM. In `<sito>.recon.em.json`, che viaggia con l'em.json, la richiesta e il metodo sono scritti dopo le stesse regole: senza le persone e
  i luoghi che il programma conosce, le cartelle, gli indirizzi e le posizioni; di un modello tenuto in una cartella c'è solo il nome. La
  richiesta non è scritta né nella descrizione dell'unità né nella scheda US.
* Da quei testi è tolto ciò che è chiaramente una posizione (due coordinate cartografiche o geografiche insieme, un numero di 6-7
  cifre accanto a E o N), perché il testo di scavo resti intero. Un modo insolito di scriverla può passare: leggi il file prima di
  pubblicarlo.

### Limiti

* Una ricostruzione vale ciò su cui si basa: prima di accettarla controlla le misure sulla scheda e la forma in Blender. Le misure
  *approssimate* sono quelle della scatola che racchiude un oggetto.
* I modelli sono molto diversi tra loro, e la stessa richiesta può riuscire diversamente due volte: riescono meglio le richieste
  brevi, con i numeri.
* Per una richiesta: al massimo 40 giri di strumenti, 100 passi in una costruzione (circa 45 se sono muri, torri e archi)
  e circa due milioni di facce aggiunte.
* Un muro le cui facce *seguono i resti* può incrociare sé stesso per qualche centimetro quadrato appena sopra la testa, dove un angolo dei resti è rotto.
* Un oggetto con una scala obliqua (figlio ruotato di un oggetto stirato) non si può esportare com'è: applica prima la scala.
* Ciò che il programma aggiorna in Blender azzera il suo *ripeti* (Ctrl+Shift+Z), non il suo *annulla*.
* Chiudere il programma chiude il collegamento, mai Blender.

**Quanto riesce un modello.** Il 17 e 18 dicembre 2026 a Qwen4-35B-A3B, sul servizio PCSS, sono state chieste in italiano dieci ricostruzioni su due
trincee sintetiche e una su una torre circolare a scarpa, tre volte ciascuna, misurando ciò che costruiva (altezze entro 5 cm, pianta entro il 10 %). Con gli strumenti
come sono ora:

| | ultimo giro | tutti i giri, mentre si correggevano gli strumenti |
|---|---|---|
| prima trincea | 15 su 15 | da 12 a 15 su 15, in 17 giri |
| seconda trincea, il controllo | 14 su 15 | da 11 a 15 su 15, in 10 giri |
| torre a scarpa | 3 su 3 | da 1 a 3 su 3, in 11 giri |

Un primo giro, quando il plugin non faceva ancora da sé i solidi, ne aveva dati 5 su 15. Gli strumenti sono stati migliorati sulla prima trincea, quindi dice poco di altri siti, e due messaggi sono stati corretti dopo un errore visto sul controllo: nemmeno
questo è del tutto a parte. Sulle trincee, in tutti i giri, è fallita circa una richiesta su dieci; sulla torre 7 su 30. Controlla le misure. Che cosa è fallito: un'ipotesi costruita e poi non
proposta, la luce di una porta misurata male, un basamento a due gradini con il gradino alla quota sbagliata, una torre cominciata da terra invece che dalla sommità dei resti, un arco cominciato 30 cm sotto i pilastri che aveva misurato. Non sono stati provati né
resti veri né altri modelli.
`evaluation/run_recon.py` chiede le stesse cose ad altri modelli.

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

Con il programma 2.5.2 o successivo ogni ipotesi accettata ha anche il suo nome nell'elenco della vista 3D - quello con cui è stata accettata, com'è scritto - e
sta con quelle della stessa unità (*Completa USM 12*, *Poggia su USM 12*: solo tipo e numero, perché che cosa sia l'unità resta nella sua scheda, che puoi non pubblicare): un muro, un tetto o una scala si nasconde da solo o con quelli del suo genere.
Un nome in cui c'è una persona nota al progetto, una cartella o una posizione non viene dato, e quando si prepara il sito il registro dice per quale ipotesi.

### Sui prospetti di restauro

Dalla 0.5.0 il plugin *Conservazione* (0.5.0) legge le ipotesi del chunk, con le epoche dell'em.json collegato, e le
disegna come contorni tratteggiati sui suoi prospetti di restauro. Blender non deve essere aperto.

### Gli aspetti delle ipotesi

La versione 0.4.0 richiede pyarchinit-photogrammetry 2.4.0, il cui sito web può mostrare un'ipotesi accettata com'è in
Blender al posto del suo volume trasparente. Con *Realistico* acceso, **Aggiorna da Blender**, e l'invio di un'ipotesi
accettata al chunk, preparano anche il suo aspetto per il sito web; **Aspetto per il sito**, sulla scheda di un'ipotesi
già nel chunk, lo rifà, e **Aspetti per il sito**, accanto ad *Aspetto:*, lo fa per ogni ipotesi accettata del chunk.
Serve Blender collegato; una scheda dice *Ha il suo aspetto per il sito web* quando ce l'ha.

Che cosa fa Blender degli oggetti dell'ipotesi:

* **una texture** da 256 a 4096 pixel per lato (al massimo 1024 con il programma fino alla 2.5.0, il cui sito lascia fuori quelle più grandi; circa 7 mm per pixel, meno fitta per materiali uniformi come terra e legno, e quando gli aspetti di un chunk insieme sarebbero troppi), JPEG, del **colore di base** dei materiali di *Realistico* - la
  chiarezza e la linea di stacco comprese, non il rilievo delle pietre;
* **la forma alleggerita** ad al massimo 20.000 facce (il plugin punta a 19.000), un binario glTF con la texture dentro;
* **un'immagine della pianta**, l'ipotesi vista dall'alto, trasparente attorno, con i limiti che copre.

Sono scritti in `proxies/looks/` del chunk, accanto al proxy, come `<proxy>.glb` e `<proxy>.png`, e nominati nella voce
del proxy (`"look"`), dove il programma li trova. L'aspetto è rifatto ogni volta che la forma è mandata di nuovo con
*Realistico* acceso, e tolto quando è mandata con *Ipotesi*, o l'ipotesi è ritirata: un aspetto è sempre della geometria
che è nel chunk. Non porta **nomi** di persone, unità o oggetti, **cartelle** né **coordinate** del sito: le sue posizioni
sono relative a un punto di metri interi scritto accanto, nella voce del proxy, e tutto ciò che Blender crea per lui si
chiama `look`. L'aspetto non è mai nel PLY, nelle misure, nella matrice, nella scheda US o nell'IFC. Una cottura che
fallisce o è annullata non ferma mai la geometria: va nel chunk, e il pannello dice perché l'aspetto non è stato
preparato.

Limiti:

* Un'ipotesi ritoccata in Blender dopo l'invio richiede prima *Aggiorna da Blender*: il suo aspetto è rifiutato finché la
  forma nel chunk non è quella di Blender.
* Le ipotesi mandate con una versione precedente non hanno aspetto finché non premi *Aspetti per il sito*.
* Qualche secondo di Blender per ogni ipotesi (Cycles), mentre Blender non risponde.
* Solo il colore di base: **niente rilievo** (le pietre sono dipinte, non sporgenti) e **niente trasparenza**.
* L'assistente non può preparare un aspetto: il pulsante lo premi tu.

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
PPG_TEST_BLENDER=... PPG_TEST_BMCP=/percorso/di/rust-blender-mcp pytest -q tests/test_recon_blender.py   # apre finestre di Blender
```

I test con Blender (o con il modulo `bpy`) fanno il giro completo: esportazione, importazione nella
scena, un proxy modellato e mandato, preso dal programma e adottato da Blender senza duplicarlo; le
camere registrate sulle foto raddrizzate. La sincronizzazione gira contro un host che parla il
protocollo di EMtools, con il `cmd_id` controllato sul valore che dà EMtools 1.6.

`tests/test_recon_blender.py` prova le ricostruzioni in un Blender vero con una cartella utente sua; senza `PPG_TEST_BMCP` solo ciò che
chiede soltanto Blender. `evaluation/run_recon.py` chiede a un modello cinque ricostruzioni su una trincea sintetica (`--control`: su una seconda; `--battered`: una su una torre a scarpa) e ne valuta la
geometria (altezza, pianta, aperture): vedi le sue prime righe.

Licenza: GPL-2.0-or-later, come il programma in cui il plugin gira. Autore: Enzo Cocca.
