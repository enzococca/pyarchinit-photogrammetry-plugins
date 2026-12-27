# VirtualP

Live presentations of an excavation, driven with your hands in front of the webcam and with your voice.
*[Italiano](README.it.md)*

The plugin turns the units of a project (their proxies, with the textured look when they have one) into a
presentation that opens in the browser: the model stands beside you, you point at a unit to read its form, take it
apart by period and rebuild it phase by phase.

## Use

1. Make the volumes of the units with the **Proxy US** pane and save the project.
2. **Plugin > VirtualP > Presenta in VirtualP**. With a PyArchInit database connected, forms, phases and
   stratigraphic relations go along.
3. In the browser page, **Presenta** and allow the camera. **Prova con il mouse** works without it.

When the chunk has a model, its part around the units goes too, textured and fixed: it is what is there today, and
the volumes of the real units are a veil over it. The card of a unit shows the photographs attached to it in
PyArchInit (the first four).

**Apri l'esempio** opens an invented tower, to try the gestures. From the command line:
`ppg plugin virtualp PROJECT.ppg [--chunk LABEL] [--no-open]`.

The application's own interface and voice commands are in Italian.

## Gestures

| Gesture | 3D model |
|---|---|
| Index finger | highlights a unit |
| Index and middle finger | show its form; again, on the same part or on empty space, close it (or the ✕) |
| Closing the hand on the unit you point at (pinch or fist) | takes it; open the hand to drop it |
| Open hand twisting on itself, like a screw | turns the model; twist as many times as you like |
| Closed fist, without having pointed at a part | holds the model: twist or move sideways to turn it, bend the wrist or move up and down to tilt it; open the hand and it stays there |
| Two index fingers moving apart / together | take apart / put back, following the fingers (by period when there is more than one) |
| Two closed hands, fists or pinching | apart or together enlarge / shrink, side by side move everything |
| Finger held on a button | presses it |
| Open hand, still | rest: does nothing |

Rebuilding and the views from above or below are on the buttons, or by voice. In «Aspetto» you can choose «Solo
indicare» (point only) or «Indicare e girare» (point and turn).

**You on the screen**: «Tu in piccolo», `N` or «mettimi in piccolo» puts you small at the bottom right, inside a ring of
light; once more («nascondimi») and you are gone, then back («figura intera»). Your hands keep working on the whole
screen. While Jarvis is explaining you become small by yourself, and then come back. How you start is chosen under
«Aspetto», «Quanto ti si vede»; without your full figure a background takes the place of the room.
**Inside the model** («Entra», or `E`): walk through the rooms with your palm, change floor with the flat hand.
**Plans by phase**: add GeoJSON polygons of the units, or an image per phase, in the builder.
**Photos, videos, PDF**: attach them to a unit in the builder; on the card, hold a finger on the thumbnail (or `M`),
then play and pause the video, turn the pages of the PDF, pick a paragraph.
**Original and reconstruction**: «Materiali veri», in the builder's panel of the model, shows the textures instead of
the hologram; when there are both the remains and rebuilt parts, the first button goes from «Insieme» (both) to «Com'è
oggi» (today) to «Ricostruita» (rebuilt), and by voice «in trasparenza» too; taken apart, the reconstruction rises and
the remains stay still.
**Measures**: «Misura», `L` or «misura la distanza»: two points, an area by points, one part or the whole model. If
the model is not in metres, write in the builder what one of its units is worth.
**Builder**: besides the model of the project you can add text slides, videos, before-and-after comparisons,
timelines, charts from a table (typed, pasted from Excel or from a CSV), a 3D model from a single file (GLB, glTF,
OBJ, STL, PLY, FBX), and choose which parts to show. Six drafts help you start.
**Read aloud**: with a PDF open «Leggi», `L` or «computer leggi» reads the chosen paragraph, or the page, with an
Italian voice installed on the computer (the text goes nowhere); «Basta leggere» or «smetti di leggere» stops it.
**Maps**: a «Mappa» scene goes down from the region to the site, with relief and buildings; it can carry the places
around with photos and texts, an orthophoto (GeoTIFF or image) and the 3D model standing where it belongs. «Più
vicino» (closer), «Più lontano» (farther), «Intorno» (around, `I`), «Satellite». It needs the internet.
**Collection**: under «Aspetto», photos, finds, plans, people and PDFs that do not become slides: ask Jarvis for them
while you present.

The textured survey model needs Open3D: the packaged application has it; with `pip`, install
`pyarchinit-photogrammetry[mesh]`.

«Cosa dire» (key `D`, or «cosa posso dire») lists the phrases that work at that moment.

