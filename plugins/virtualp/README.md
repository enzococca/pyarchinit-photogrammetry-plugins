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
| Index and middle finger | show its form |
| Thumb and index together | move it; open to drop it |
| Four fingers sideways, thumb closed | turn the model |
| Palm to the webcam | move everything |
| Back of the hand to the webcam | view from below |
| Flat hand, thumb open | view from above |
| Fist held closed (about 1 s) | rebuild by phases |
| Fist that opens sooner | take apart (by period when there is more than one) |
| Two index fingers moving apart / together | take apart / put back, following the fingers |
| Two pinches moving apart / together | enlarge / shrink |
| Finger held on a button | presses it |

**Inside the model** («Entra», or `E`): walk through the rooms with your palm, change floor with the flat hand.
**Plans by phase**: add GeoJSON polygons of the units, or an image per phase, in the builder.
**Photos, videos, PDF**: attach them to a unit in the builder; on the card, hold a finger on the thumbnail (or `M`),
then play and pause the video, turn the pages of the PDF, pick a paragraph.
**Read aloud**: «Leggi», `L` or «computer leggi» reads the chosen paragraph, or the page, with an Italian voice installed
on the computer (the text goes nowhere); «Basta leggere» or «smetti di leggere» stops it.

The textured survey model needs Open3D: the packaged application has it; with `pip`, install
`pyarchinit-photogrammetry[mesh]`.

«Cosa dire» (key `D`, or «cosa posso dire») lists the phrases that work at that moment.

Mouse: hover points, click pinches, wheel zooms. Keys: `S` take apart, `C` rebuild, `R` reset, `H` hide the
buttons, `F` full screen, `G` spin, `Esc` back.

## Jarvis: talk with the presentation

With an OpenAI key registered in the program (*Assistente* pane) a **Jarvis** button appears in the show. Ask it
about the excavation and it answers in Italian while moving the model: it shows units, takes the monument apart,
changes phase or scene, opens attachments and reads the PDF pages. It reads the project with the same read-only
tools as the program's assistant (alignment, markers, DEM, clouds, model) and the units' forms, so you can ask it
to look for problems and suggest what to do.

**Acting on the project** (with the project open in the program): it can show views, select photos, draw stones,
build the DEM, orthomosaic, clouds or model again, segment units, export, run a script and save. What only changes
the view runs at once; the rest runs at once too (**Esegue subito**). Press that button (**Chiede conferma**) to
have a card to confirm instead, by mouse, finger or `Enter` (`Esc` refuses). A script written by the model, shown
in full, is always confirmed, by mouse or keyboard. Read it before
confirming: it runs with all your rights. What the program can undo can be undone from its *Edit* menu; save dialogs
open in the program's window. Jarvis works only in the page opened from the program.

- **Microphone**: hold to talk (`J`, the button with the mouse, or a finger held on it) or always listening.
- **Language**: Italian, English, Spanish, French, German or Arabic; it answers in that one whatever you speak.
- **Voice**: complete or cheaper model, chosen with the button before starting.
- **Foto** and **Registra** (or by voice): pictures and a film of the presentation with your voice and Jarvis's,
  saved in `virtualp/registrazioni` in the project's folder. The browser captures only after a click or a key, so
  when asked by voice an **Avvia** button appears. Choose the presentation's tab when the browser asks. Sounds of
  videos and of the read-aloud voice are not in the film's sound.
- Jarvis stops after five minutes of silence; OpenAI closes a conversation after one hour. While it is on, the
  fixed spoken phrases are off.

**What leaves your computer with Jarvis**: the room's audio and whatever it reads of the project, as they are
(names, texts, documents, coordinates, file names), sent to OpenAI and paid per use on your key. The key stays in
the program; the browser only gets a short-lived secret.

## What is downloaded, what stays on your computer

The server answers on `127.0.0.1` only, and camera and microphone are processed on your computer (except with
Jarvis, above). The only
download is the Italian speech model (47 MB, Vosk, Apache 2.0), when you choose **Scarica la voce**.
Presentations are kept in the project's `.ppg.files` folder, under `virtualp/`; apart from the actions of Jarvis you confirm, the plugin only
reads your data.

License GPL-2.0-or-later; see [THIRD-PARTY.md](THIRD-PARTY.md) for what travels with it.
