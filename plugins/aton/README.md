# ATON

*[Italiano](README.it.md)*

A plugin of [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry): it publishes the
textured model of a chunk and its unit proxies to **your own** [ATON](https://github.com/phoenixbf/aton) server
(CNR ISPC), to show them in a browser to colleagues and clients.

## Your ATON server

1. Install [Node.js](https://nodejs.org), then `git clone https://github.com/phoenixbf/aton && cd aton && npm install`.
2. **Before anything else** write your own users in `config/users.json`
   (`[{"username": "...", "password": "...", "admin": true}]`): without it ATON accepts sample users whose
   passwords are public. The plugin warns you if it does.
3. `npm start` (port 8080) and `npm run start-webdav` (port 8081, how the files go up). Restart WebDAV after adding
   users. Outside your local network put ATON behind https: the plugin refuses plain http there.

## Publish

*Plugin > ATON > Publish to ATON...* (server, user, password), or
`ppg plugin aton project.ppg --server http://localhost:8080 --user anna`. The password is asked every time and is
not stored. You get the address of the scene; publishing the same chunk again keeps it, with the views set in
ATON's editor.

## Who can see it

**Anyone with the link.** ATON's "private" only hides a scene from the gallery, and the files of a collection are
served without a login. The reference system and position of the survey are removed from the files.

## Limits of 0.1.0

* The model and the proxies drawn in the chunk (*Tools > Archaeology > 3D proxies of the units*); no photos,
  documents or epochs yet. The units appear as ATON semantic shapes with their names.
* The model is uploaded as it is: reduce very large ones first.
