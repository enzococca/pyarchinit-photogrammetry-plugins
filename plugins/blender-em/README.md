# Blender and EMtools

*[Italiano](README.it.md)*

**[User guide](https://enzococca.github.io/pyarchinit-photogrammetry/plugins/blender-em/)**: what the project must hold, the em.json, the EM project, Blender live, the cameras with their photos, the way back from Blender, the sync with EMtools, the reconstructions on request.

A plugin of [pyarchinit-photogrammetry](https://github.com/enzococca/pyarchinit-photogrammetry)
(2.1.0 or later, 2.4.0 for the reconstructions on request; 0.1.3 runs on 1.3.4): the **3D proxies of the stratigraphic units**, the **photogrammetric survey** and
the **aligned cameras with their photos** in [Blender](https://www.blender.org) and in the Extended
Matrix of [EMtools](https://github.com/zalmoxes-laran/EM-blender-tools), kept up to date while the
work goes on, as the QGIS link keeps the drawings up to date; and what is modelled in Blender back
into the program, as the proxies of the units with their volume. Since 0.4.0 the assistant of the program also builds there, on
request, **reconstructive hypotheses**, which you accept as virtual units of the matrix or discard.

| | What | How |
|---|---|---|
| **The matrix** | the em.json of the site, written by PyArchInit (*Extended Matrix → Esporta sito in em.json…*, or *Esporta progetto EM per EMStudio…* with the whole `EM/` tree), EMStudio or EMtools 1.6; or built by the plugin from the PyArchInit database connected (*Crea l'em.json da PyArchInit...*, since 0.3.0) | an em.json linked is read, never changed: the units, their relations, epochs and colours, the shift of the project |
| **The pairing** | each proxy of the chunk (*Tools > Archaeology > 3D proxies of the units*) with its unit | by the `node_uuid` of the US form (a PyArchInit database connected), else by area, type and number, else by name; ambiguities said, not guessed |
| **The EM project** | `EM/proxies/<unit>.glb`, `RB/<chunk>/<chunk>.glb`, `ppg_scene.json` | the standard tree of s3dgraphy and EMtools 1.6; each proxy named as its node (`1.US12`), the name EMtools pairs a proxy object with |
| **Blender, live** | Blender opened on the EM project with a script of the plugin | the objects of the manifest imported and followed: a proxy built again is replaced within a second, keeping its object and the material EMtools gave it |
| **EMtools, live** | the selection shared with EMtools 1.6 | the program joins the WebSocket of EMtools' live sync (port 8788, wire 2, as EMStudio): a proxy picked in Blender selects its unit in the pane, a unit picked in the pane selects and frames its proxy in Blender |
| **Cameras and photos** | the aligned cameras of the chunk in Blender, each with its photo behind it | each photo undistorted with the calibration of its sensor (fisheye too, through pycolmap) and made smaller into `RB/<chunk>/foto`; the camera with its pose, focal length and principal point: looking through it, the survey and the proxies lie on the photo |
| **Back from Blender** | the objects modelled in Blender and sent with *Invia al programma* (PPG panel) | into the chunk as the proxies of their units (by node id or by name), a PLY in double precision with its volume (small holes closed first), area in plan and elevations; a proxy of the same name is replaced, and the object stays in Blender as the program's proxy |
| **Proxy in Blender** | the command `create_proxy_for_unit` of EMtools 1.6 | for the units picked that have no proxy, EMtools makes a box bound to the node, as large as the unit drawn in the chunk and with its top on the DEM (a unit drawn on an elevation or a section, program 1.10.0: centred on the surface of the elevation, since 0.1.3), to model and send back; EMtools must *Accept commands from EMStudio* |
| **Reconstructions** | the assistant builds what you ask in Blender and proposes it as a virtual unit (USVs, USVn, VSF) | through [rust-blender-mcp](https://github.com/EL4CTEO/rust-blender-mcp), installed on request; accepted, it goes into `<site>.recon.em.json` and into the chunk as a proxy ([below](#reconstructions-on-request)) |

## The EM project

```
<project>/EM/<site>.em.json        the matrix (PyArchInit's, EMStudio's)
<project>/EM/proxies/<unit>.glb    a proxy per unit, named as its node
<project>/RB/<chunk>/<chunk>.glb   the survey (reality-based), with its colours or its texture
<project>/RB/<chunk>/foto/         the photos of the cameras, undistorted
<project>/ppg_scene.json           the manifest the live script in Blender follows
<project>/EM/<site>.recon.em.json  the virtual units accepted, added to the matrix when it is read
<project>/recon.json               the reconstructions proposed, accepted and discarded
<project>/ppg_inbox/               what Blender sends back, until the program takes it
```

The folders come from the em.json (its project, or beside it as EMtools does), or from a folder
chosen when no em.json is linked; then the proxies keep the program's names (`US12`, `USM3`).
glTF is Y-up and Blender turns it Z-up. The coordinates are **shifted by whole metres**, since a
float32 keeps a quarter of a metre at four thousand kilometres: by the shift of the em.json (its
`geo_position`) when it has one, else by the lowest corner of what is written, rounded down. Once
chosen the shift stays, so an update never moves what Blender shows; it goes into the scene
(`ppg_shift`, and the `BL_x_shift`... EMtools reads from 3D Survey Collection, when not set).

A file is written again only when what it comes from changed, and **never over a file another
program wrote or changed** in the same folder (EMtools exports the proxies modelled in Blender
there): that is reported and left alone. A proxy gone from the chunk has its file removed only
when it is still the one written here.

## Blender

*Apri in Blender* writes the EM project and starts Blender (the newest `.blend` of the project when
there is one, else a new scene) with `blender_live.py`, which:

* imports the proxies into the collection `PPG Proxy`, the survey into `PPG Rilievo` (the faces no photograph saw, which the texture has grey, with the
  colours of the points of the survey, as on the web site) and the cameras
  into `PPG Camere`, with the unit, area, type, epoch, node id and volume as custom properties of each
  object;
* reads the manifest again every second: a proxy built again changes its mesh only (its object, its
  material from EMtools, its place in EMtools' lists stay), a proxy gone is removed;
* **never overwrites what was changed in Blender**: an object whose vertices are not those imported
  is *detached*, and the panel (*PPG* in the sidebar of the 3D view) lists it;
* loads the em.json into EMtools 1.6 (*Carica l'em.json in EMtools*, and by itself on a new scene),
  which pairs the proxies with the units by name;
* sends the objects picked to the program (*Invia al programma*): a glTF and a description in
  `ppg_inbox`, which the program takes with *Importa da Blender*, or by itself with the live update;
  when the program writes the project again, the object sent is adopted as the proxy, not duplicated.

With *Aggiornamento dal vivo* the program writes the EM project again, in the background, every
time the proxies, the model or the em.json change. Blender is found where it is installed, or where
*Scegli il programma Blender...* or `PPG_BLENDER` say.

## EMtools live

EMtools 1.6 hosts the live sync of the Extended Matrix: start it in Blender (EM panel, *Sync*), then
tick *Sincronizza con EMtools* in the pane. The program connects to `127.0.0.1:8788` (another port
in the settings of the plugin, `port`), says which matrix it has open (`client_info`), asks EMtools'
graph (`snapshot`: with no em.json linked the pane and the names of the proxies follow it), and
exchanges the selection (`select`). With *Proxy in Blender* it sends the command
`create_proxy_for_unit` (`command`, with its deterministic `cmd_id`, computed as EMtools and EMStudio
compute it) and reads the `command_result`. It never sends graph edits: the matrix belongs to EMtools
and EMStudio. It connects again by itself when Blender restarts. EMtools 1.5 has no sync: the files,
the cameras, the live script and the way back from Blender work the same.

## The em.json from PyArchInit

Since 0.3.0 the plugin builds the em.json itself from the US forms of the PyArchInit database connected in the
program (the *PyArchInit* pane), so the units go to Blender and EMtools without leaving the program:
*Crea l'em.json da PyArchInit...* (menu, pane, the *Progetto EM (Blender)* item) takes the site of the project
(else the site of the proxies, the one shown in the PyArchInit pane, or the one picked), asks where to write
`<site>.ppg.em.json`, never the name of PyArchInit's or EMtools' file (beside the project by default, beside the em.json already linked, in `EM/` when an EM project
folder is chosen) and links it to
the chunk; the pane, the export, Blender and the web site then use it as any em.json. It writes the subset of
PyArchInit's own *Esporta sito in em.json* the plugin reads and EMtools shows:

* a **unit** per US form: id the `node_uuid` of the form (else `<site>_<us>_<unita_tipo>`, as PyArchInit), name
  `<area>.<unita_tipo><us>` (`1.USM2`), the stratigraphic description, and `us`, `area`, `unita_tipo`, `sito`,
  `node_uuid` and the periods in `data`;
* an **epoch** per period and phase (`periodizzazione_table`, and those the forms name): id
  `epoch_<periodo>_<fase>` (a form with the period and no phase goes to the only phase of that period, else to the
  period itself), named by `datazione_estesa`, else `descrizione`, else *Periodo P fase F* (one label
  for two periods gets *(periodo P, fase F)*, as in PyArchInit), with its dates and a colour; `has_first_epoch`
  to the first period of each unit, `survive_in_epoch` to the later ones up to its last period;
* the **relations** of the forms (`rapporti`) as edges, through the program's own table: *Copre* / *Coperto da*
  → `overlies`, *Taglia* / *Tagliato da* → `cuts`, *Riempie* / *Riempito da* → `fills`, *Si appoggia a* /
  *Gli si appoggia* → `abuts`, `>` / `<` → `is_after`, *Uguale a* → `equals`, *Si lega a* → `bonded_to` (and
  the English and German words). A fact declared in both forms (*Copre 2* in US 1, *Coperto da 1* in US 2) is
  one edge, said from the later unit.

A unit without relations or without a period is written all the same (without edges, without an epoch). What
cannot become an edge is listed at the end, never guessed: a unit of another site (or of an area left out with
`--area`), a unit with no form, a relation the table does not know. A relation without its area looks in the
other areas of the site when its own has no such unit, as PyArchInit does. A number two forms share (US 2 and
USM 2 of one area) follows PyArchInit's exporter - the type written in the relation when it has one, else the
first form - and the choice is listed. A form written twice keeps the first, with the relations of both; a
`node_uuid` copied into a second form stays with the first (the second gets a node id of its own, and the
pairing of the proxies does not use a uuid two forms share). Cycles of the time order (US 1 over US 2 over US 3
over US 1, or a unit over one it *equals*) are reported and the edges written as declared: the matrix is the
archaeologist's to correct, in PyArchInit. A file already there is never written over without asking (the
command line wants `--force`).

## Reconstructions on request

The assistant of the program can build in Blender, on request, the part of a structure that is lost: it reads the matrix and
measures the remains, builds the hypothesis beside them and proposes it as a **virtual unit** of the Extended Matrix. You decide:
only what you accept enters the matrix and the chunk. It needs pyarchinit-photogrammetry 2.4.0 or later, Blender 4.2 or later, an
em.json linked to the chunk, and *rust-blender-mcp*, a free program that links the assistant to Blender. The rest of the plugin
works without it.

### Install

In the pane, under *Reconstructions*, **Install rust-blender-mcp...** says what it is about to do and asks before doing it:

* it downloads version 0.5.7 of [rust-blender-mcp](https://github.com/EL4CTEO/rust-blender-mcp) (6-7 MB, Apache-2.0 licence)
  from its GitHub release, checks its SHA-256 and keeps it in the data folder of the plugin, `bin/rust-blender-mcp-0.5.7`;
* it installs and enables the extension **Blender MCP (Rust)** in your Blender, which from then on starts with Blender. The
  installer of rust-blender-mcp also keeps a copy of itself in its own folder of your account.

Blender must be closed. *Check the installation* shows what rust-blender-mcp finds. To remove it: in Blender, *Edit > Preferences >
Extensions*, remove *Blender MCP (Rust)*; then delete the folder of the plugin above. **Windows on ARM**: rust-blender-mcp has no
build for it; the reconstructions made on another computer can be reviewed and accepted there too, but not built.

### How to ask

1. *Open in Blender*: the assistant builds only in the Blender opened from the program. One left open by an earlier session is not
   recognised: save and close it first.
2. Select a unit in Blender, if you like, and ask in the *Assistant* pane. Say the height, the shape and the epoch when you know them:
    * "Raise the wall USM 12 up to 2.40 m above its base, with the plan it has. It is of the Roman age."
    * "Close the opening between USM 4 and USM 5 with a round arch 30 cm thick, springing from their tops."
    * "Complete the circular structure of which USM 8 is left: same centre, thickness and height."
    * "Reconstruct the ancient walking surface in the area of US 20: the ground of the survey 30 cm lower."
    * "Reconstruct the tower in two phases: 4 m high in the first, raised to 6 m in the second."
    * "Raise the round tower USM 9 up to 7 m above its base, with the same batter as the remains."
    * "Raise the walls of the room USM 14 to 3 m, the outer faces leaning 5 degrees inwards and the inner ones upright."
    * "Raise the oval tower USM 101 to 6 m: outer face an ellipse of semi-axes 7.5 and 5 m, the long one to 60 degrees, wall 0.8 m thick."
    * "Build the enclosure along USM 102 with its top 1.5 m above the ground of the survey."
    * "Put some palms and a canal around it, to set the scene."
3. Each hypothesis appears in the pane as a card: type, epoch, what it completes or rests on, size, volume, what it is based on and
   what is guessed. Correct the type, the epoch, the area, or say that it is a later addition.
4. **Accept**: it becomes a unit of the matrix (USVs, USVn or VSF, with the first free number) and its geometry a proxy of the chunk.
   With a PyArchInit database connected you can have its US form written too: a form that is already there is never changed.
   **Retouch in Blender** selects its objects for you to work on; **Update from Blender** brings the new shape into the chunk.
   **Discard** takes its objects out of Blender, and one Ctrl+Z there brings them back. **Withdraw** takes an accepted one out of the
   matrix and of the chunk. When several hypotheses have nothing left to choose, **Accept the N that are ready...** accepts them together after showing their
   names: with *Realistic* on, the looks for the web site are prepared once at the end, and share the room the site gives. What goes wrong with one does not
   stop the others and is said by its name; after *Cancel* you are told how many were accepted, and no look is prepared.

Asking again about a hypothesis not accepted yet ("make it higher") replaces it, and keeps what you had chosen.

Walls, towers, stretches of a circle, oval walls and arches are made by the plugin from the measures the model gives, on the plan of the remains: they
are closed solids, with their volume. The rooms inside the walls stay open and, when the remains are in several stretches, all of them rise;
stretches that touch are kept a millimetre or two apart where they touch, for a cut made later in Blender (a door, a corridor) to leave the solid closed.
An oval wall is given by its centre, its two outer semi-axes, the bearing of the long one and its thickness, the same all round. The top of a
wall is level unless the request says otherwise: it may rise from one point to another (the side walls of a ramp), lie on a plane through three
points, or follow the height of the survey, of a proxy or of a ground made before, so many metres above it (an enclosure 2 m above the ground);
not together with a batter. When a cut leaves a solid open, the answer says so at once, with the other way of cutting to try.

**On the head of the remains.** What is reconstructed does not cover what exists. A wall, a ring or an oval can *stand on the remains of a
unit*: tell the assistant so ("raise the wall of USM 12 to 4 m on the head of its remains"; the field is `on` of the tool `solid`, and by hand
the same tools are used). The solid is then only what is missing:

* its underside is the head of the remains, stone by stone, read from the model of the survey every 2.5 cm (from the proxy when Blender has no
  survey) after plants and spikes thinner than 25 cm, or than half a thinner wall, are taken off, and goes 2.5 cm into it, so that no light passes. Joints
  and holes narrower than 25 cm are bridged, not filled;
* its faces are upright, on the plan you gave. Where the remains are further out, a ledge of them stays in sight; where they are further in, the
  plan comes in with them over a metre or so of wall, all its height, so that it never hangs out of them by more than 5 cm. A facing on the plan you drew
  stays the face of the wall though the core behind it stands higher, as long as the facing is preserved for more than the core rises above it;
  on lower remains than that - a foundation, a plinth - the wall goes with the taller face, and they stay in sight;
* where the wall is gone - a breach, a whole stretch - it starts from the ground. `z` is the lowest it may go and its top.

Behind a facing lower than the rest, the card says how much higher the remains stand and how far back: if that is a true face, draw the plan on it, or the solid covers it. When the volume of the solid
is more than 25 % away from what is missing on its plan (the traced one with `trace`), the proposal warns you: the plan is wider than the remains or out of place, or the solid came out wrong. Look at it in Blender.

A wall that follows a line is given by `path`: its points, its thickness, closed or not. One path through the stretches and the gaps of an enclosure
makes one wall. The proxy of the unit stays as it is; the hypothesis completes it with the part *missing*, and its volume is that part alone. On
the card: how much of the outline has a preserved face under it, the gap at the foot and how deep the solid goes in (95 % and the most, read every centimetre and a half along its finished foot, on the survey as it is, joints included; broken ends and corners apart).
The ledge is counted to the outermost preserved face, a lower facing too when it is preserved for more than it is lower than the head.
It is not for arches, battered, leaning or sloping walls. Its sizes are in metres: the project is to be in metres too. What the survey has between the remains and lies higher than
the top given stays inside the solid.

Upright is what is done unless you say otherwise: remains lean and bulge because they have moved, or because the wall had a batter, and the plugin
cannot tell which, so it does not carry their lean up into the hypothesis. Choose the plan that fits the head best, for the ledge and the overhang to be small: the card gives both
(median, 95 % and the most). Ask for faces that *follow the remains* (`faces: "follow"`) when their lean is the one of the building: they begin on the
edge of the preserved faces and go to the plan a centimetre for each four of height, with no step.

Ask for the plan to be *traced on the remains* (`faces: "trace"`: "raise the wall on its real edge, not on a regular ring") when the wall was never as regular as the plan
you draw. The plan is a guide then, within 90 cm: it is moved onto the preserved edge as an even curve, without the single stones, and the faces are upright on it. Of a wall
that goes round a place **both faces** are traced, so that it is as thick as the survey shows it, where it is thin and where it is thick (from two thirds of the thickness given to 40 cm more). The inner face is
read where the surface comes down to the fill; a head that is thinner than two thirds of the wall is one face left alone, and there, as where the inner face is buried or
gone, the new one goes from what is preserved before to what is preserved after. Where it is the outer half that fell, the outer face is put back
as far from the inner one as it is beside the break. The card says how far the plan was moved, the least, median and largest thickness (away from ends, corners and
arms), for how many metres the inner face was not read, and for how many the outer one is fallen. A plan that would move more than 1.3 m, or change a room by much, is refused: draw it nearer. Where a lower step runs along the wall, draw the guide near the right edge: one within 35 cm of it all round is not taken to the step.

**How much it covers.** At each proposal the plugin looks at the preserved faces of the units it completes or rests on - level lines from 360
places, outside and inside, and whether the solid is within 80 cm before them - and warns when it hides more than 2 % of them. The broken ends of a wall, which what is missing goes against,
do not count. Remains lower than 30 cm have no faces to look at: the answer says that they were not measured. A
ramp or a stair against a wall does hide some, and it is for you to say whether that is right.

When a proposal of the missing part, made of one solid, hides more than 15 % of them, the plugin works out, without building anything, the same solid from other starting heights, on the head of the remains, and with its plan traced on
the preserved edge. If one of them hides half as much or less, the proposal is refused once and the assistant is given that build, ready, with the two percentages. The same is done for a solid that covers
nothing because it hangs above the remains along more than 35 % of its plan. A solid that starts higher may stay
above the ground where the remains are lower: the answer says for how many metres. When you do want the remains covered, say so, and the proposal is taken as it is.

**Regular plans.** The outline a survey gives of a wall is uneven, and raised as it is it would draw flutes up the whole height. Walls are
regular: the plan taken from a unit becomes, ring by ring, straight sides with sharp corners, a circle or an ellipse, or a smooth curve when none of
them fits and the ring has no straight sides, each room with its own shape; sides nearly parallel or square are made so. This is done without asking only when no
point of the plan moves by more than 10 cm. The answer and the card say the greatest and the mean distance from the remains. A recess or a
projection less than 10 cm deep is smoothed with the rest: ask for "the plan as it is in the remains" to keep every unevenness.

When a regular shape would move the plan farther than that, the plan stays as it is, and the answer and the card say by how much and where, as "up to 31 cm on the north
side of the outer face, 3.2 m from its west end: perhaps a recess or a projection, or a fallen stone; so the bumps of the remains go up the whole height". Look there. If it was built, leave the plan as it is; if it is a fallen corner or a hollow, press **Make the plan regular (moves it by up to 31 cm to the N)** on the
card of the proposal. Only you can: the model cannot, whatever the request says, and the answer tells you of the button. The solid is made again in its place, as a retouch would,
the card says that it was your choice, the ledger keeps it, and one Ctrl+Z in Blender takes it back. Then the shape keeps within 10 cm of at least three quarters of each outline (less for a small room), and nowhere farther than 50 cm, or
than half the thickness of the wall, and the card says that a recess or a projection may have been closed. A plan drawn with few corners is left alone.

**Rooms filled.** A model sometimes copies the corners of a plan and loses its rooms. When a proposal closes rooms of the unit it completes, the model is told once,
and if it repeats it the card says "Fills 2 rooms of the plan of 1.USM2". Floors, roofs and vaults, by their name or their shape, are not
counted; a block built in thin courses is. You may accept it all the same.

**Battered walls.** What rises starts from the plan of the *top* of the remains, the highest level where they are still whole, and not from
their foot, which a leaning wall has wider. The assistant reads there how many degrees the outer faces and the inner ones lean, from the
outlines at nine heights over the upper two thirds - the rubble at the foot is left out -, with the spread between one stretch and another;
on less than 30 cm of height, or when the stretches differ by more than 5 degrees, it says that the batter cannot be measured: give it
yourself. When the faces lean differently - one face of a straight wall and not the other - it says from how many degrees to how many, for one batter does not describe them. It gives no number either for a batter that changes as much as it is,
or that takes the faces aside by less than two cells of the survey. **Where the outline of the unit is drawn matters**: the program cuts the proxy out of
the elevation model on it. Drawn at the foot of the wall, it leaves the faces as the survey has them; drawn on the edge of the top, the sides are those of
the cut, upright whatever the wall does, and the answer says that neither batter nor lean can be read there: give them yourself. Posts and stretches of
wall that end below the top, or thinner than 10 cm when the faces lean, are not in the plan, and the answer says how many. Where a ring - round or oval, also when no circle fits it - is gone over more than a quarter of its round, what is left does not tell a lean from a
batter: no lean is told, the faces near the ends of the gap - which slope down there - are left out, and where one side of the faces leans differently the answer says so ("from 4 to 12 degrees")
and gives no number for the other. With a narrower gap the lean and the batter may still be told, without those same faces. You may give any batter, for the outer faces and for the inner ones: every face is plane and has that lean. The inner faces are those around
a room, or those of a curved wall that look to its centre: of a straight wall on its own all the faces are outer ones, its two ends included, and lean alike. The ends of a stretch of circle stay upright. When the faces would meet below the top you asked for, the solid is not made and the
height where it stops is told. The outline of a survey, all of sides a few centimetres long, is made simpler for this, by 10 cm at most (less in a
thin wall), and the answer says by how much.

**Leaning towers.** When a whole tower leans, as where the ground has given way, its lean and its batter are told apart ("leans by about 7 degrees to the east; batter 5 degrees"; in a survey from above, which does not see what overhangs, within a degree or two for round, oval and one-room plans). With straight walls - an L, a U, several rooms - what is seen may be lean or batter:
then it gives no batter, and says from how many degrees to how many ("leans by between 4 and 8 degrees to the east; the survey does not tell the lean from the batter"); a range whose top is more
than twice its bottom says nothing, and no lean is told. What is raised on it stands upright, as the answer and the card say, also when you give its measures instead of the name of the
unit. Only you make it follow the lean, with the button **Follow the axis of the remains (7.5° to NE)** on the card of the proposal, there when the survey gives the lean as a number;
directions are bearings from north, clockwise. The model cannot, whatever the request says, and its answer tells you of the button. As with the plan made regular, the solid is made
again in its place, the card says that it was your choice, and one Ctrl+Z in Blender takes it back.

The model does not tilt it later either. On a solid raised on remains that lean, a rotation that is not about z, a mesh in place of its own, a modifier that bends it, an extrusion aslant are refused - also on what it hangs from, and on a copy of it -, and the answer tells you of the button; one that you made lean is no longer turned, mirrored or scaled differently on the three axes. It may be turned about z, moved, given a door: but the buttons make the solid again as it was when it was raised, and would take the change away. So after a change by the model the card no longer offers them, and the answer says so: to have them back the solid has to be removed and made again, then changed again. Once moved, the card no longer says how far the plan is from the remains either. For the same reason there are no buttons on solids made with an earlier version of the plugin. Nor does an instance of a collection show it a second time, since turned it would show it tilted: the model makes no instance of a collection that holds a solid raised on remains that lean, and puts no such solid into a collection that an instance already shows (the instances the model makes are known by a mark of theirs; those you make by hand in Blender are not), and duplicates it instead.

A retouch you made by hand would be lost with the buttons too. So the proposal remembers, of each solid, the number of triangles and the size it had when it was raised: when they are no longer those in Blender, the buttons stay off and say why; with the retouch undone they work again. The same happens when the assistant removes a solid and makes it again under the same name, with another shape: the buttons say it was changed after it was made, and a new proposal by the assistant sets them right. A retouch that changes neither - the solid only moved, or turned - is not noticed, and the button puts it back where it was.

An accepted reconstruction says how its solids are made now: when after the acceptance a solid no longer bears what said it raised upright, or leaning by your choice, or with its plan made regular - because it was made again, or changed by the model -, the card stops saying so when Blender is read again, and **Update from Blender** takes it out of the document of the hypothesis in the matrix as well. A retouch by hand that leaves the solid as it is for Blender does not change what the card says.

An ancient ground is laid on the survey at the distance you say. **One lower than the survey is
covered by it**, and by the proxy of the layer above: hide both in Blender (the eye in the list of the objects) to see it. The hypotheses
are plain shapes, at first of one colour: they show what is supposed, not how it looked. See *Hypothesis or realistic* below.

### Hypotheses and illustrative context

What is proposed as a unit is a **hypothesis**: it goes into the collection `PPG Ricostruzioni` of Blender, one
collection per epoch, and is seen through in the 3D view of the program. Plants, water, fields, people go into
`PPG Contesto ambientale`: they are **illustrative** - they help to read the scene, and are never proposed, nor written into the matrix,
the chunk or PyArchInit. In the pane they can be hidden or emptied.

The virtual units are written in a file of their own, `<site>.recon.em.json`, beside the em.json of the site, which is not touched:
PyArchInit and EMtools can write it again without losing them. A unit of the same time as the one it completes has the relation
`has_same_time` in the matrix; the US form says it in words and not as *Si lega a* or *Uguale a*, which state a physical bond.

### Hypothesis or realistic

*Look*, in the pane, is for the whole scene. **Hypothesis**, the one it starts with, gives each reconstruction the colour of its
epoch. **Realistic** shows it with the **masonry of the remains**: from the photographs of the model, on the best stretch of the unit it completes, the
plugin makes a sample that repeats without seams and lays it on the hypothesis at its scale, with the courses level and at the height of the
real ones. The first time it takes about ten seconds for each unit on a model of a million faces, and can be cancelled. Only how Blender shows the reconstructions changes: the matrix, the volumes, the US
form, the IFC and the 3D view of the program stay those of the hypothesis; the web site shows the look only of the hypotheses
whose look was prepared for it ([On the web site](#the-looks-of-the-hypotheses)).

You can also ask the assistant: "show the reconstructions with a realistic look", "go back to the plain colours". It turns the same switch, for what is already
proposed or accepted, and says which reconstructions have no good photographs and stay as they were.

* **Material**, on the card, while *Realistic* is on: *As 1.USM2* for each unit it completes or rests on, then plaster, mud brick, wood, palm
  leaves, ground, water. The masonry of a unit it only rests on - a stair or a ramp that completes nothing - is never taken by itself: you
  choose it, or the request asks for it. A unit without suitable photographs is listed but cannot be chosen, and the reason is below. The plugin starts from the first
  masonry that can be used, else from plaster (from ground for a surface); the assistant may propose another, but your choice counts more and stays
  when you accept, retouch or withdraw the hypothesis.
* *Little detail* means that the photographs show little from nearby; *small sample*, under about 3 m, that it may be seen to repeat. The sky a photograph leaves along the edge of a wall is kept out of the masonry.
* **The reconstructed masonry is a little paler than that of the remains**, of the same hue, and **a thin dark line of detachment**,
  two or three centimetres, runs where it meets them: it is meant so, as in a restoration, for what is added to be told from what was
  found. The paleness is measured on the remains as the model shows them, sun and shade, and is a step lighter; the line is drawn by the
  material and does not change the shape (a hypothesis that stands before the remains without touching them has it along its lower rim).
* **The proxies of the units that the photographic model shows hide by themselves**, for they would cover it with their colour; not when the model
  is missing or hidden, and never the accepted hypotheses. The proxies of what was dug away are seen instead, such as the fill of a pit or of a post-hole,
  a foundation trench, a floor that was removed, even of 3 cm: the model has only its cut, or what was under it. A hidden one you show again with its eye
  stays visible. Back in *Hypothesis* each is as you had left it.
* **Daylight**: when the scene has no lights of yours and has the world Blender starts with, the *Rendered* views have a soft sun from the south-west, 45
  degrees high, and a sky (*PPG Sole*, *PPG Cielo*), the same for the remains and for the hypotheses. The lamp Blender puts in every new scene,
  when it is as it was, is off meanwhile. *Hypothesis* takes the sun and the sky away, with what you changed in them, and puts your world and the lamp
  back: for a sky that stays make a new world. With lights or a world of yours the plugin touches nothing.
* Plants, water and ground of the context have their material in the box *Environment*, in both looks; with *Hypothesis* it is muted. What you
  choose, *None* included, the assistant does not change, not even when it makes the object again; an object removed from Blender loses its own.
* **Save a picture...** saves the 3D view of Blender as a PNG, 1600 or 3200 pixels along its longer side. In its corner is written *Hypothetical
  reconstruction*, with the units, how many other shapes not proposed are seen, the look and the date; the same words are in the data of the file. There are no coordinates, folders, names
  of people, nor your request. It replaces no file without asking. A *Rendered* view with Cycles is rendered on purpose, from where you look and with what you
  see: meanwhile, for little more than a minute at most, Blender does not answer. The settings and the last render of your file stay as they were.

Limits of the realistic look:

* The outline stays that of the shape that was built: straight edges, no stones standing out.
* On a round or oval wall that narrows towards the top the masonry is laid in bands of about a metre, each with its stones as wide as they should be
  at its middle: in a tower of 4 m radius, 10 m high, with a batter of 10 %, a stone is at most about 2 % wider or narrower than it is (laid all together it would
  be up to 14 %); these are computed, not measured on a picture.
* Over 60,000 faces, or on a shape made of thousands of loose pieces, the masonry is projected from three sides: the courses do not go round the wall.
* While you move or change an object the masonry moves with it; the courses go back to their height when it stands still.
* A Ctrl+Z in Blender may take the scene back to the look before: the pane still says *Realistic*. Press *Hypothesis*, then *Realistic*, to put it on again.

### Privacy

* **To the model** go your request and what it reads to answer: the names, types, epochs, descriptions (the first 200 characters) and
  relations of the units, the names and measures of the objects in Blender, with coordinates in the shifted frame of the project. With
  a model on this computer nothing leaves it.
* **Not** the shift, hence not where the site is, nor the paths of your files, the photos, the textures or any picture of the scene: the
  assistant looks at it in words. The privacy rules of the assistant apply as for any other question.
* The model cannot run Python in Blender, nor read or write files. It writes only in the two collections above: the proxies, the
  survey, the cameras and everything else in the file are read-only for it.
* Blender and rust-blender-mcp start without the environment variables the program was given in confidence: those with KEY, TOKEN,
  SECRET or PASSWORD in their name (the keys of the models, of a database, of the web). A .blend file runs the scripts of whoever made it.
* **What stays in the project.** Your request, word for word, is kept only in `recon.json`, in the folder of the EM project. In
  `<site>.recon.em.json`, which travels with the em.json, the request and the method are written after the same rules: without people and
  places the program knows, folders, addresses and positions; a model kept in a folder is only its name. The request is written neither
  in the description of the unit nor in the US form.
* What is taken out of those texts is what is plainly a position - two map or geographic coordinates together, a number of 6-7
  digits beside E or N - so that the excavation text stays whole. An unusual way of writing one may get through: read the file before
  you publish it.

### Limits

* A reconstruction is worth what it is based on: check the measures on the card, and the shape in Blender, before accepting. *Approximate*
  measures are those of the box around an object.
* The models differ a lot, and the same request may come out differently twice: short requests, with numbers, come out best.
* For one request: at most 40 rounds of tools, 100 steps in a build (about 45 when they are walls, towers and arches), and
  about two million faces added by it.
* A wall whose faces *follow the remains* may cross itself by some square centimetres just above the head, where a corner of the remains is broken.
* An object with a sheared scale (a turned child of a stretched parent) cannot be exported as it is: apply the scale first.
* What the program updates in Blender clears its redo (Ctrl+Shift+Z), not its undo.
* Closing the program closes the link, never Blender.

**How well a model does.** On 17 and 18 December 2026 Qwen4-35B-A3B, on the PCSS service, was asked in Italian ten reconstructions on two synthetic
trenches and one on a battered round tower, three times each, and what it built was measured (heights within 5 cm, plan within 10 %). With the tools as they
are now:

| | last round | all the rounds, while the tools were being mended |
|---|---|---|
| first trench | 15 of 15 | 12 to 15 of 15, in 17 rounds |
| second trench, the control | 14 of 15 | 11 to 15 of 15, in 10 rounds |
| battered tower | 3 of 3 | 1 to 3 of 3, in 11 rounds |

A first round, before the plugin made the solids itself, had given 5 of 15. The tools were improved on the first trench, so it says little of other sites, and two messages were mended after a failure seen on the control: it is not
wholly apart either. On the trenches about one request in ten failed over all the rounds; on the tower 7 of 30. Check the measures. What failed: a hypothesis built and then not
proposed, the opening of a door measured wrong, a base in two steps with the step at the wrong height, a tower begun from the ground instead of from the top of its remains, an arch begun 30 cm below the piers it had measured. Neither real remains nor
other models were tried.
`evaluation/run_recon.py` asks other models the same.

## On the web site

With program 2.1.0 or later, a web site of the survey (`ppg web build`, the pane *Pubblica sul web*) colours
the volumes of the units (product `proxies`) by the epochs of the em.json linked to the chunk, with a
legend and a switch per epoch: each unit goes into the group of its first epoch (`has_first_epoch`), in
the colour the em.json gives it (`#rrggbb`, else one of the program's). The epochs are ordered by their start;
one name in two graphs (a site split per saggio) stays two groups, named with their graph. The units with no
epoch, or not in the matrix, keep the program's colours in the group *Senza gruppo*. Only the names of the
epochs, their colours and the type, number and area of the units go to the site: nothing of the Blender scene
(`ppg_scene.json`, the paths of the EM project, the reference system or the shift of the em.json). A chunk
with no em.json linked (or one that cannot be read) is published as before; what EMtools sent live is not
used. On an older program the plugin works as 0.1.3 did.

With the program 2.5.2 or later each accepted hypothesis also has its name in the list of the 3D view - the one it was accepted with, as it was written - and
stands with those of the same unit (*Completes USM 12*, *Rests on USM 12*: the type and the number only, since what the unit is stays in its record, which you may not publish), so that a wall, a roof or a stair can be hidden by itself or with its kind.
A name in which there is a person known to the project, a folder or a position is not given, and the log says for which hypothesis when the site is made.

### On the restoration elevations

Since 0.5.0 the *Conservation* plugin (0.5.0) reads the hypotheses of the chunk, with the epochs of the em.json linked to
it, and draws them as dashed outlines on its restoration elevations. Blender does not need to be open.

### The looks of the hypotheses

Version 0.4.0 needs pyarchinit-photogrammetry 2.4.0, whose web site can show an accepted hypothesis as it looks in
Blender in place of its translucent volume. With *Realistic* on, **Update from Blender**, and sending an accepted
hypothesis to the chunk, also prepare its look for the web site; **Look for the web site**, on the card of a hypothesis
already in the chunk, does it again, and **Looks for the web site**, beside *Look:*, does it for every accepted
hypothesis in the chunk. Blender has to be connected; a card says *It has its look for the web site* when it has one.

What is made, by Blender, of the objects of the hypothesis:

* **one texture** of 256 to 4096 pixels a side (1024 at most with the program up to 2.5.0, whose site leaves out larger ones; about 7 mm a pixel, coarser for even materials as earth and wood, and when the looks of a chunk together would be too many), JPEG, of the **base colour** of the *Realistic* materials - the paleness
  and the line of detachment included, not the relief of the stones;
* **the shape thinned** to at most 20,000 faces (the plugin aims at 19,000), a glTF binary with the texture inside it;
* **a plan picture**, the hypothesis seen from above, transparent around it, with the bounds it covers.

They are written in `proxies/looks/` of the chunk, beside the proxy, as `<proxy>.glb` and `<proxy>.png`, and named in
the entry of the proxy (`"look"`), where the program finds them. The look is redone each time the shape is sent again
with *Realistic* on, and dropped when it is sent with *Hypothesis*, or the hypothesis is withdrawn: a look is always of
the geometry in the chunk. It carries **no names** of people, units or objects, **no folders** and **no coordinates** of
the site: its positions are relative to a point of whole metres written beside it, in the entry of the proxy, and
everything Blender makes for it is named `look`. The look is never in the PLY, the measures, the matrix, the US form or
the IFC. A bake that fails or is cancelled never stops the geometry: it goes into the chunk, and the pane says why the
look was not prepared.

Limits:

* A hypothesis retouched in Blender after it was sent needs *Update from Blender* first: its look is refused until the
  shape in the chunk is that of Blender.
* Hypotheses sent with an earlier version have no look until you press *Looks for the web site*.
* A few seconds of Blender for each hypothesis (Cycles), while Blender does not answer.
* Only the base colour: **no bump** (the stones are painted, not raised) and **no transparency**.
* The assistant cannot prepare a look: you press the button.

## Use

* *Plugin > Blender ed EMtools*: the pane, *Collega l'em.json del sito...*, *Crea l'em.json da
  PyArchInit...*, *Esporta nel progetto
  EM*, *Apri in Blender (aggiornato dal vivo)*, *Importa i proxy da Blender*, *Scegli il programma
  Blender...*; in the pane also *Proxy in Blender* and the switches *Aggiornamento dal vivo*,
  *Sincronizza con EMtools*, *Camere e foto*; the *Progetto EM
  (Blender)* item under the chunk in the workspace.
* Command line:

  ```bash
  ppg plugin blender-em status scavo.ppg --emjson Scavo/EM/Scavo.em.json
  ppg plugin blender-em export scavo.ppg --emjson Scavo/EM/Scavo.em.json
  ppg plugin blender-em export scavo.ppg --out Scavo --no-survey
  ppg plugin blender-em export scavo.ppg --cameras --photo-side 3000   # with the cameras and photos
  ppg plugin blender-em open scavo.ppg            # the em.json linked to the chunk
  ppg plugin blender-em take scavo.ppg            # the proxies sent from Blender, into the chunk
  ppg plugin blender-em emjson scavo.ppg --db pyarchinit_DB_folder/scavo.sqlite   # the em.json from PyArchInit
  ppg plugin blender-em emjson scavo.ppg --config config.cfg --site Scavo --area 1 --out EM/Scavo.ppg.em.json --force
  ppg plugin blender-em blender                   # the Blender programs found
  ```

Nothing beyond what the program carries: the em.json is read and written as JSON, the WebSocket is spoken with
the standard library, the photos are undistorted with pycolmap and OpenCV, the holes are closed with
numpy (no networkx, which the packaged program lacks), the live script runs in Blender's own Python.

## Tests

```bash
pip install -e .
pytest -q tests
PPG_TEST_BLENDER=/path/to/blender pytest -q tests/test_blender_live.py   # or a Python with bpy
PPG_TEST_BLENDER=... PPG_TEST_BMCP=/path/to/rust-blender-mcp pytest -q tests/test_recon_blender.py   # opens Blender windows
```

The em.json of [s3dgraphy](https://pypi.org/project/s3dgraphy/) 1.6 is read in a test when it is
installed; the sync runs against a host that speaks EMtools' wire, with the `cmd_id` checked against
the value EMtools 1.6 gives. The tests with Blender (or the `bpy` module) go the whole way round:
export, import into the scene, a proxy modelled and sent, taken by the program and adopted by Blender
without a duplicate; the cameras registered on the undistorted photos.

`tests/test_recon_blender.py` runs the reconstructions in a real Blender with a user folder of its own; without `PPG_TEST_BMCP` only
what needs Blender alone. `evaluation/run_recon.py` asks a model five reconstructions on a synthetic trench (`--control`: on a second one; `--battered`: one on a battered tower) and scores their geometry
(height, footprint, openings): see its first lines.

Licence: GPL-2.0-or-later, like the program the plugin runs in. Author: Enzo Cocca.
