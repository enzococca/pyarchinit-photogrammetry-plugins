# ATON

*[English](README.md)*

Plugin di [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry): pubblica il modello
con texture di un chunk e i proxy delle US sul **tuo** server [ATON](https://github.com/phoenixbf/aton)
(CNR ISPC), per mostrarli nel browser a colleghi e committenti.

## Il tuo server ATON

1. Installa [Node.js](https://nodejs.org), poi `git clone https://github.com/phoenixbf/aton && cd aton && npm install`.
2. **Prima di tutto** scrivi i tuoi utenti in `config/users.json`
   (`[{"username": "...", "password": "...", "admin": true}]`): senza, ATON accetta utenti di esempio con password
   pubbliche. Il plugin ti avvisa se succede.
3. `npm start` (porta 8080) e `npm run start-webdav` (porta 8081, da cui salgono i file). Riavvia WebDAV dopo aver
   aggiunto utenti. Fuori dalla rete locale metti ATON dietro https: lì il plugin rifiuta http.

## Pubblicare

*Plugin > ATON > Pubblica su ATON...* (server, utente, password), oppure
`ppg plugin aton progetto.ppg --server http://localhost:8080 --user anna`. La password viene chiesta ogni volta e
non viene salvata. Ottieni l'indirizzo della scena; ripubblicando lo stesso chunk resta lo stesso, con le viste
impostate nell'editor di ATON.

## Chi la può vedere

**Chiunque abbia il link.** Il "privato" di ATON nasconde solo la scena dalla galleria, e i file di una collezione
si scaricano senza accesso. Sistema di riferimento e posizione del rilievo vengono tolti dai file.

## Limiti della 0.1.0

* Il modello e i proxy disegnati nel chunk (*Strumenti > Archeologia > Proxy 3D delle US*); niente foto, documenti o
  epoche per ora. Le US compaiono come forme semantiche di ATON con il loro nome.
* Il modello va su così com'è: riduci prima quelli molto grandi.
