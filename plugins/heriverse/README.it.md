# Heriverse

*[English](README.md)*

Plugin di [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry): prepara lo ZIP che
[Heriverse](https://extendedmatrix.org/tools/heriverse/) (CNR ISPC, costruito su ATON) importa, per pubblicare
online in 3D la stratigrafia di un sito. Blender non serve.

## Passi

1. Con *Blender ed EMtools*: collega o crea l'em.json, disegna i proxy delle US, poi *Esporta nel progetto EM*
   (scrive `ppg_scene.json`, i proxy e il rilievo in GLB).
2. *Plugin > Heriverse > Crea lo ZIP per Heriverse...*, oppure `ppg plugin heriverse <cartella del progetto EM>`.
3. Su Heriverse (accesso Digilab): crea una scena, scegli la visibilità e carica lo ZIP. Il plugin non carica nulla.

## Cosa contiene

I grafi dell'em.json (US, rapporti, epoche, paradati), il proxy di ogni US e il rilievo.
Restano fuori, perché la scena è pubblica: la posizione geografica, gli autori, i percorsi del computer e i
metadati dentro i GLB. Prima di pubblicare rileggi le descrizioni delle US: vanno online così come sono.

## Limiti della 0.1.0

* Le epoche devono avere anno iniziale e finale, altrimenti Heriverse non vi mostra il rilievo.
* Non inclusi: le ipotesi ricostruttive (`*.recon.em.json`), i documenti DosCo, i panorami, le 3D Tiles.
* La licenza scritta nella scena è CC-BY-NC-ND (si cambia con `--license`).
* Non ancora provato sulla piattaforma Heriverse: il formato segue il suo codice e l'export JSON 1.5 di s3dgraphy.
