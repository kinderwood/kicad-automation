# GPPO RF Transition Designer

The GPPO RF Transition Designer is an independent KiCad ActionPlugin for
librarians to author reusable transition geometry from approved connector
footprints. Version **0.5.0** is a testing build. Supported KiCad versions run
from **10.0.0 through 10.0.8**, with automated validation at both endpoints.

Install its independent PCM package or copy this directory into KiCad's
scripting `plugins` directory. Restart PCB Editor and choose
**Tools → External Plugins → GPPO RF Transition Designer**. The Designer
saves transition files and reads source footprints. It needs no other
plugin.

## Author a transition

1. Choose **Select approved GPPO…** and open a librarian-approved
   `.kicad_mod`. The pad roles dialog offers `1;2;front` for signal pad,
   ground pad and mounting side. Change those values for a source with
   different pad numbers or for a source drawn on the back. One source
   selection can be used with any eligible copper layer count.
2. Edit the recipe JSON. The first source selection fills in defaults for
   the part. Subsequent selections preserve the current recipe settings
   and replace the part. Selecting a through-hole replacement also sets
   `signal_via` to `null` and fills in missing antipad layers using the
   largest current antipad diameter.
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
name to make a duplicate. Use the file's modification time for its last-saved
time. Library files and source footprints are distinct inputs to placement,
which the Connector to Interposer Workflow performs separately.

## Recipe settings

Enter distances in millimetres and angles in degrees. Local geometry uses
+X right, +Y up and counterclockwise positive angles. The signal starts at
the origin, with the exit along +X. `clock_deg` sets the default instance pose.

| Setting | What to enter |
|---|---|
| `stackup` | Literal KiCad copper layers in top-to-bottom order, such as `["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]` |
| `signal_layer` | An inner copper layer for the exit trace |
| `signal_via` | `{diameter, drill}` for the adjacent-layer SMD microvia stack, or `null` for a through-hole pin |
| `ground_via` | `{via_type, diameter, drill, construction}`. Use `through` with `null` construction or `microvia` with `stacked` or `staggered` |
| `ground_ring` | `{radius, start_deg, end_deg, count}`. The radius also sets the exit trace length |
| `tuned_signal_copper` | Diameter or `null` on every copper layer. Use `null` to omit added copper while retaining the base lands |
| `tuned_ground_copper` | Optional enlarged diameter on layers with ground via lands |
| `antipads` | Diameter on every copper layer for through-hole, or from the mount through the exit layer for SMD |
| `trace_width` | Exit trace width |
| `ground_pour_gap` | Required gap to the ground flood |
| `clock_deg` | Default clock angle |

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
