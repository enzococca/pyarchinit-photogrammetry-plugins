# Giornale di Scavo

*English: [README.md](README.md)*

I punti RTK battuti con l'app Giornale di Scavo (iPhone e Android) in un progetto di pyarchinit-photogrammetry, senza CSV
e colonne da abbinare.

Nell'app esporta il sito (ZIP); nel programma apri *Plugin > Giornale di Scavo > Importa un sito...* e sceglilo. Una tabella
mostra ogni punto, che cos'è e dove va; correggila, poi *Importa*.

| Punto | Nel progetto |
|---|---|
| Target | il marker con l'ID stampato (altrimenti con lo stesso nome), di controllo o di verifica |
| Quota, reperto, altro | un punto 3D in un layer del suo tipo, con US, nota, fix e precisione |
| Limite di US | un'unità stratigrafica, con i vertici nell'ordine del rilievo; tipo, area e definizione dalla sua scheda |

*Plugin > Giornale di Scavo > Schede US in PyArchInit...* scrive le schede US dello ZIP, con i loro rapporti, nel database
PyArchInit a cui il programma è collegato. Una tabella dice quali schede sono nuove. Quello che è già scritto in PyArchInit
non viene mai cambiato: a richiesta si completano solo i campi vuoti. I rapporti vanno in tutte e due le schede.

- **Tipo.** Quello scelto nell'app. Per un sito esportato prima che l'app avesse i tipi è proposto dal nome (`T1`, `Q1`, `R1`,
  `US12_1`) o dalla nota: controllalo.
- **Fix.** I punti che non sono *RTK Fix* partono esclusi; spuntali per importarli.
- **Terreno.** L'app conserva la posizione dell'antenna: il plugin toglie l'asta, anche inclinata.
- **Sistema.** Dal sistema dichiarato da ogni punto a quello del chunk. Un punto che non lo dichiara non è mai preso per
  WGS 84: il plugin lo chiede. Un chunk ancora locale prende il fuso UTM del luogo, sul datum dei punti.
- **Quote.** Da quelle ellissoidiche. La quota s.l.m. del ricevitore resta come attributo, e si usa solo a richiesta. In un
  chunk con quote su EGM2008 il programma ha bisogno della griglia del geoide.
- **Di nuovo.** Lo stesso sito importato di nuovo aggiorna i suoi punti, senza doppioni. Se rilevi i target nelle foto dopo
  l'importazione, importa ancora: le coordinate passano ai marker trovati.
- **Più contorni della stessa US** nello ZIP non si distinguono: numerali nella colonna *Contorno*.

Foto, diario, capisaldi e punti di livellazione non sono importati.

Riga di comando: `ppg plugin giornale-scavo PROGETTO.ppg SITO.zip [--dry-run] [--crs EPSG:6706] [--all] [--sea-level]`
e `ppg plugin giornale-scavo-us SITO.zip --database DATABASE [--sito SITO] [--area 1] [--fill] [--dry-run]`

Richiede pyarchinit-photogrammetry 2.5.5. Licenza: GPL-2.0-or-later. Autore: Enzo Cocca.
