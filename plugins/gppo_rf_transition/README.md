# GPPO RF Transition Designer

The GPPO RF Transition Designer is an independent KiCad ActionPlugin for
librarians to author reusable transition geometry from approved connector
footprints. Version **0.8.8** is a testing build. Supported KiCad versions run
from **10.0.0 through 10.0.8**, with automated validation at both endpoints.

Install the built package for this plugin through PCM. For a manual installation,
use the contents of the built ZIP, which includes its private UI library. Restart PCB Editor and choose
**Tools → External Plugins → GPPO RF Transition Designer**. The Designer
saves transition files and reads source footprints. It needs no other
plugin.

## Author a transition

1. On **Transitions Library**, choose **New** and enter a name, or select a
   saved row and choose **Open**. Double-clicking a row also opens it. The
   bold row is the open file. The selection determines which saved file
   Open and Duplicate act on. Duplicate writes and opens a named copy.
2. The **Library folder** tab shows the save location. It starts in
   **RF Transitions** under Documents and remembers the folder you choose.
3. On **Connector**, choose an enabled global or project library in the first
   column, then find the footprint by name or signal pin type. The assigned connector appears in bold. **Pinout** defaults to signal pad 1 and
   ground pad 2. The checklist shows the mapping result after you choose a
   footprint. Click a failed mapping to open Pinout and choose the intended pad.
4. On **Layers**, choose the mount side, copper layer count and signal exit.
   The cross-section shows the path from the connector to the exit. L1 is
   always the top face. If a smaller count excludes the exit, choose a new one.
5. On **Transition**, enter the simulation dimensions on **Signal vias**, **Ground vias**,
   **Signal exit** and **Layers**. Both previews update as you edit. Select a
   layer to inspect its copper. Editing a diameter changes only that row.
   Choose **Use base** for the existing signal copper or **Use minimum** in an
   antipad’s unit menu to enter the current minimum clearance diameter. The blue box identifies settings to revisit.
   Annular-ring warnings allow saving. Blocking findings disable Save.
6. Use toolbar **Save** to write the transition into the library. A new
   transition appears in the list after its first successful save. Confirm
   before replacing different content. An unchanged file keeps its timestamp.

A transition file is named `<name>.gppo-rf.json`. Names start with an ASCII
letter or digit and may contain up to 128 ASCII letters, digits, periods,
underscores or hyphens. The Connector to Interposer Workflow places the
source footprint and the saved transition.

## Recipe settings

The toolbar selects the display unit. Files store distances in millimetres and angles in degrees. Local geometry uses
+X right, +Y up and counterclockwise positive angles. The signal starts at
the origin, with the exit along +X. The Designer writes a zero clock. Workflow rotates the transition during placement.

| Setting | What to enter |
|---|---|
| `copper_layer_count` | An integer from 3 through 30. Placement requires a matching KiCad board. KiCad 10 rejects odd-count boards on reload |
| `signal_layer` | The physical inner copper layer number for the exit trace, numbered from 1 at the top to N at the bottom for either mounting side |
| `signal_via` | `{diameter, drill}` for the adjacent-layer SMD microvia stack, or `null` for a through-hole pin |
| `ground_via` | `{via_type, diameter, drill, construction}`. Use `through` with `null` construction or `microvia` with `stacked` or `staggered` |
| `ground_ring` | `{radius, start_deg, end_deg, count}`. The radius also sets the exit trace length |
| `signal_pads` | Independent `mount` and `exit` diameters, optional uniform `inner` diameter for the other inner layers in the signal span and a list of `overrides` |
| `antipads` | Independent `mount` and `exit` diameters and a list of `overrides`. Every other required layer uses the exit diameter by default |
| `trace_width` | Exit trace width |
| `ground_pour_gap` | Required gap to the ground flood |
| `clock_deg` | Zero for an authored transition |

Each override is an object with a physical `layer` number and a `diameter`.
Use a `null` signal pad diameter to retain the source pad, via land or bare
barrel on that layer. The opposite outer PTH land accepts a physical-layer
override and starts with its source diameter. PTH antipads cover the whole
board. SMD antipads cover the mounting side through the exit layer.

For example, a ground arc from 310° to 50° with five vias uses 310°, 335°,
0°, 25° and 50°. Use a sweep of ±360° for a full ring.

The Designer validates launch geometry against the
[RF transition contract](../../docs/rf-transition-contract.md). Review native
copper connectivity, dielectric data, impedance, electromagnetic performance,
assembly tolerances and rendered or exported copper in the board project. See
[Design](DESIGN.md) for defaults and the artifact format.
