# encloSURE

Make a PCB and its enclosure fit each other.

Give EncloSURE the enclosure you modelled (a STEP from Onshape, SolidWorks or any CAD) and it:

1. **Reads the enclosure**: the inside cavity, the floor, the lid's underside, each standoff (and
   the screw its hole takes), and every opening in the walls, floor and lid.
2. **Starts the board for you in KiCad**: the board outline that fits the cavity, a mounting hole
   on every standoff sized for its screw with a keepout for the screw head, the tallest part
   allowed on top and underneath, and a marker where each wall or lid opening lands on the board.
3. **Checks the finished board**: drop in KiCad's 3D STEP export and it seats the board on its
   standoffs (by matching mounting holes), then reports every collision, part too tall for the
   lid, connector off its opening (or an opening too small for it), mounting hole off its
   standoff, and edge too close to a wall. Each problem comes with the fix, and a move in KiCad
   coordinates where a move fixes it. You get a punch list and a 3D view with the problem parts
   in red.

It is built to sit beside [Backplane](https://github.com/i2cjak/Backplane): `skills/enclosure-fit`
is a skill an agent there can follow to run the check, apply the KiCad moves, and re-check.

![3D view of the sample](docs/sample_view.png)

It also works the other way round: give it a finished board and it designs the box around it
(`enclosure frompcb`), and when a fit check asks for KiCad moves, `enclosure fix` applies them to
the `.kicad_pcb` for you.

## Just a box

Not every project needs the board side. `enclosure box` makes an enclosure from a size and a
few choices, as STEP files you open and keep editing in Onshape or SolidWorks (they import as
solid bodies, ready for direct edits or new features), plus STL files to print:

```
enclosure box --size 120x80x45 --lid screw --standoffs rect:100x60 --standoff-screw M2.5 \
    --cutout left:rect:9.5x3.8r1@0,9 --cutout lid:round:12@30,0 --flange 10 -o my_box
```

![A screw-lid box with standoffs, a USB-C cutout and mounting ears](docs/box_screw_lid.png)

This writes `base.step`, `lid.step`, `assembly.step` (the lid in place), `base.stl`, `lid.stl` (lid
flipped for printing) and `box.json`, the settings. `enclosure box --from my_box/box.json --lid
snap -o my_box_v2` rebuilds it with one thing changed.

| Choice | Flags | Default |
|---|---|---|
| Size | `--size LxWxH` (the space inside), `--outer` to give the outside instead | 100x60x40 |
| Walls | `--wall`, `--floor`, `--radius` (outside corners, 0 for square) | 2, 2, 3 mm |
| Lid | `--lid screw` (corner posts), `friction` (press-in lip), `snap` (lip with a rib that clicks into a groove), `slide` (panel in grooves, open end), `none` | screw |
| Lid details | `--lid-thickness`, `--lip` (0 for none), `--clearance` (gap between mating parts per side) | 2, 3, 0.2 mm |
| Lid screws | `--lid-screw M2..M4`, `--lid-screw-hole tap` (thread-forming pilot), `insert` (heat-set), `clearance` (through, for a nut) | M3 insert |
| Board standoffs | `--standoffs rect:AxB` or `x,y;x,y`, `--standoff-height`, `--standoff-screw`, `--standoff-hole` | none |
| Inserts | `--insert-hole`, `--insert-depth`: check your insert's datasheet, brands differ | per screw |
| Cutouts | `--cutout FACE:PRESET@a,b` (see below), `FACE:rect:WxH[rR]@a,b` or `FACE:round:D@a,b`; FACE is `left right front back lid floor` (or -X +X -Y +Y); on a wall, a is along the wall from its centre and b the height above the inside floor | none |
| Mounting ears | `--flange` (how far out), `--flange-screw` | none |
| Sealing | `--gasket D`: an O-ring cord groove in the lid, pressing on a ledge inside the walls (screw lid only; about 25% squeeze) | none |
| Vents | `--vent FACE:WxH@a,b[:slot[:pitch]]`: slots filling an area (repeatable) | none |
| Feet | `--feet D`, `--feet-depth`: four recesses under the floor for stick-on rubber feet | none |
| Hanging | `--keyholes M3/M4`, `--keyhole-spacing`: two keyholes in the floor | none |
| DIN rail | `--din-rail`: a TS35 clip under the floor (print a test first; the latch is sprung plastic) | off |
| Labels | `--label FACE:TEXT@a,b[:size[:depth]]`: raised text, or recessed with a negative depth | none |
| Snap-in pins | `standoff_hole: "pin"` in box.json, or "Snap-in pins" on the page: a split peg with a barb goes up through each mounting hole and the board clicks down | screws |
| Card guides | `card_slots: [x, ...]`, `board_thickness`: rails on the front and back walls hold a board standing across the box | none |
| Windows | `windows: [{face, size, at, panel, panel_t}]`: an opening with a recess behind it for a clear panel or a display's glass, glued in from inside | none |
| Lid posts | `lid_standoffs: [[x, y], ...]`, `lid_standoff_height`, `lid_standoff_screw`: posts hanging from the lid for a display or button board behind it | none |
| Batteries | `batteries: [{cell: AA, AAA, 18650 or 21700, count, at, axis}]`: a cradle on the floor with room for spring contacts | none |
| Cables | `tie_points: [[x, y]]` (zip-tie anchors), `cable_notches: [{face, at, d}]` (a U in the top of a wall the lid closes) | none |
| Material | `material`: PETG, PLA, ABS or ASA, for the weight estimate | PETG |
| Clamshell | `--lid clamshell`, `split` (0.2 to 0.8 of the inside height): two shells with a tongue and groove, screwed from the top; for tall or handheld boxes | |
| Light pipes | `light_pipes: [{at, d}]`: tubes from the lid to 1 mm above each LED, for a light pipe or clear rod | none |
| Heat | `power_w`: the air's rise over the room, sealed and with the vents (a rough still-air estimate) | 0 |

Every box also says how to lay each part on the print bed, writes `support_enforcers.stl` (blocks a
slicer can use to force support in the flat-topped wall openings) when it needs one, reports a rough
weight and print time, and flags what prints badly: walls under
1.2 mm, flat-topped wall openings over 10 mm that need bridging or support, round wall holes without
teardrops, and raised text under 4 mm.
| Printing | `--no-teardrop` (round wall holes over 5 mm get 45° sides with a short flat top by default, so they print without support and stay their own height), `--bottom-chamfer` (against first-layer squish), `--no-ribs` (gussets at the standoffs' feet) | on, 0.4 mm, on |
| Output | `--format step` (STEP and STL), `onshape` (an Onshape custom feature), or `both`; `--no-stl` | step |

Positions are from the centre of the inside, Z up. A box made this way reads straight back into
`enclosure read`, `limits` and `fit`, so a board can be designed into it later. Each run also
lists checks worth a look: an insert hole deeper than its post, a gland whose locknut will not
clear the floor, a keyhole under a standoff.

### Presets

`--cutout back:pg9@20,20` cuts the hole for a named part. `enclosure presets` lists them. Each
size is the maker's recommended hole where one is published, otherwise the thread plus 0.5 mm;
check the datasheet of the exact part you buy.

| Preset | Hole, mm | From |
|---|---|---|
| `usb-c` | 9.5 x 3.85 | USB4105 receptacle face 8.94 x 3.31 mm (DigiKey) + 0.25 mm/side |
| `keystone` | 14.9 x 19.2 | keystone module cutout 14.9 x 19.2 mm (Delock) |
| `pushbutton-22` | ⌀22.3 | 22 mm pushbuttons mount in a 22.3 mm hole (Omron) |
| `toggle-1/4` | ⌀6.5 | 1/4-40 bushing (6.35 mm) + clearance |
| `toggle-15/32` | ⌀12.2 | 15/32-32 bushing (11.9 mm) + clearance |
| `pg7` | ⌀12.7 | PG7 gland, clearance hole 12.5-12.7 mm (VIOX) |
| `pg9` | ⌀15.4 | PG9 gland, clearance hole 15.2-15.4 mm (VIOX) |
| `pg11` | ⌀18.8 | PG11 gland, clearance hole 18.6-18.8 mm (VIOX) |
| `pg13.5` | ⌀20.6 | PG13.5 gland, clearance hole 20.4-20.6 mm (VIOX) |
| `pg16` | ⌀22.7 | PG16 gland, clearance hole 22.5-22.7 mm (VIOX) |
| `pg21` | ⌀28.5 | PG21 gland, clearance hole 28.3-28.5 mm (VIOX) |
| `m12` | ⌀12.5 | M12x1.5 gland or M12 vent plug: 12 mm thread + 0.5 mm |
| `m16` | ⌀16.5 | M16x1.5 gland: 16 mm thread + 0.5 mm |
| `m20` | ⌀20.5 | M20x1.5 gland: 20 mm thread + 0.5 mm |
| `m25` | ⌀25.5 | M25x1.5 gland: 25 mm thread + 0.5 mm |
| `m8-panel` | ⌀8.5 | M8 panel connector: 8 mm thread + 0.5 mm |
| `m12-panel` | ⌀12.5 | M12 panel connector: 12 mm thread + 0.5 mm |
| `iec-c14` | 27.5 x 20 | IEC C14 snap-in inlet, for 1 to 3 mm panels (Interpower) |
| `fuse-5x20` | ⌀13 | Schurter FEF fuse holder (its 12 mm flat is left out: tighten the nut well) |
| `fan-40` | ⌀37 + 4 x ⌀3.5 on 32 | San Ace 109P0412H3013, Noctua NF-A4x10 |
| `fan-60` | ⌀57 + 4 x ⌀4.5 on 50 | San Ace 60GT25 mounting reference |
| `fan-80` | ⌀76 + 4 x ⌀4.5 on 71.5 | San Ace 9G0824G102 |
| `drain` | ⌀3 | 3 mm drain hole |

A fan preset adds its four screw holes as plain round cutouts, so every output (STEP, Onshape,
SolidWorks, drawings) gets them. The fan openings are the frame less about 3 mm, a choice rather
than a maker's figure.

### Hinged lid

`--lid hinge` puts five knuckles along the +Y edge (three on the base on 45 degree wedges, so the
base prints upright without support; two on the lid, flush with its top so it prints top down) and a
snap rib on -Y to hold it shut. The pin is a piece of 1.75 mm filament through a 2.1 mm hole; melt
its ends. The lid was checked to swing all the way over without touching the base. Onshape and the
SolidWorks macro make it as a press-fit lid without the knuckles, and say so.

### In SolidWorks: a macro

`--format solidworks` writes `enclosure_box.swb` next to the STEP. In SolidWorks: Tools > Macro >
Run, pick the file. It builds the box as features (extrude, fillet, shell, posts, standoffs, lid,
cutouts) so it stays editable, and the command lists what it leaves out. It has not been run in
every SolidWorks version yet: send any error it gives.

### In Onshape: the custom feature

`--format onshape` (or `both`) writes `enclosure_box.fs`, an Onshape custom feature with your
settings as its defaults. To use it:

1. In an Onshape document, add a Feature Studio (the + at the bottom left, "Create Feature Studio").
2. Select everything in it, paste in the file's text, and commit.
3. In a Part Studio, find **EncloSURE Box** on the toolbar's custom features (in another
   document, add it with "Add custom features" first).

It makes the Base and Lid as parts, and every setting stays editable in the feature's dialog:
size, walls, corner radius, screw or friction lid, lip, corner posts, a rectangle of board
standoffs, and round or rectangular cutouts (with rounded corners) on any face. Vents, feet,
windows, card guides and the bottom chamfer come along too, at the sizes you set, and follow the box
when its size changes in the dialog. Gaskets, keyholes, the DIN clip, labels, ears, gussets, pins
and teardrops are in the STEP only, and the command lists which of your settings the feature leaves
out. Run `--format both` to have both. The geometry was checked in
Onshape against the STEP build (the base's volume matches within 0.01%).

## Describe it in words

```
enclosure describe "Arduino Uno, USB-C, two buttons, OLED, wall-mounted, splash-proof" -o first
```

A first box and the KiCad board to start in, from a few words. It reads keywords, not meaning: a
known board (Raspberry Pi, Pi Zero, Arduino Uno or Mega, with their published mounting holes) or a
size like 80x50; connectors and controls by name and count (USB-C, micro-USB, Ethernet, barrel jack,
SMA, BNC, toggle, 22 mm buttons, buttons, LEDs, glands); a display (OLED, 16x2 LCD, TFT: typical
window sizes, set yours from the module); batteries (AA, AAA, 18650, 21700); and where it lives
(splash-proof, wall-mounted, DIN, on a desk, hot). Everything it assumed is listed, and wall openings
start spread round the walls, to move to where your connectors are.

## Describe a custom part

On the web page's Home screen, type what you want ("a bracket to hold a 32 mm pipe 40 mm off a wall with two M4 screws") and press Make it.
A language model reads it and does one of three things: opens one of the listed parts with your sizes filled in, lays out a hinged case from
the things you listed, or, when nothing listed fits, writes a short build123d recipe for a new shape. You can ask for changes in words, edit
the recipe yourself, and download STL, STEP and the recipe.

It needs an Anthropic API key in the server's environment as `ANTHROPIC_API_KEY` (never in a file or the repository). `ENCLOSURE_AI_MODEL`
picks the model (default `claude-sonnet-5-5`). Without a key the box says it is switched off.

A recipe is code from a model, so it is run fenced in (`enclosure/sandbox.py`): it is read first and refused if it imports anything but
build123d and math or reaches for files, it runs in a separate process with none of the server's environment, as an unprivileged user when
the server is root, with a time limit. That is a fence and not a vault: keep the page behind its password. A new shape has not been tested
the way the listed parts are, so measure it in the slicer before printing.

## A box around a board

```
enclosure frompcb board.step --lid friction -o my_box     # KiCad's STEP export, with 3D models
```

The box is sized around the board: a gap each side (1 mm), less on an edge with a connector so its
face sits close to the outside where a plug reaches it; a standoff under every mounting hole for the
screw it takes, tall enough to clear parts underneath; the inside height clears the tallest part plus
headroom and the lid's lip; and an opening in front of every part that reaches an edge, its face plus
0.5 mm a side (or the datasheet cutout from `--parts parts.json`). A screw lid's corner posts would
land on a board that fills the box, so with a screw lid the box grows along one axis to clear them
(the notes say which); a press-fit or snap lid doesn't need that. The board is then checked inside
the box (`my_box/fit/`), and `my_box/box.json` holds every setting to change with `enclosure box --from`.

The board can also be just the `.kicad_pcb` (`enclosure frompcb board.kicad_pcb`): its Edge.Cuts
outline (lines, arcs, rectangles, circles, polygons, any shape), its mounting holes and each
footprint's courtyard become the board, with heights from parts.json or typical ones for each kind of
part (listed in the notes), so openings land where the connectors really are.

A second board stacked on the first (a Raspberry Pi HAT, an Arduino shield) comes in with
`board2`/`pcb2` on the page or the API and a gap between the boards (11 mm by default): its plate is
PCB2 and its parts are named like `J1/top`, so they count for room and get openings like any other. `enclosure describe
"... wall-mounted" --pcb board.kicad_pcb` does the same and adds what the words say.

## Fixing the board

```
enclosure fit base.step board.step --lid lid.step -o fit
enclosure fix board.kicad_pcb fit/report.json -o board_fixed.kicad_pcb
```

`fix` moves each footprint the report asks to move (a connector onto its opening, a mounting hole
onto its standoff) and writes a new file; the original is left alone. Re-export the STEP from KiCad
and check again. Problems a move can't fix (a part too tall, an opening too small) are listed.

## Fixing it automatically

A connector sitting beside an empty opening on the same wall is paired with it: the finding says how
far to move it, and the fixed `.kicad_pcb` has it moved there.

```
enclosure autofit base.step board.kicad_pcb --lid lid.step -o autofit
```

Round after round: export the STEP with `kicad-cli` (Backplane's, through `$BACKPLANE_KICAD_CLI`,
inside Backplane), check, move what the check asks to move, until the board fits or a round asks for
nothing a move can fix. Your board is left alone; the result is `autofit/board_fixed.kicad_pcb`, with
each round's report beside it. The `enclosure-fit` skill tells an agent in Backplane to use it.

## Worst-case gaps

`enclosure fit` (and the page's fit check) also writes `tolerances.json`: each board edge's gap and
each screw's play once the fab's outline tolerance, where the printer puts things and the plastic's
shrink all go the wrong way at once, with a warning where the board may not drop in or a screw may
not go in. The figures are typical (±0.2 mm board outline, ±0.1 mm holes, ±0.15 mm printing, PETG
0.4% shrink); change them in `enclosure.tolerance.Tolerances`. The fit check also tests the board
itself against the box now (corner posts, ribs, a gasket ledge), not only its outline's box against
the walls, and `limits` draws the board's outline round whatever is at board height.

## Fit test print

`enclosure coupon -o coupon` (or "Print a fit test" on the page) writes a plate of pockets and six
plugs, each smaller by a different gap per side from 0.10 to 0.35 mm, the gap printed on each. Print
both, try each plug, and set the box's fit gap to the one that fits the way you want.

## Drawings

```
enclosure drawing my_box --standard asme --part-number ENC-001 -o drawings
```

An ASME (inch, Y14.5) or ISO (mm) drawing of the base and lid as PDF and SVG, made by the
[draftwright fork](https://github.com/ethanmarshall/draftwright-rust): build it (`cargo build
--release`) and set `DRAFTWRIGHT` to the binary. It works on a drilled bought box too, for a
machinist. The web page has it built in (the Dockerfile builds draftwright at a fixed commit).

## Exploded assembly and parts list

```
enclosure assembly my_box/box.json --board board.step -o assembly
```

The base, board, lid and screws pulled apart along Z, drawn by draftwright's assembly pack with
balloons and a parts list (`assembly/pack/pack.pdf`), plus `parts_list.csv` (screws sized to stock
lengths, inserts, the O-ring cord, feet and panel parts) and the exploded STEP.

## Parts: screws, nuts, washers, springs, clips

```
enclosure part screw size=M3 length=12 type=button          # a reference ISO 7380 button head screw
enclosure part nut size=M8 mode=print                        # a nut to print, threads 0.2 mm oversize
enclosure part compression_spring d=1 od=10 free_length=20 coils=8 working_length=14
enclosure part list                                          # every part and its settings
```

Each part comes as STEP and STL with a notes file, and the page's Parts tab draws it as you change it.

- **Reference** parts are the standard part at its standard size, from
  [bd_warehouse](https://github.com/gumyr/bd_warehouse)'s tables: socket, button, flat, hex, pan
  and set screws (ISO 4762, 7380, 10642, 4017, 14583, 4026; ASME B18.3 and B18.6.3 in inch sizes), hex,
  thin, square, flange and cap nuts, plain washers (ISO 7089 to 7094) and heat-set inserts. Inch hex
  nuts follow ASME B18.6.3 and B18.2.2. Threads are drawn plain so assemblies stay quick; turn on
  `threads=true` to model them.
- **For printing** (`mode=print`), threads are always modelled, `clearance` (0.2 mm by default)
  smaller on bolts and bigger in nuts and holes, so a printed bolt turns into a printed nut. Under M6
  the page says printed threads come out rough and suggests an insert.
- **Springs**: compression (closed, closed and ground, or open ends), extension (a crossover loop
  each end) and torsion (tangent legs). The rate, solid height, force at your working length and the
  wire's stress against what it takes are worked out as in Shigley's *Mechanical Engineering Design*
  (music wire, 302 stainless or hard-drawn steel). Printed springs get a rough rate and a warning.
- **Clips**: a snap-fit hook with its strain, push-on and pull-off forces (the straight-beam
  formulas from the Bayer snap-fit guide), a snap-in cable clip, a cable-tie mount, a board edge
  clip, and the DIN rail clip on its own plate. The strain limits for printed plastics are rules of
  thumb: print one and try it.
- **Gears and pulleys**: involute spur gears (bd_warehouse) with a bore, hub and set screw; GT2 timing
  pulleys from the tooth count (pitch diameter = teeth x 2 / pi, outside 0.508 mm smaller), with a
  round-bottomed stand-in for the GT2 groove.
- **Knobs and caps**: knobs for 6 mm D-shafts (4.5 mm flat), round shafts with a set screw, or
  knurled shafts; button caps for tactile switches that report the panel hole to cut.
- **Hinges and latches**: a two-leaf hinge with a filament or M3 pin, and a snap latch with its keeper.
- **Gridfinity bins and baseplates**: bins in whole 42 mm grid and 7 mm height units with a stacking
  lip, dividers, a label tab, and magnet or M3 screw holes; open-bottom or magnet baseplates.
- **Wheels**: a round or D bore (with a hub and set screw), or pockets for 623, 625, 688, 608, 6000,
  6001 or 6200 bearings (one each side when wide enough); a flat, rounded, O-ring tyre or V-groove
  tread, and lightening holes. The O-ring tread reports the O-ring size to buy.
- **Grommets**: for a round panel hole, with a groove the panel's thickness; split down one side to
  slide onto a wired cable, or with a membrane to pierce. Print in TPU, or buy the rubber one.
- **Dowel pins**: ISO 8734 reference pins with the hole to make, or printed pins lying on a flat.
- **Snap rings**: DIN 471 (shaft) and DIN 472 (bore) retaining rings with the groove's diameter and
  width (rounded from the standards: check your supplier's table).
- **Thumb screw caps**: a printed head (knurled, winged or star) that presses onto a standard socket
  head cap screw, metric or inch, in a pocket with crush ribs; the screw's own thread does the work.
- **Test print** (`test_print`): a strip of threaded holes at several clearances with a bolt for each,
  and snap hooks of three undercuts with a plate to push them through. Print it once; the clearance
  that turns by hand is the one to use.

### Print plate

`POST /api/plate` (the Print tab) lays the box's printed parts and any parts
out on your bed, each turned the way it prints best, as a 3MF. With PrusaSlicer on the server (the
Docker image has it) it also slices the plate for the real print time and grams, which the summary
PDF and parts list then use. The times come from PrusaSlicer's default printer settings: your own
profile will differ.

## Made another way

The Quick box tab's "Made another way" makes the same inside size and holes as:

- **Bent sheet metal**: a base (floor, end walls, side lips) and a cover (top and sides) that screws
  to the lips, as flat pattern DXFs with bend lines (layer BEND) and a formed STEP. Flat lengths use
  the bend allowance BA = (pi/2)(R + K t) per bend; check your shop's K-factor or bend table. It is
  checked against RMFG's published rules (flat size, stocked thicknesses, flange length, U-channel
  proportions, holes 2 x thickness + bend radius from bends, small holes, tapping, powder coat), and
  the lip screws are placed to pass them.
- **Laser-cut panels**: six panels with finger joints from one DXF, outlines grown by half the kerf.
- **A moulding check**: draft on faces along the pull, even walls, boss and rib thickness against the
  wall, inside corner radii, the wall range for the resin (Protolabs' table), and openings that need
  side actions in the mould.

## Other shapes

The Other shapes tab makes a round box with a screw-on cap (a coarse printed thread, standoffs on a
circle, side and cap holes), and a box shaped to any closed outline you draw and export as DXF
(circles inside it become standoffs).

## Guide

The Guide tab collects the rules of thumb for drawing a box yourself in Onshape or SolidWorks: walls,
fits, lids, screws and inserts, holding the board, openings, printability, snap fits, heat, sealing,
assembly, CAD workflow, sheet metal (with RMFG's published limits) and moulding.

## More on the box

- **Screws**: board and lid screws are picked from stock lengths so they never bottom out and bite
  enough (or give your own length); a screw that's too long or too short is flagged. The assembly
  uses real ISO 4762 screws and heat-set inserts.
- **Sections**: dividers split the inside into compartments, fixed walls or removable plates that
  slide into rails (printed as their own parts), each with an optional cable gap on top. "Make an
  even grid" on the page sets up N x M sections; the notes list each section's inside size. They stop
  under the lid's lip on their own.
- **Honeycomb vents**, counted in the temperature estimate.
- **Battery door**: an opening in the floor with a flush door that screws on (the door is its own part).
- **Cable strain relief**: a hole for the cable and a clamp bar on two posts inside.
- **Wall bracket**: a French cleat under the floor and a bracket to screw to the wall.
- **Stacking**: pins on the lid and sockets under the floor.
- **Getting the board in**: the fit check lowers the board in from above and says whether anything
  stands over it, and whether connectors reaching into wall openings need the board slid or tilted in.
- **Text and artwork**: labels can turn to any angle and be bold; artwork is a logo or drawing from an
  SVG or DXF (filled shapes solid, lines as strokes), any width, turned, raised or engraved. On the page,
  "Place on the model" then a tap on the 3D view sets the face and position.
- **Handles** on the lid or any wall: a bar handle or pull knob (their own parts, screwed on), a
  finger grip pocket in a wall, or strap loops for a webbing strap.
- **Make page**: the front page lists everything there is to make, in groups, with a search box
  (it knows other names: "zip tie", "phone holder", "circlip"). Pick one and you're at its sizes.
- **My presets**: save a part's or a hinged case's settings under a name in the browser; they show
  on the Make page. The printer bed and plastic are remembered too. Asking the server for the same
  thing twice is answered from memory.
- **Useful printed things** (Parts tab): shelf bracket, corner brace, pipe clamp, pegboard hook,
  wall holder with a pocket to size, cable comb, raceway with a snap-on lid, desk grommet, bit
  holder, tool rack, sanding block, drill guide, foot, tube end cap, shim or wedge, hole plug,
  drawer organiser, battery storage block, fan guard and fan size adapter. Each is built the way
  it prints, without supports.
- **A simpler menu**: Home (everything, searchable), Boxes (with the kind of box picked on a second
  row), Parts and the Design guide.
- **Measure and replace**: a bushing, a plate with holes, a slip-on cap, an edge clip and a spring clip
  for a round handle, each from a few caliper readings.
- **Circuit board mounts**: a standoff plate or a corner tray for a Raspberry Pi (3, 4, 5, Zero,
  Pico), an Arduino (Uno, Mega, Nano), an ESP32 DevKit, or your own board's size and holes.
- **T-slot extrusion kit**: end cap, corner bracket, cable guide, panel clip and handle for 80/20
  1010, 1515 and 1530 and metric 2020, 3030 and 4040.
- **T-slot drilling and alignment jigs**: a jig that caps an extrusion's end and guides the drill at
  set distances from it, one that sits anywhere along it with a sight gap for your mark, and a flat
  L that holds a joint square; plain printed guide holes, or bored for steel drill bushings.
- **Jigs**: shelf-pin drilling jig, clamping square, centre finder, setup blocks.
- **Wheels and knobs**: a handwheel (rounded rim, spokes or a solid web; round, D, hex or square
  bore; with a hub and set screw, or flush with neither; a spinner post or a hole for a bolt-on
  handle). A wheel and tyre for radio-controlled cars in two prints: a rigid wheel with a drive-hex
  pocket (12, 7 or 17 mm) and a TPU tyre, slick, ribbed or blocked, that locks behind a lip at each
  edge. A replacement appliance knob for ovens, hobs, washers and dryers: D, double D, round or
  splined shaft, the flat set to where yours is with the pointer up, a split stem that springs on.
- **Your own knob markings**: type them with | between (OFF|LO|MED|HI) and they are spread round a
  ring on the skirt, or give each its own angle (OFF@0|BAKE@180); - is a line and . a dot. Engraved,
  or with the pointer as a second colour.
- **Cell pack holders**: end holders for packs of 18650, 21700 or other round cells standing on end,
  as series x parallel (1S3P, 3S4P, 13S5P), in a grid, a honeycomb, or a round bundle for a tube.
- **Shafts and bearings**: shaft collar (split with a pinch screw, or set screw), rigid shaft coupler
  for two sizes, pillow block for a ball bearing. Also a T-slot foot and soft vise jaws.
- **On any printed part**: a top edge chamfer, and a few words cut into the biggest flat on top
  (`top_chamfer`, `engrave_text`).
- **Vacuum adapters**: the hose adapter now starts from usual sizes (shop vac 1-1/4, 1-7/8 and
  2-1/2 in, 27/35/39 mm tool ports, 4 in dust collection) or your own diameters, each end going
  inside a hose or over a port, straight or as a 45 or 90 degree elbow, with the taper yours to set.
- **Cut a test piece**: on any box, hinged case, round box or part, "Cut a test piece" lets you
  drag a box round the part that has to fit, trim its height, and export just that as STL and STEP
  (`/api/cut`), cut from the real model.
- **A case for a set of things**: give the hinged case a list of sections (a space for a thing,
  a block of upright holes with a lying slot, a number of compartments) and it lays them out side
  by side, turns things to keep the case square, and sizes itself round them. A case can be handed
  on as a link (`#case=...`).
- **Gridfinity inside the plain box**: `grid_inside` puts a baseplate on the floor and gives the
  bins as extra parts. It keeps clear of a screwed lid's corner posts and the lid's lip, and takes
  the biggest grid and tallest bins that fit when you leave the units at 0.
- **Gridfinity inside the hinged case**: set the units each way and a Gridfinity baseplate becomes
  part of the tray's floor, with standard bins (1 x 1 or bigger, no stacking lip) sized to the
  case's height. The grid sets the inside length and width.
- **Fit test**: for parts that have to fit something (knobs, handwheel, collar, coupler, bearing
  block, RC wheel, gear, cell holder), tick "Fit test" to get just that feature at three fits in a
  ten minute print, marked with one, two or three notches.
- **RC wheel and tyre in one print**: "both, as one two-material print" gives the wheel and a tyre
  formed round it as two bodies in place, for a multi-material printer.
- **More parts**: strain relief cable clamp, French cleat, hose barb connector, timing belt clamp;
  a wire channel along the back of the battery compartment.
- **Drill sizes the way a shop says them**: the drilling jigs and the drill guide take 5, 13/64,
  1/4", 0.201 in or 1-1/2 (a fraction is inches). The T-slot jigs cut their drill size into the top
  face, show a steel bushing in the picture when you give its outside diameter (it is not in the
  files), and can have the corners you hold rounded.
- **Bottom edge chamfer on any part**: a 45 degree chamfer on the edge that sits on the bed, against
  elephant's foot (`bottom_chamfer`, 0.4 is usual). The page remembers the last one you set.
- **Funnels and hose adapters**: a funnel to a neck size; an adapter between two hose or port sizes.
- **Panels for trainers**: a labelled test-point or jack plate, a panel bezel, a terminal cover.
- **Pocket tray for the hinged case**: one lift-out tray with a pocket for each thing
  ("round 12:6, rect 40x25:2, slot 80x12"), laid out in rows.
- **Tray shaped to an outline**: the outline DXF as a pocket in a tray, to hold a tool or a part.
- **Battery compartments** (Parts tab): AAA, AA, 18650, 21700 or 9V, one to eight side by side. Each
  cell lies in a trough between end walls with slots for flat contact plates. The cell length is
  settable, so a protected 18650 (68 to 70 mm) fits as well as a bare one (65 mm). Fix it by
  external screw ears (front and back, both ends, or any one side), countersunk holes inside
  under the cells, or nothing.
- **Labels, tags and name plates** (Parts tab): lines of text, raised, engraved, or flush in a second
  colour (the text comes as its own body, in place), with a border, an icon, and screw holes,
  cable-tie slots, a key-ring hole, magnets in the back or a stake. Set a size and the text is
  sized to fill it. Forty-eight Google fonts to pick from, or any other Google font by name (fetched
  from Google Fonts the first time and kept); your own logo from an SVG or DXF instead of an icon.
- **Lift-out bins for the hinged case**: a grid of cells inside the tray, bigger bins by cells
  ("2x1:2, 2x2:1"), the rest filled with one-cell bins, one to three layers, with a scoop front and
  a label tab if wanted. They show in the tray and come out in the downloads and the print folder.
- **Print folder**: one zip per design with the plate as 3MF (every part turned to print), each part
  as STL and STEP, an assembly STEP, pictures of the 3D view, and a README with sizes, settings,
  time and filament. For a Bambu bed it also carries `slice_with_bambu_studio.py`, which slices the
  plate with the Bambu Studio on your computer (it writes complete presets from the app's own
  profiles first, as its command line needs) and opens the plate in the app if that fails.
- **Hinged case with snap latches** (Other shapes tab): a parts-organiser style case. A tray with a
  lip, a lid that snaps onto ball-and-socket hinges and opens right over, and separate latch tabs
  that pivot on the lid and click onto the tray on sprung arms. Dividers in the tray with matching
  ribs under the lid. Hinges and latches are counted from the length, or set by hand.
- **Gridfinity feet**: a Quick box can stand on Gridfinity feet (with magnet or screw holes) so it
  drops into a Gridfinity baseplate; one button grows its footprint to fill whole grid units.
- **Magnets**: round pockets for disc magnets in the floor, lid or a wall, open to the outside or the
  inside, or sealed in with the print-pause height given; thin panels get a boss behind the pocket.
  A friction, snap or hinged lid can be held shut by magnet pairs in the corner posts and the lid.
- **Look**: icons beside panel holes (USB, power, antenna, fan, DC, fuse, LAN, I/O), engraved or
  raised; with two colours on, labels and icons are their own bodies in the 3MF for the AMS. Window
  panels can print as their own part in clear filament.
- **Living hinge lid**: the box prints in one piece, the lid standing on the back wall.
- **Handheld**: a lanyard loop, a belt clip and a handle (the last two their own parts).
- **Grounding**: an M3 insert boss for a ground lug, and shielding notes for copper tape.
- **Fans**: the fan's airflow counts in the temperature estimate, and the report checks for vents
  across from it.
- **IP rating guide**: the best IP code the openings and seal allow, and what holds it back.
- **Cost comparison**: printed vs sheet metal vs laser-cut at 1, 10 and 50, with your own rates.
- **Front panel artwork** (1:1 SVG per face), **a DigiKey CSV** of the parts to buy, and **the board
  outline and holes copied for KiCad** (paste into the PCB editor).
- **Print times per printer**: the Bambu Lab H3C and X1 slice with the speeds from Bambu Studio's own
  profiles; others use PrusaSlicer's defaults.
- **Parts in the team library** next to boxes, and **parts to Onshape** (imported as a Part Studio).

## A box you bought

`enclosure stock` puts cutouts in an off-the-shelf box and prints drilling templates for it.
Download the maker's STEP for your box (Hammond has one on each 1590 die-cast product page),
stand it with its opening up, and give it cutouts in the same syntax as `enclosure box`:

```
enclosure stock 1590B.step --cutout front:pg9@0,12 --cutout lid:pushbutton-22@0,0 -o drill
```

You get `base.step` and `lid.step` with the holes cut, in the maker's own position, each face's
holes as a 1:1 DXF (for a laser, router or CAM) and as G-code (drilled up to 6.5 mm, bigger holes
milled in a helix, rectangles as an inside contour; the feeds and speeds are placeholders for a 1/8"
end mill in aluminium: set yours and dry-run it), and `drill_templates.pdf`: one page per face as seen from outside, at 1:1 on Letter paper, with each
hole drawn, a centre-punch cross, and its position from the face's bottom-left corner. Print it
at 100% ("Actual size"), check the 50 mm bar with a ruler, tape it on and drill. A file holding
both the box and the lid is split by shape (the taller solid is the box); a separate lid goes
in with `--lid`. A die-cast wall has draft, so the outline on the page is the face's widest
extent: measure from the bottom edge and the centre line.

![A drilling template page](docs/drill_template.png)

## In a browser

`enclosure web` serves everything as a page, live at https://enclosure-jdxs.onrender.com:

- **Quick box**: every option as a form field (holes picked from the presets or your own size,
  vents, text, standoffs as a rectangle or your own positions), a live 3D preview, and a choice of
  STEP, Onshape feature or both to download.
- **Fit a board**: read your quick box, an uploaded enclosure STEP or the sample; download the
  KiCad board to design in; then upload KiCad's STEP export (plus the .kicad_pcb and parts.json
  if you have them) to check the fit, with each problem's fix, the KiCad move, and a 3D view.
- **Bought box**: holes in a maker's STEP and the drilling templates.

"Describe it in words" and "Start from a finished board" on the Quick box tab start a design;
"Download drawings" and "Exploded assembly + parts list" make the drawings; the Bought box tab can
add a drawing for the machinist. "Start from a finished board" designs the box around an uploaded board STEP and
fills in the form. A fit check with the `.kicad_pcb` uploaded hands back a fixed copy. "Copy share
link" puts every setting in the link, "Open box.json" loads a saved design, "Save version" keeps
numbered versions in that browser to open, download or delete, and the page remembers your last box. Set `ENCLOSURE_PASSWORD` on the server to make the page ask for a
password (any user name).

```
pip install -e ".[web]"
enclosure web            # then open http://localhost:8000
```

![The web page](docs/web_page.png)

It runs anywhere Docker does (`docker build -t enclosure .`), including a host such as Render;
a box takes a second or two to build.

### Flush hinged boxes (ammo-box style)

"Hinged box, flush" (`enclosure/flushbox.py`) makes a base and a lid whose hinge and latch sit inside
the box's own outline, and removable bins to drop in.

- **Hinge**: along the back, lid knuckles interleave with pillars on the base (one set of three pillars
  and two knuckles per 76 mm of width). Each knuckle has a ball both sides; each pillar face it meets has
  a socket at the hinge axis (which lies at the seam) and a 0.25 mm groove below it. The lid goes on by
  sliding its knuckles up the grooves from under the base until the balls click in. Pillars and knuckles
  are rounded about the axis, so the lid opens past 170 degrees without touching the base.
- **Latch**: the hinged case's latch tab (pivot balls, sprung arms with catch balls, finger lip), flush
  in a pocket across the seam: it pivots in sockets in the lid's pocket walls and its catches click into
  sockets in the base's, set 0.45 mm low so it pulls the lid down. Each socket is cut only into its own
  side wall. The base's half of the pocket runs on below the tab and ends round, for a fingertip.
- **Seam**: a bead on the base's rim into a groove in the lid's.
- **Sizes**: single 76 x 165, double 152 x 165, mini 76 x 94 mm outside, base heights 26, 36, 46 or
  56 mm to the seam (tiers 1 to 4) and a 14 mm lid: the outside and the inside (70 x 141 mm a module)
  of a popular modular ammo box, so bins made for either fit the other. Ammo-can sizes, hinge and latch
  on the short ends as on the real cans: a half .30 cal can (3.25 x 10.25 in, 3.625 in to the seam, the
  lid on top of that), a .30 cal (M19A1) size 98 x 276 x 178 mm and a .50 cal (M2A1) size 152 x 299 x
  181 mm closed; all fit a 330 x 320 mm bed. Or any inside size.
- **Handle mounts** (optional), with nothing added to the length: a long M4, M5 or M6 bolt across each
  end, its head and nut sunk in hex pockets in the side faces, well below the latch's finger recess. At the
  back it runs through a full-height post in each corner of the strip the hinge pillars stand in, and
  through the pillars, under the hinge; at the front, through the thick front wall, with a slot each side
  (open to the front and the bottom) matching the space beside the pillars at the back, so one handle fits
  either end: its lugs go in those spaces on the bolt. The lid goes on first (held open flat behind the box,
  it clears the corner posts as it slides up), then the bolts; the back bolt comes out before the lid does.
- **Bins**: an ammo tray made the way the original's are, and used the same way up: a 3 mm plate on top,
  flush with the rim, with a chamfered hole for each round; a 0.6 mm ring hanging below each hole that
  narrows 0.75 mm over its last 5 mm; a low web frame under the plate; and four corner legs it stands on
  (end and side walls full height at the corners, sloping up to the plate), with a groove round their feet
  that snaps over the bump inside the original boxes. A round goes in nose first and rests on its ring's
  narrow end (on the bullet for a pistol round, the shoulder for a bottlenecked one) or, if its rim is at
  the top (rimfire, revolver, shotshell), sits in its ring closed at the bottom into a cup. Rings are at
  least half the round long and long enough that its head stands about 10 mm above the plate, short of
  the floor; it warns when the heads would hit the lid. Square rows spread evenly (50 x 9mm in a single),
  staggered rows, or "most rounds": square and staggered grids both ways round and a hex grid set into a
  corner, each topped up by dropping more rings into the space left (a fine scan, corner first), keeping
  whichever holds most. 17 calibers or a round's size. It prints plate down. Or a compartment tray, or
  open bins in mixed sizes on a grid.
- **Middle support**: a tray wider than 100 mm (a double or wider) is held up down the middle so the
  plate can't flex and crack. Posts (4.4 mm, or 3.6 mm for small rounds) run plate to floor in the gaps
  between the rings, no more than about 36 mm apart, where they fit, which costs no rounds (110 x 9mm in
  square rows in a double). Where they don't (staggered and packed rows), a 2.4 mm wall with windows runs
  down the middle and the rings are laid out each side of it (120 x 9mm packed in a double). The layout
  keeps whichever holds more.
- **Layers**: up to six trays stacked in the same footprint (or as many as fit), all alike, so any tray
  goes on any layer: the full ones on top, the empties at the bottom, or a full one in place of an empty.
  Between each tray and the next is a spacer frame, a 2.4 mm wall round the edge of the plate below (clear
  of its rounds' heads), just taller than the heads; the tray above stands on it, so the weight goes down
  the corners and no height is lost (each layer takes a round's length plus about 1.5 mm), and nothing
  sticks up from the top tray, whose plate is flush with the rim. The box takes the first tier deep enough,
  or goes taller than tier 4 on the same footprint; a custom box says how deep it has to be. Compartment
  trays and open bins stack too, sharing the depth. A fixed ledge at each level can't work with trays that
  are all the same (a stop that catches one at the middle would catch the next on its way down), so instead:
- **Click stops**: a 0.5 mm bump in the box's end walls by each corner, 3 mm above each layer's feet,
  catches the groove round the tray's feet. A tray clicks past the stops above its layer and stays put at
  its own. The bottom stop is where the original box has its bump, so its trays click into ours.
- **Finger holes**: a 20 x 12 mm hole through the plate at each end of an ammo tray, with room under it
  to hook a finger under the end of the plate (the end walls are only plate deep there). On when trays
  are stacked, or always, or never; they take about three rings at each end.
- "Pick the box for me" finds the smallest standard box for a number of rounds in one layer, else in the
  fewest stacked layers, or sizes a custom one.
- Text on the lid, inlaid or engraved, as for the hinged case. Links (`#flush=`) open a design.
- The viewer can cut any model open ("Section", lengthwise or crosswise, either half, anywhere along it;
  the cut faces show solid in a darker shade) and lift stacked trays out above the box ("Spread trays").
- `GET /api/flushbox`: sizes, tiers and calibers. `POST /api/flushbox/fit` {caliber, count}: the box.
  `POST /api/flushbox` {box: {...}, preview: true}: meshes and notes; without preview, a zip of STEP and
  STL for the base, the lid (top down), the latch, each bin, the lid's letters and a two-part 3MF.

### Christmas ornaments

The Ornament tab designs an ornament to print in as many colours as the printer holds
(`enclosure/ornament.py`, `enclosure/ornament3d.py`). Flat shapes: a ball, star, tree, bell,
heart, stocking, circle, a generated snowflake, a gingerbread person, a gift, a Santa hat, a light
bulb, a snow globe, a candy cane, a mitten, a snowman and a gnome. They take a name or a year in
any of the stencil fonts (per-line sizes, line up, spacing), raised or cut through (with bridges),
decorations, sprinkles, a raised rim, a dark sticker outline and a hanging tab or hole. There's
also a round **3D ball** with fins.

- **Parts and colours.** Every part has its own colour: the body; *inlays* of another colour
  through the body's whole thickness (a ball's cap, a tree's trunk and the star on top, a bell's
  clapper, a stocking's cuff, heel and toe, a snowflake's centre and tips); and *raised* parts on
  top (each line of text, the rim, bands, an inner star or heart, baubles in three colours,
  garland, stripes, a dotted ring, and sprinkles of dots, stars or little snowflakes in three
  colours, scattered where nothing else is). Overlapping raised parts are settled by priority (text,
  then sprinkles, then decorations, then the rim), so no two colours claim the same spot. Parts of
  one colour merge into one body per filament, filament 1 being the body's colour. Palettes recolour
  everything at once; it warns when the colours outnumber "Your printer holds".
- **Shapes** are polygons in units about one across, scaled so the longer side is the size asked
  for, with their points rounded a little; each has a box its text is fitted into (a stocking's is
  the cuff, a Santa hat's the trim, a snow globe's the base, a gnome's the hat; a candy cane has
  none). Their decorations are part of the shape's definition: a gingerbread person's hat, trim,
  pom-pom, eyes, cheeks, smile, icing squiggles and buttons; a gift's ribbon and bow; a bulb's screw
  cap and its lines; a snow globe's base, snowy ground, tree, star and name plate; a candy cane's
  stripes; a snowman's top hat, band, scarf, eyes and carrot nose; a gnome's hat, beard, nose,
  pom-pom and boots; a ball's zig-zag and rows of dots; a tree's icing stripes.
- **Sticker look**: "Outline round the edge" grows a dark border round the whole ornament (and its
  hole), full height; "Lines between the colours" draws thin raised lines where two colours meet in
  the body and round raised decorations.
- **Snowflakes** are drawn from a seed: six arms with mirrored side branches at 45 or 60 degrees, a
  tip, sometimes a ring, and a hexagonal centre plate for text. Styles: classic, lacy (open loops on
  the branch ends, hollow tips, a ring of loops round the middle) and petals (each arm a hollow
  petal round a spine). "New snowflake" picks a new seed.
- **3D ball** (`ornament3d.py`): a sphere with fins laid along curves on it and swept as thin strips
  (straight ribs, a twist, a lattice of crossing fins or S-shaped waves, over the whole ball or the
  top half), joined with manifold3d; a fluted cap, a loop, and a flat foot cut at 78% of the radius
  so it stands on the bed without supports. The cap is 40% of the radius wide so the top of the
  ball isn't too flat to print. The picture is a point-splat depth buffer. Weight assumes 2 walls
  and 10% infill (it matched PrusaSlicer's 64 g for an 80 mm ribbed ball).
- **Colours in the page**: choose how many colours to use (up to "My printer holds"), pick a palette
  (nine filaments each; it uses the first ones) and change any filament from common filament colours
  or any colour. Each part picks one of those filaments. The ornament takes filament 1; every other
  part's own colour goes to the closest free filament and, once they run out, shares the filament of
  the most alike colour. Each part in `parts` carries its `default` colour for this.
- **Text** uses the stencil's layout and fonts (each line drawn on its own too, for its colour),
  fitted into the shape's text box at "Text size" and moved up or down. It warns when text runs off
  the shape or into the rim, or comes out under 4 mm.
- **Out**: the live preview gets one STL per colour and a picture. Downloads are made when asked
  for: a 3MF holding one object with a part per filament (PrusaSlicer's layout: one mesh plus
  `Metadata/Slic3r_PE_model.config` with each part's triangles, name and filament number), a ZIP of
  one STL per filament with a README, and one joined STL. With one colour below and one on top it
  also gives the layer to change filament at on a one-colour printer.
- `GET /api/ornament`: shapes and defaults. `POST /api/ornament` (multipart `opts` JSON with
  `colors` {part: "#rrggbb"}, `decos` {key: true/false}, `sprinkles`, `slots`, ...; optional
  `font_file`): `bodies` [{filament, color, parts, stl}], `parts`, `decos`, `preview`, `size_mm`,
  `grams`, `filaments`, `letter_mm`, `swap_mm`, `swap_layer`, `warnings`.
  `POST /api/ornament/file` (the same plus `format`: 3mf, zip or stl): the file.

### Embroidery hoops

The Hoop tab makes flat discs for embroidery hoops (`enclosure/hoop.py`). Sizes are the hoop's
nominal size, the one printed on it (3 to 14 in., or any size in mm), which is about the inside of
the inner ring.

- **Tracing template**: a disc the hoop's size with the design on it. Lay it under the fabric on a
  light box or a window and trace. The lines are their own colour through the whole thickness, so
  the disc is flat both sides (two filaments), or raised one layer for a one-colour printer. The
  design is words in any of the stencil fonts, or a picture.
- **A drawing with the circle in it**: draw the hoop's circle and the design together, photograph or
  scan it, and upload it. The circle is found and scaled to the hoop's size, so everything inside
  comes out where it was drawn. With several circles on one page, "Which circle" picks one (1 is the
  biggest). A picture without a circle is fitted inside the ring instead.
- **Plain disc**: just the disc.
- **Backing disc**: smaller across than the hoop (3 mm by default) so it sits inside the inner ring;
  trace it onto felt or card for the back of a finished hoop.
- **Fabric cutting guide**: bigger than the hoop by an allowance each side (25 mm by default), with a
  line where the hoop sits, for cutting fabric with enough to gather or glue round the back.

Thickness is in layers (3 by default: one layer tears coming off the bed). "How many" lays copies
out on the bed. Downloads: a 3MF with each copy as one object and a part per colour (filaments 1 and
2), a ZIP of one STL per colour, or one joined STL. Lines under 0.42 mm are flagged; "Widen lines"
fattens a fine pen drawing.

### Stencils

The Stencil tab turns text, a picture or a document into a flat plate with the shapes cut through
it (`enclosure/stencil.py`).

- **Fonts.** 76 fonts in six kinds (stencil, sans, serif, display, script and handwriting, mono),
  picked from a grid that previews your own text in each, with search. 73 come from Google Fonts
  (SIL Open Font License, Apache 2.0 or the Ubuntu Font Licence) and sit in `enclosure/fonts/` with
  their licenses in `enclosure/fonts/licenses/` and a manifest, `fonts.json`;
  `python tools/fetch_fonts.py` downloads the list again from one pinned commit of google/fonts.
  The other three are matplotlib's bold DejaVu sans, serif and mono. Variable fonts are set to a
  bold weight (thin strokes make poor stencils). Stencil fonts have their gaps built in; every other
  font gets bridges. **Your own font**: upload a TTF, OTF, WOFF or WOFF2 (WOFF is unpacked with
  fontTools). It's kept in that browser (IndexedDB) and sent with each request; the server keeps
  nothing. Characters the font doesn't have are listed in a warning.
- **Sources.** Typed text, pictures (PNG, JPG, WEBP, GIF,
  BMP, TIFF; transparency counts as white), a PDF page (rendered with pdfium), or the text of a
  Word .docx, .txt or a PDF's text layer, which fills the text box.
- **How.** The source is cropped to what's there, scaled to fit the width (and height limit),
  smoothed and thresholded on a grid of 0.06 to 0.125 mm pixels. Dark becomes the holes (or light,
  with Invert); the automatic threshold is Otsu's, taking the middle when a picture is pure black
  and white. Specks are dropped and cuts can be thickened. A border with rounded corners goes round
  it, with an optional hanging hole in a tab at the top.
- **Layout.** Every line has its own size (20 to 400 %), alignment and font, and can be moved.
  The whole text has an alignment (left, centred, right, or "same width", which sizes each line
  to the widest), line spacing and letter spacing. `stencil.layout()` places the lines in units
  where a 100 % line is 100 tall: baseline to baseline is (previous line's descent, 0.2 of its size,
  plus this line's ascent, 0.8 of its size) times the line spacing, then each line is aligned in the
  widest and moved by its `dx`, `dy`. The page runs the same steps on a canvas with the same fonts,
  so the live preview shows instantly where everything goes; lines are dragged there (snapping to
  the centre and back to their row) or nudged with the arrow keys. Sent as `lines`
  (`[{size, align, font, dx, dy}]`), `line_spacing` and `letter_spacing`.
- **Plate shape.** A rectangle (with rounded corners), a rounded outline (the convex hull of the
  cuts plus the border) or one that follows the cuts: the cuts grown by the border, closed so small
  gaps between letters fill in, and smoothed so the edge doesn't ripple round every letter (it never
  comes nearer a cut than 75 % of the border). Parts that end up separate (lines far apart) are
  joined to the biggest by straight bars ("Joining bars", 8 mm). "Use the least plastic" picks the
  outline with a 4 mm border; the result says how many grams that saves against a rectangle, or
  against the stencil you uploaded. A hanging hole on an outline gets its own round tab.
- **Existing stencils.** Upload a flat stencil model (STL, 3MF or OBJ): it's laid flat, sliced at
  half its thickness, and its holes become the picture at their real size and thickness, ready for
  a new plate shape.
- **Bridges.** Every piece of plate the cuts separate from the border (the middle of an O, A, 4 or
  8) gets bridges across the cut to the nearest plate: a pair on opposite sides or one, up and down,
  side to side or whichever is shortest, near the middle of the piece. Pieces under a set area are
  cut away instead. It repeats until everything hangs on to the border, and reports any piece it
  couldn't tie in. The flat preview shows bridges in red.
- **Out.** The plate is traced (contourpy), simplified and extruded (manifold3d): STL, and an SVG
  (even-odd path in millimetres) for laser and vinyl cutters. Warnings cover cuts narrower than
  0.8 mm, fragile strips of plate, capital letters under 8 mm and a plate bigger than the printer.
  "Price it in Print quote" and "Send it on" work as for boxes and parts.
- `GET /api/stencil`: fonts (key, label, category, license), kinds and defaults.
  `GET /api/stencil/font/{key}`: a bundled font file, for previews. `POST /api/stencil/font`
  (multipart `file`): an uploaded font's name, style and character count, or why it can't be read.
  `POST /api/stencil` takes an uploaded font as `font_file` with `"font": "upload"`. `POST /api/stencil/read` (multipart `file`): its text,
  whether it works as a picture, its pages. `POST /api/stencil` (multipart `opts` as JSON, optional
  `file`): `stl`, `svg`, `preview` (PNG), `size_mm`, `grams`, `islands`, `bridges`,
  `dropped_islands`, `dropped_specks`, `letter_mm`, `threshold`, `warnings`.

### Optimize a part for printing

The Optimize tab takes an STL, OBJ, 3MF or STEP file and reviews it for FDM printing. An AI model
(the same `ANTHROPIC_API_KEY` connection as "Describe a custom part") recommends changes, each with
the reason, the tradeoff and how much it matters. Accept, decline or change each one, add changes of
your own, then apply them and get the new part back with its numbers before and after.

1. **Measure** (`optimize.analyze`). The part is measured as a slicer sees it: size, the overhang
   area past 45° that needs support (and a rough support volume), the area touching the bed, the
   height for its footprint, whether it fits the printer, and walls thinner than two 0.4 mm lines
   (from points scattered over the surface, each matched with the nearest face looking the other
   way). Up to six ways to lay it on the bed are scored for the goal (as uploaded, each side down,
   and its biggest flat faces down). For a STEP file it also finds the round holes (grouped across
   split faces) and whether each one stands upright or lies sideways in each pose.
2. **Recommend** (`optimize.recommend`). The numbers, the poses and two pictures (drawn with a small
   depth-buffered renderer: overhangs red, bed contact dark, the bed as a 10 mm grid) go to the model
   with the list of operations this file can use. Its answer is checked like a person's input:
   unknown operations are dropped, each is used once, and every value is clamped to its range.
   Without a key, or if the model fails, built-in rules make the same kind of list, and the page
   says so. The AI shares the 60-an-hour cap with "Describe a custom part".
3. **Apply** (`optimize.apply`), in a fixed order: turn it to the chosen pose, then the edits, then
   flatten and split.

| Operation | Files | What it does |
|---|---|---|
| Turn it on the bed | all | One of the scored poses. |
| Repair the mesh | mesh | Merges duplicates, fixes winding and normals, fills small holes. |
| Teardrop the sideways holes | STEP | A 45° point on top of each sideways round hole up to a size. |
| Open up the upright holes | STEP | Adds to the diameter of upright holes up to a size (printed holes come out small). |
| Round the upright corners | STEP | Fillets vertical edges (edges too short for the radius are skipped and listed). |
| Chamfer the bottom edges | STEP | Hides elephant's foot. |
| Flatten the base | all | Cuts a slice off the bottom for a flat patch to stand on. |
| Split into two pieces | all | Cuts across X, Y or Z and lays the pieces side by side. |
| Layer height, walls, infill (and pattern), top and bottom layers, supports, brim | settings | Print settings: used for the "after" slice and listed in the write-up. |
| Change in your CAD | advice | Something this tool can't do (thicken a wall, add a rib). |

When PrusaSlicer is installed, the part is sliced before (as uploaded, the way you printed it,
supports where needed) and after (the result with the accepted settings) for real print times and
grams, with the grams split by feature: walls, infill, top and bottom skins, supports and brim
(`plate.feature_filament` reads PrusaSlicer's `;TYPE:` marks in the G-code). Flat ceilings up to
10 mm wide count as bridges, not as overhang needing support.

**Least plastic.** The goal "Least plastic, still strong enough" also slices the part four ways
before the review: the way you printed it (walls, infill and pattern from the form), the same walls
with 40 % less gyroid infill, walls carrying it with 5 % gyroid, and 2 walls with lightning infill.
The table shows the grams, time and where the filament goes for each, and the recommendations
(infill, walls, top and bottom layers, plus CAD notes such as thinning a chunky block) cite those
grams. The mean thickness (twice the volume over the surface) flags shapes that are mostly solid
inside, where settings alone can't remove much.

**Tour.** "Take the tour with a sample part" walks through the tab with a generic cordless tool
battery adapter drawn as a chunky solid block (`optimize.sample_adapter`, also at
`GET /api/optimize/sample`): least-plastic review, a tweak, apply, and the before and after.

**Sending parts on.** Under the 3D view of a box, case, round box, part or described part, "Send it
on" opens it in the Optimize tab (as STEP, or STL for a described part) or prices it in Print quote
(base and lid as STL). `POST /api/body` `{api, request, target: base | lid, format: step | stl}`
returns one whole body set down the way it prints. Files reach Print quote through this browser's
IndexedDB and `quote/#handoff=<id>` (see PrintQuote's `src/lib/handoff.ts`); the Optimize result
has "Price it in Print quote" too. The
result downloads as STL, as STEP for a STEP file, and as a Markdown write-up of every recommendation,
your decision, the settings and the numbers. Nothing is kept on the server: the page sends the file
again when it applies the changes.

- `GET /api/optimize`: `{"ai", "goals", "slicer"}`.
- `POST /api/optimize/analyze`, multipart: `file`, `printer`, `goal` (balanced, strength, speed,
  looks, support, material), `material`, `purpose`, and how it was printed: `used_walls`,
  `used_infill`, `used_pattern` (`study=1` or `0` forces the four-way slicing on or off). Returns the measurements (`info`), the operations
  (`ops`), `recommendations`, `summary`, `source` (ai or rules) and a `preview` STL.
- `POST /api/optimize/apply`, multipart: `file`, `ops` (JSON list of `{"op", "params"}`; `orient`
  also carries the pose's `rot`), `printer`, `material`, `slice` (1 or 0), `used_walls`,
  `used_infill`, `used_pattern`. Returns `stl`, `step`,
  `before`, `after`, `done`, `skipped`, `settings` and `slice`.

STEP files are limited to 30 MB and mesh files to 60 MB. Sizes are millimetres; a part under
0.5 mm or over 3 m across is refused as probably saved in the wrong units.

### Printing from the page (the Printer tab)

Slice with the Bambu Studio on the computer the site runs on and send the job to your printer, from any
browser: a work PC with nothing installed is enough. Pick the model (an STL, 3MF, OBJ or STEP upload, a link
to an Onshape Part Studio, or the Print tab's plate, where "Send to my printer" brings it over), pick the
printer, process and filament presets (Bambu's, plus your own from that Bambu Studio, marked "yours"), and
press Slice it. You get the time, grams and the plate picture, and a .gcode.3mf to download. A STEP or an
Onshape Part Studio goes on the plate with each body its own object, standing the way it is modelled
(Onshape's Z is up), unless you tick "Let Bambu Studio turn it to the best side down".

With the printer set up, there are two ways to get the sliced job onto it:

- **Keeping Bambu's cloud (the default).** "Copy to printer" puts the .gcode.3mf on the printer's storage
  over FTPS. Start it from Bambu Handy: open the printer, go to its files, pick the job, set the docks
  and print. Handy, cloud printing and the camera keep working as before. Bambu's newer firmware limits
  what outside programs may do with a printer on the cloud; if it refuses the copy, the page says so,
  and Developer Mode is the way left.
- **Developer Mode.** With the printer in LAN Only mode with Developer Mode on (printer screen: Settings,
  then LAN Only, then Developer Mode) and `BAMBU_DEVELOPER_MODE=1`, the page also shows the printer's
  state, takes a camera picture, pauses, resumes and stops, and starts the job itself: say which dock
  (H3C) or AMS slot each filament comes from, confirm the plate is clear, and press Print it. It refuses
  to start unless the printer reports idle or finished. This turns off Bambu Handy and cloud printing
  for the printer.

Set it up once on the Mac:

    bash ~/EncloSURE/macmini/printer-setup.sh

It asks for the printer's IP address, LAN access code, model, whether it's in Developer Mode (and then
its serial number) and a PIN, keeps them in `~/EncloSURE/.env` (readable only by you, never in git),
installs ffmpeg for the camera picture, and restarts the site. The page asks for the PIN before it sends
anything to the printer; without a PIN set it only slices. Since the Funnel address is public, the script
also asks for a site password (`ENCLOSURE_PASSWORD`) if there isn't one.

| Setting | What |
|---|---|
| `BAMBU_HOST`, `BAMBU_ACCESS_CODE` | the printer on your network |
| `BAMBU_DEVELOPER_MODE`, `BAMBU_SERIAL` | `1` and the serial number only with Developer Mode on: the page then starts, pauses and stops prints |
| `BAMBU_MODEL` | `h3c` (default), `h2` (H2D, H2S, H2C), `x1` (X1, P1), `a1`, `p2s`: where it takes files and how it names filament slots |
| `BAMBU_PRINT_PIN` | the PIN for copying, printing, status, camera and stop |
| `BAMBU_MACHINE` | the machine preset to start with (default: the model's 0.4 nozzle) |
| `BAMBU_STUDIO` | Bambu Studio's program, if it isn't in /Applications |
| `ENCLOSURE_PRINT_DIR` | where slice jobs are kept (a week, 30 at most) |

Slicing runs one job at a time, and each slice uses the one filament you pick. For a multi-colour print,
slice it in Bambu Studio and upload the .gcode.3mf: it skips slicing, and the page asks for a dock per
colour. The print command follows
what Bambu Studio sends for each model, but the H3C route has only been checked against the protocol, not
a real H3C yet: watch the first print start on the camera.

Endpoints: `GET /api/printer/info`, `POST /api/printer/slice` (form: `file` or `onshape_url` or `plate`,
with `machine`, `process`, `filament`, `orient`, `name`), `GET /api/printer/jobs[/{id}[/thumb|/file|/log]]`,
and with the `X-Printer-Pin` header `POST /api/printer/jobs/{id}/copy` and, in Developer Mode, `GET /api/printer/status`, `GET /api/printer/camera`,
`POST /api/printer/control` (`{"action": "pause" | "resume" | "stop"}`) and
`POST /api/printer/jobs/{id}/print` (`{"slots": {"1": 3}, "plate_clear": true, "bed_leveling": true, "timelapse": false}`).

### Print quotes (PrintQuote at /quote/)

The "Print quote" link opens [PrintQuote](https://github.com/ethanmarshall/printquote), a 3D print
pricing and quoting app, at `/quote/` (live at https://enclosure-jdxs.onrender.com/quote/). Drop in
STL, 3MF, OBJ or STEP files and it prices them: material, machine time, electricity, labor,
markup, quantity breaks, and a branded PDF quote. The Bambu Lab H3C is its default printer. It runs
in the browser and keeps quotes in that browser; the server only slices.

Every FDM part is sliced here with PrusaSlicer for real print time and filament: PrintQuote shows
its own estimate at once and swaps in the slicer's numbers when they come back. The endpoints:

- `GET /api/slice/info`: whether PrusaSlicer is installed, the printer profiles (the same beds and
  speeds as the print plate, `plate.BEDS` and `plate.SPEEDS`) and the materials.
- `POST /api/slice?printer=bambu-h3c&material=PLA&layer=0.2&infill=15&supports=0&perimeters=3&height=325`
  with a binary STL as the body (or `bed=330x320` instead of `printer`): the part is centred on the
  bed, sliced in a temporary folder that is then deleted, and the answer is
  `{"hours", "time", "grams", "filament_m", "settings"}`. One slice runs at a time; parts are
  limited to 80 MB.

Google Drive import and "Save to Drive" turn on when the Render service has
`VITE_GOOGLE_CLIENT_ID`, `VITE_GOOGLE_API_KEY` and `VITE_GOOGLE_APP_ID` set (Render passes them to
the Docker build). Make them once in Google Cloud for the site's address, following PrintQuote's
README ("Google Drive setup", using the `gis` sign-in mode and `https://enclosure-jdxs.onrender.com`
as the JavaScript origin), and publish the OAuth app so any Google account can connect. After that,
each person signs in with their own Google account and only sees their own files.

The Docker image builds PrintQuote from its repository at a fixed commit (`PRINTQUOTE_REF` in the
Dockerfile; bump it to take a newer PrintQuote) and sets `PRINTQUOTE_DIST`. Running `enclosure web`
without it, `/quote/` explains how to add it: build PrintQuote with
`VITE_SLICE_API=/api/slice npm run build` and point `PRINTQUOTE_DIST` at its `dist` folder.

More on the page:

- **mm or inches**: every length field, and the report's notes, in either.
- **Onshape**: "Send to Onshape" makes a document with the box built in it; "Update in Onshape"
  changes that same document when you change the box (your own features after it stay). The Fit tab
  can read an enclosure straight from a Part Studio link. Two ways to set it up:
  - **Each visitor's own account** (for a shared site): register an OAuth application in Onshape
    (My account > Developer > OAuth applications, or https://dev-portal.onshape.com), with the
    redirect URL `https://<your site>/api/onshape/callback` (here
    `https://enclosure-jdxs.onrender.com/api/onshape/callback`) and read and write permissions
    (OAuth2Read, OAuth2Write; add OAuth2ReadPII to show each person's name). Put its id and secret
    in `ONSHAPE_CLIENT_ID` and `ONSHAPE_CLIENT_SECRET` on the server. Each visitor then clicks
    "Connect your Onshape account" once, and what they send goes to their own documents. The
    server keeps no accounts: each person's tokens are encrypted (with `ENCLOSURE_SECRET` if set,
    else derived from the client secret) into a cookie in their own browser, and "disconnect"
    forgets them. With this set up, the server's API keys are never used by the page, so nothing a
    visitor sends lands in your account. Onshape counts API calls made through an app that is not
    in its App Store against the app owner's allowance; if someone else cannot authorize it, create
    a private store entry for the app in the Developer Portal and invite them.
  - **The server's account**: `ONSHAPE_ACCESS_KEY` and `ONSHAPE_SECRET_KEY` (Onshape API keys).
    Everything goes to that one account; fine for a private server, and what the command line uses.
- **Cost and summary**: the parts list with DigiKey parts and prices (with `DIGIKEY_CLIENT_ID` and
  `DIGIKEY_CLIENT_SECRET` on the server) plus the plastic at your price per kg, and a one-page PDF
  of the box.
- **Compare**: each saved version can be compared with the box on the page, setting by setting.
- **Install as an app**: in Edge or Chrome, the install icon in the address bar (or Settings >
  Apps > Install this site as an app) gives EncloSURE its own window and icon.

## Install

Python 3.10 or later. EncloSURE writes and reads KiCad boards itself (KiCad 7 format, which
KiCad 7 through 10 and Backplane's KiCad open), so KiCad is only needed to design the board and
export it to STEP.

```
pip install -e .            # installs build123d (OpenCascade) and the `enclosure` command
pip install -e ".[web]"     # adds the web page
```

## Use

```
enclosure sample -o sample                         # a sample enclosure, lid and board
enclosure read   sample/sample_base.step --lid sample/sample_lid.step
enclosure limits sample/sample_base.step --lid sample/sample_lid.step -o board/board.kicad_pcb
kicad-cli pcb export step -o board.step board/board.kicad_pcb     # once you have designed it
enclosure fit    sample/sample_base.step board.step --lid sample/sample_lid.step -o fit
```

`fit` writes `fit/report.json`, `fit/punch_list.md` and `fit/view.html` (open it in any browser;
it loads three.js from a CDN). It exits 0 when the board fits and 1 when it does not.

The sample board has four planted problems, and `fit` finds them all:

| Problem | What EncloSURE says |
|---|---|
| A mounting hole 0.8 mm off its standoff | move it X -0.80 mm |
| The USB-C receptacle 1.5 mm off its opening | move J1 Y +1.50 mm in KiCad |
| A capacitor 2.6 mm too tall for the lid | a part at most 21.40 mm tall |
| A connector pushed into the +Y wall | collision, and no opening in front of it |

### Conventions

- Z is up: the direction the lid comes off. Millimetres. The base and lid are in one frame.
- The base is an open-topped shell; standoffs are round, rising from the floor.
- The board STEP is KiCad's export: KiCad names each part's instance by its reference (J1), which
  EncloSURE reads. A part without a 3D model is not in the export, so it cannot be checked.
- KiCad's Y axis points down the page, so KiCad moves have Y flipped from the enclosure's.

### Settings

`fit --clearance 0.5` (part and board edge to the enclosure), `--opening-margin 0.25` (an
opening clear of a connector's face on each side), `--max-setback 2.0` (a connector's face back
from the outside of the wall before the plug may not reach; check your plug's datasheet),
`--place x,y,z,rotation` (put the board somewhere other than on its standoffs).

## Real parts: datasheets, DigiKey and Mouser

A project's `parts.json` holds what the fit check should know about each part, by reference:

```json
{"parts": {
  "J1": {"mpn": "USB4105-GF-A", "manufacturer": "GCT", "datasheet": "https://...",
         "body": [8.94, 7.35, 3.31], "height": 3.31,
         "cutout": {"width": 9.8, "height": 4.0, "max_setback": 1.0},
         "source": {"height": "DigiKey: Height - Seated (Max)", "cutout": "datasheet p.2"}}}}
```

- `body` (length × width × height above the board, mm) lets `fit` check a part **with no 3D model**:
  it stands in a block of that size where the footprint sits on the board (`fit --pcb`).
  Without it, such a part is reported as not checked.
- `height` is checked against the part's 3D model, which is sometimes the wrong variant.
- `cutout` is the connector datasheet's recommended panel opening and how far back the
  receptacle may sit: `fit` holds the enclosure's opening to it instead of a generic margin.

`enclosure parts` builds the file and fills it from the distributors:

```
export DIGIKEY_CLIENT_ID=... DIGIKEY_CLIENT_SECRET=...   # developer.digikey.com, Product Information v4
export MOUSER_API_KEY=...                                # mouser.com Search API
enclosure parts --pcb board.kicad_pcb                    # MPNs from each footprint's MPN field
enclosure parts --set J1=USB4105-GF-A --set SW1=B3U-1000P
enclosure fit base.step board.step --lid lid.step --pcb board.kicad_pcb --parts parts.json
```

It asks DigiKey first, then Mouser, for each MPN: manufacturer, description, datasheet link (the
PDF is saved in `datasheets/`), and the seated height and size where the distributor lists
them, each with the parameter it came from. Values already in the file are kept: a reading from
the datasheet beats a listing. What only the datasheet drawing gives (a connector's panel
cutout, a body the distributor does not list) is written in from the PDF with its page in
`source`; the command lists the parts still missing a body and the connectors missing a cutout.
Keys are read from the environment and never stored.

Symbols, footprints and 3D models still come from KiCad's libraries or a model site
(SnapMagic, Ultra Librarian, Mouser's ECAD downloads); check each against the datasheet.

## What is not done yet

- Describing a board in words and having EncloSURE propose the layout, and writing `fit`'s
  enclosure changes back to your own model (Onshape updates only documents EncloSURE made).
- D-sub cutouts: not added until sourced from a maker's drawing.
- Drilling templates bigger than a Letter page are one large page, not tiled.
- Keepouts from datasheets (an antenna's clear zone) are not used yet.
- Reading the datasheet PDF itself is left to you or an agent: distributor listings give heights
  and sizes, but cutouts live in drawings.
- Non-rectangular cavities: the board outline is the cavity's box at board height, so a rounded
  or drafted cavity is approximated by its box. Standoffs must be round.
- Checking the board goes in: tilting it past walls and clips during assembly.

## Tests

```
pip install -e .[test] && pytest -q
```


## Running it on a Mac at home

`macmini/install.sh` sets EncloSURE up on a Mac (Apple silicon or Intel) to run in the background, with no
Docker: Homebrew, uv and the PrusaSlicer app if missing, the code in `~/EncloSURE` with its own Python,
optionally PrintQuote and draftwright, and a launchd login item that serves it at http://localhost:8000
(and http://<this-mac>.local:8000 to other devices at home), restarting it if it stops. Logs go to
`~/Library/Logs/EncloSURE/server.log`.

    curl -fsSL https://raw.githubusercontent.com/ethanmarshall/encloSURE/main/macmini/install.sh | bash

A second login item runs `macmini/update.sh` every 10 minutes: if there's anything new on GitHub it pulls it
and restarts the site (log in `update.log`); run it by hand with `--force`. `macmini/uninstall.sh` stops both
(`--all` deletes it too).

To reach it from anywhere, `macmini/remote.sh` puts it on the internet at a fixed
https://enclosure.<tailnet>.ts.net address with Tailscale Funnel: free, no domain, nothing to install on the
computer or phone you open it from, and every build still runs on the Mac. It signs the Mac in to Tailscale and,
the first time, prints a link to approve Funnel.
It runs while you're logged in: for a Mac that sits headless, turn on automatic login, and in Energy settings
keep it from sleeping when the display is off.
