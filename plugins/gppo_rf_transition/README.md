# GPPO RF Transition Designer

The GPPO RF Transition Designer is an independent KiCad ActionPlugin for
librarians to author reusable transition geometry from approved connector
footprints. Version **0.7.0** is a testing build. Supported KiCad versions run
from **10.0.0 through 10.0.8**, with automated validation at both endpoints.

Install its independent PCM package or copy this directory into KiCad's
scripting `plugins` directory. Restart PCB Editor and choose
**Tools → External Plugins → GPPO RF Transition Designer**. The Designer
saves transition files and reads source footprints. It needs no other
plugin.

## Author a transition

1. Open **Transitions Library** to browse saved transitions. Filter by name,
   connector part ID, signal pin type, side, copper count or exit layer.
   Choose **New** to name a transition or select a saved row to open or
   duplicate it. Duplication writes the selected saved recipe under a new
   name. Names start with an ASCII letter or digit and can contain up to
   128 ASCII letters, digits, periods, underscores or hyphens.
2. On **Connector**, choose an approved footprint from a KiCad library or
   browse to a front-authored `.kicad_mod`. Select **Front** or **Back**.
   **Pinout** initially assigns pad 1 to signal and pad 2 to ground. Click a
   blocking pin finding to edit the corresponding pad identifier.
3. On **Layers**, enter the board's copper count and select the physical
   inner layer for the exit trace. Check their orientation in **Layer
   cross-section**. Recipes support 3 through 30 copper layers. Native board
   placement requires the saved count to match the board and remains subject
   to KiCad's even-layer stackup limit.
4. On **Transition**, edit the geometry JSON and inspect the layer-filtered
   plan preview. The preview updates as the recipe passes validation.
   Resolve blocking findings on their respective steps. Warnings permit saving.

**Save** in the window toolbar publishes the active transition as
`<name>.gppo-rf.json` in the folder shown on **Library folder**. The initial
location is **RF Transitions** in your Documents directory. The folder is
created when saving, and the Designer remembers a different folder you choose.
Confirm before replacing different content under an existing name. An unchanged
save keeps the file's modification time. The Connector to Interposer Workflow
places the source footprint and the saved transition.

## Recipe settings

Enter distances in millimetres and angles in degrees. Local geometry uses
+X right, +Y up and counterclockwise positive angles. The signal starts at
the origin, with the exit along +X. `clock_deg` sets the default instance pose.

| Setting | What to enter |
|---|---|
| `signal_via` | `{diameter, drill}` for the adjacent-layer SMD microvia stack, or `null` for a through-hole pin |
| `ground_via` | `{via_type, diameter, drill, construction}`. Use `through` with `null` construction or `microvia` with `stacked` or `staggered` |
| `ground_ring` | `{radius, start_deg, end_deg, count}`. The radius also sets the exit trace length |
| `signal_pads` | Independent `mount` and `exit` diameters, optional uniform `inner` diameter for the other inner layers in the signal span and a list of `overrides` |
| `antipads` | Independent `mount` and `exit` diameters and a list of `overrides`. Every other required layer uses the exit diameter by default |
| `trace_width` | Exit trace width |
| `ground_pour_gap` | Required gap to the ground flood |
| `clock_deg` | Default clock angle |

Each override is an object with a physical `layer` number and a `diameter`.
Use a `null` signal pad diameter to retain the source pad, via land or bare
barrel on that layer. The opposite outer PTH land accepts a physical-layer
override and starts with its source diameter. PTH antipads cover the whole
board. SMD antipads cover the mounting side through the exit layer.

For example, a ground arc from 310° to 50° with five vias uses 310°, 335°,
0°, 25° and 50°. Use a sweep of ±360° for a full ring.

The included experimental B012-L13-01 source has a 15 mil (0.381 mm) plated
hole and a 23 mil (0.5842 mm) signal land. The resulting 4 mil (0.1016 mm)
annular ring raises the drilled-hole warning. See the
[worked example](../../examples/gppo_demo/README.md).

The Designer validates launch geometry against the
[RF transition contract](../../docs/rf-transition-contract.md). Review native
copper connectivity, dielectric data, impedance, electromagnetic performance,
assembly tolerances and rendered or exported copper in the board project. See
[Design](DESIGN.md) for defaults and the artifact format.