Mouse: hover points, click pinches, wheel zooms. Keys: `S` take apart, `C` rebuild, `R` reset, `H` hide the
buttons, `F` full screen, `G` spin, `Esc` back.

## Jarvis: talk with the presentation

With an OpenAI key registered in the program (*Assistente* pane) a **Jarvis** button appears in the show. Ask it about
the excavation and it answers in Italian while moving the model: it shows units, takes the monument apart, changes
phase or scene, measures, goes from the remains to the reconstruction, points at the data of a chart, opens
attachments and reads the PDF pages. It knows the whole presentation, not only the open scene, and looks at the screen
when needed.

- **“Take us from Tuscany to San Gimignano”**: opens the map and goes down step by step.
- **“Search the web for…”**, **“show me pictures of…”**: answers with their sources, pictures from Wikimedia Commons
  with author and licence. Check them: a search can be wrong.
- **“How many vessels are there in unit 12?”**: queries the connected PyArchInit database, read-only, and shows the
  table if you ask. Personal data of the inventories (compilers, contacts) are left out.
- **“Give a three-minute guided tour”**: it does the telling, moving scenes and model. «Ferma la visita», `Esc` or an
  arrow stop it.
- **“Translate into English”** (`U`): subtitles for a foreign audience while you speak, with a voice too.
- **In the builder**: “add a slide about the foundation”, “put a map from Umbria to Assisi”, “undo”: it writes, you
  see and correct.

It reads the project with the same read-only tools as the program's assistant
(alignment, markers, DEM, clouds, model) and the units' forms, so you can ask it to look for problems and suggest what
to do.

**Acting on the project** (with the project open in the program): it can show views, select photos, draw stones, build
the DEM, orthomosaic, clouds or model again, segment units, export, run a script and save. What only changes the view
runs at once; the rest runs at once too (**Esegue subito**). Press that button, under **Opzioni**, (**Chiede
conferma**) to have a card to confirm instead, by mouse, finger or `Enter` (`Esc` refuses). A script written by the
model, shown in full, is always confirmed, by mouse or keyboard. Read it before confirming: it runs with all your
rights. What the program can undo can be undone from its *Edit* menu; save dialogs open in the program's window.
Jarvis works only in the page opened from the program.

The choices below are under **Opzioni**, above the Jarvis button. The «Appunti per Jarvis» (notes for Jarvis) of a
scene, which you write in the builder, are not shown: it uses them to tell the scene.

- **Microphone**: hold to talk (`J`, the button with the mouse, or a finger held on it) or always listening.
- **Language**: Italian, English, Spanish, French, German or Arabic; it answers in that one whatever you speak.
- **Voice**: complete model, cheaper one, or **«Conversazione continua»** (continuous conversation), chosen with the
  button before starting. In the continuous one (GPT-Live) the microphone is always open, you can interrupt by
  speaking and you choose the voice; it costs more and closes after ten minutes of silence.
- **Foto** and **Registra** (or by voice): pictures and a film of the presentation with your voice and Jarvis's,
  saved in `virtualp/registrazioni` in the project's folder. The browser captures only after a click or a key, so
  when asked by voice an **Avvia** button appears. Choose the presentation's tab when the browser asks. Sounds of
  videos and of the read-aloud voice are not in the film's sound.
- With the other two models Jarvis stops after five minutes of silence; OpenAI closes a conversation after one hour. While it is on, the
  fixed spoken phrases are off.

**What leaves your computer with Jarvis**: the room's audio, the texts of the presentation, the screen when it looks at
it and whatever it reads of the project and of the database, as they are (names, texts, documents, coordinates, file
names), sent to OpenAI and paid per use on your key. With the translation on, also your voice while you speak to the
audience. The key stays in
the program; the browser only gets a short-lived secret.

## What is downloaded, what stays on your computer

The server answers on `127.0.0.1` only, and camera and microphone are processed on your computer (except with
Jarvis, above). The Italian speech model (47 MB, Vosk, Apache 2.0) is downloaded when you choose **Scarica la voce**.

Maps and searches start only when you use them, and the services see your network address and what you ask: names of
places go to OpenStreetMap (Nominatim), the areas you look at to OpenFreeMap, Mapterhorn (relief) and EOX (satellite),
the places around and the pictures to Wikipedia and Wikimedia Commons. The satellite is EOxCloudless: **non-commercial
use only**. The sources stay written on the map: keep them visible.

Presentations are kept in the project's `.ppg.files` folder, under `virtualp/`; apart from the actions of Jarvis you confirm, the plugin only
reads your data.

License GPL-2.0-or-later; see [THIRD-PARTY.md](THIRD-PARTY.md) for what travels with it.
