# Elementi architettonici

Un plugin di [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry) (1.3.4 o successivo):
elementi architettonici parametrici ricavati dal modello fotogrammetrico, per un modello HBIM.

* **Colonna per rivoluzione**: si disegna la zona in pianta (e due quote); asse e profilo si misurano sul modello, il
  solido è una spline per K nodi adattata al profilo misurato, o il profilo come misurato. Base, fusto e capitello
  possono essere elementi separati sullo stesso asse.
* **Modanatura, cornice, cornice marcapiano**: si traccia il percorso sulla pianta, su un prospetto o una sezione del
  progetto, o fra due marker (con il programma 1.10.0 il prospetto si mostra come lo mostra il programma, con i suoi
  disegni, non sotto i disegni della pianta); la sezione si taglia dal modello con il piano normale al percorso e si chiude contro il
  muro; il solido è la sezione portata lungo il percorso con gli angoli a quartabuono (un'estrusione se il percorso è
  dritto).
* **Arco e volta a botte**: su una sezione del progetto (il punto nell'apertura si clicca su di essa) o su un piano
  verticale per due punti; l'intradosso si adatta a un cerchio (a tutto sesto o ribassato), a un arco a sesto acuto, a
  un'ellisse o resta come misurato, il tipo scelto dallo scarto; spessore e profondità si misurano o si danno.
* **Porta e finestra** (0.2.0): si clicca dentro l'apertura sulla pianta; la pianta del vano viene da un taglio
  orizzontale del modello (di base a metà dell'apertura), i due stipiti adattati a rette (uno stipite strombato resta
  strombato), chiusi dalle facce del muro (o dallo spessore del muro, da dare quando sul modello c'è una sola faccia);
  soglia e architrave dalla sezione verticale attraverso il muro; la parte alta piana o l'intradosso di un arco.
  Riportati: larghezze alla faccia esterna e a quella interna e vicino a soglia e architrave, altezza, soglia e
  architrave (quote e altezze dal suolo del DEM del chunk), profondità, strombatura di ogni stipite, area. La
  faccia esterna è quella che le foto vedono.

Ogni elemento si scrive come **STEP** (AP214 in metri, da CadQuery e OpenCascade), **STL** (il formato non ha unità:
i suoi numeri sono metri), solido **IFC 4.3** parametrico
(`IfcColumn` con `IfcRevolvedAreaSolid`, `IfcMember` con `IfcExtrudedAreaSolid` o `IfcFixedReferenceSweptAreaSolid`,
`IfcBuildingElementProxy` "Arch"/"Vault" con gli archi come `IfcArcIndex`, `IfcOpeningElement` che svuota il muro ed
è riempito da un `IfcDoor` o un `IfcWindow` (`OverallWidth`, `OverallHeight`), `PyArchInit_Element` e
`PyArchInit_Element_Quantities`, la mesh del rilievo accanto a richiesta, `IfcMapConversion` sull'origine del chunk) e **DXF** del profilo o della sezione. Porta
sempre il suo **scarto**: la mediana, il 90° percentile e il massimo della distanza dei punti del modello dal solido.
Il solido è un'interpretazione del modello misurato; lo scarto dice quanto se ne discosta.

Le coordinate dei file sono quelle del sistema del chunk meno un'origine tonda, una per chunk: uno STEP esportato ha
accanto un `<nome>.origin.json` con quell'origine. Se il chunk viene georeferenziato o portato in un altro sistema dopo
aver fatto gli elementi, il plugin rifiuta di esportarli o modificarli finché *Ricostruisci* non li rifà nel sistema
nuovo.

**Nell'IFC del progetto** (0.3.0, programma 2.2.0): gli elementi di un chunk entrano in *File > Esporta > IFC del
progetto (IFC 4.3)* del programma (`ppg ifc-project`), dopo i plugin *Murature* e *Conservazione*: una porta o una
finestra fora il muro che il file ha già lì (il muro delle Murature, o la lastra di Conservazione) e solo se nessun muro
la contiene si scrive un `IfcWall` sostitutivo "Muro (porzione misurata)" intorno alle aperture di un tratto
(`PyArchInit_StandIn`). I GlobalId sono stabili (prima della 0.3.0 erano casuali), gli stessi nel file del plugin e in
quello del progetto, così una nuova esportazione sostituisce i vecchi elementi in un modello BIM. Il file del plugin lo
scrive il programma (IFC 4.3, verificato con `ifcopenshell.validate`; i volumi riletti entro l'1 %, anche lo sweep a
riferimento fisso delle modanature); con un programma più vecchio della 2.2.0 resta IFC4, come prima. I set ora si
chiamano `PyArchInit_Element` e `PyArchInit_Element_Quantities` (erano `Pset_PyArchInit_Element` e
`Qto_PyArchInit_Element`: `Pset_` e `Qto_` sono riservati a buildingSMART).

## La prova

Su due scene sintetiche fotografate, allineate, densificate e trasformate in mesh dal programma (script
`proof/make_proof.py`): una colonna alta 2 m con entasi è uscita con l'asse entro 0,001 gradi e 0,1 mm, i nodi entro
1,6 mm, il volume +0,5 %; un arco a sesto acuto (luce 1,6 m) è stato riconosciuto come tale, luce -4 mm, freccia +7 mm,
spessore della ghiera +4 mm, dove il modello del programma dista lui stesso 2 mm (mediana) dalla superficie vera. Nello
stesso muro una porta larga 0,9 m è uscita larga 896 mm, soglia e architrave entro 1 mm; una finestra strombata di
10 gradi è uscita con strombature di 10,0 e 9,7 gradi, soglia e architrave entro 2,7 mm, la larghezza alla faccia
esterna 4 mm più stretta e a quella interna 6 mm (il modello del programma lì è già 3,6 + 1,1 mm dentro gli stipiti
veri). La guida del programma ha i dettagli.

## L'ambiente

CadQuery gira in un ambiente a parte, mai nel processo del programma. *Installa CadQuery* nel pannello (o
`ppg plugin architecture install`) lo crea con `uv` nella cartella del plugin: Python 3.12, CadQuery, OpenCascade (OCP)
e il VTK a cui OpenCascade è collegato, senza casadi, numba, scipy, matplotlib e trame. **Circa 900 MB**, alcuni minuti;
la prima elaborazione dopo l'installazione richiede circa un minuto. Un Python che ha già CadQuery si usa così com'è
(`pip install cadquery`), e `PPG_ARCHITECTURE_ENV` mette l'ambiente altrove.

OpenCascade ha versioni per macOS (Apple Silicon e Intel), Linux (x86-64 e aarch64) e Windows x64, **non per Windows
ARM**: lì il pannello dice che gli elementi non sono disponibili.

## Riga di comando

```
ppg plugin architecture install | status
ppg plugin architecture column   PROGETTO --polygon "POLYGON((x y, ...))" --zmin 0.05 --zmax 1.95 --knots 12
ppg plugin architecture moulding PROGETTO --path "LINESTRING(x y, x y)" --height 3.35 [--elevation ID] [--markers A,B]
                                 [--window u0,v0,u1,v1]   (di base: trovata dal taglio)
ppg plugin architecture arch     PROGETTO --section ID --pick u,v [--type auto|pointed|...] [--thickness T] [--vault]
ppg plugin architecture opening  PROGETTO --at x,y [--height H] [--top ARCO] [--thickness T]
                                 [--kind door|window|opening] [--outer auto|near|far] [--sill S] [--lintel L]
ppg plugin architecture rebuild  PROGETTO     (dopo che la trasformazione o il sistema del chunk sono cambiati)
ppg plugin architecture list | show ID | remove ID PROGETTO
ppg plugin architecture export   PROGETTO --out elementi.ifc [--mesh] | --out cartella/ | --out arco.dxf --ids Arco
```

## Licenze

Il plugin: GPL-2.0-or-later. Nel suo ambiente: CadQuery e OCP (Apache-2.0), OpenCascade (LGPL-2.1 con eccezione), VTK
(BSD-3-Clause), ezdxf (MIT), nlopt (MIT/LGPL), numpy (BSD).
