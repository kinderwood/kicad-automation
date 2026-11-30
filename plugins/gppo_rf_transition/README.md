# GPPO RF Transition Designer

The GPPO RF Transition Designer is an independent KiCad ActionPlugin for
librarians to author reusable transition geometry from approved connector
footprints. Version **0.7.1** is a testing build. Supported KiCad versions run
from **10.0.0 through 10.0.8**, with automated validation at both endpoints.

Install its independent PCM package or copy this directory into KiCad's
scripting `plugins` directory. Restart PCB Editor and choose
**Tools → External Plugins → GPPO RF Transition Designer**. The Designer
saves transition files and reads source footprints. It needs no other
plugin.

## Author a transition

1. Choose **Select approved GPPO…** and open a librarian-approved
   front-authored `.kicad_mod`. Choose **Front** or **Back** in **Mounting
   side** for the same source. **Pinout** starts with pad 1 for signal and
   pad 2 for ground. If the source uses other identifiers, click the
   finding in the blue connector box to edit the relevant setting.
2. Edit the parameter JSON on **Recipe**. The first valid source selection
   supplies its starting via settings and ring radius. Subsequent source
   and side changes preserve the entered parameters for review.
3. Enter a **Name** and choose **Validate / Preview**. Select a layer to
   inspect the saved geometry on it. The arrow shows the default clock's
   exit direction. Resolve any blocking finding before saving. Warnings
   appear in the report and permit saving. Revalidate after editing the
   recipe or name.
4. Choose **Save…** and select your library directory. The Designer writes
   `<name>.gppo-rf.json`. A name starts with an ASCII letter or digit and can
   contain up to 128 ASCII letters, digits, periods, underscores or hyphens.
   Confirm before replacing different content under an existing name.
   Saving identical content preserves the file and its modification time.

Use **Open transition…** to check integrity, regenerate the saved payload
and reopen the recipe. Save under the same name to update it or under a new
name to make a duplicate. To edit a reopened transition's pin mapping,
select its source footprint so the Designer can recheck the mapping. The
file's modification time is its last-saved time. The Connector to Interposer
Workflow places the source footprint and the saved transition.

## Recipe settings

Enter distances in millimetres and angles in degrees. Local geometry uses
+X right, +Y up and counterclockwise positive angles. The signal starts at
the origin, with the exit along +X. `clock_deg` sets the default instance pose.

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
