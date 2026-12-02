# GPPO RF Transition Designer design

Mechanical engineering and system architecture specify the connector. RF
engineering optimizes the transition in simulation. The Designer captures
that geometry for the PCB library and checks whether it can be laid out.
A finding should identify the geometry and violated limit so the engineer
can revise the simulation constraints. The footprint is the primary source
for connector geometry. [RF transition contract](../../docs/rf-transition-contract.md)

## Authoring UI

The two RF Spec pages define the four steps and their supporting states.
[RF visual Spec](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=528-2) · [Transition geometry Spec](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=571-1902)

Use the [shared shell](../../libraries/kicad_ui/README.md), its
[table and shell design notes](../../libraries/kicad_ui/DESIGN.md) and the
[family UI guide](../../docs/plugin-ui.md). Show the active transition name
and file state above the step list on every page. Label them Transition and
Status. Give the name the strongest emphasis and the state the next strongest.
[Library frame](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=398-382) · [Connector frame](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=399-490) · [Layers frame](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=399-751)

1. **Transitions Library.** Show name, connector, signal pin type, mounting
   side, copper layer count, physical exit layer and last saved (file modification
   time). Group New, Open and Duplicate above the table using the installed
   KiCad toolbar icons at the main toolbar size. Set the column filters in a
   distinct band immediately below their headings. Search by transition name
   and partial connector part ID. Offer choices for pin type, layer count and
   exit. Filter Side by All sides (default), Front or Back. Combine active
   filters. On the Library folder tab, show the full current path beside the
   folder picker. Let long paths wrap. Initially use RF Transitions in the
   user’s Documents folder and remember any folder they choose.
   Sort rows by transition name. Highlight the selected row. Bold every cell in the open transition’s row,
   including when that row is also selected. Open and Duplicate
   act on the selected saved row. Disable both when selection is empty, including
   after filtering out the selection.
   New remains available. Open the selection explicitly or by double-click. Browsing
   and filtering preserve the open transition and its edits.
   **New** takes a name and opens defaults in memory. The row appears after
   the first successful save. The New and Duplicate dialogs ask only for the
   name. **Duplicate** copies the selected saved file to
   a new name immediately, adds its row and opens the copy after the write
   succeeds. Keep the current edits safe when switching files.
2. **Connector.** Locate the specified footprint. Bold the assigned connector across the whole row.
   Choose a library in the first column. Search by footprint name in the second
   and filter by signal pin type in the third, with
   each control beneath its column heading. **Pinout** holds the
   signal and ground mapping, defaulting to pads 1 and 2. Use a green check for
   a validated mapping, a red X for a failed mapping and a grey dash when
   the connector is unchosen. Keep failed mappings visible and navigate when
   the user clicks the finding. Footprint sizing is the responsibility of the footprint author.
   Check the entered transition against its source geometry on Transition.
3. **Layers.** Place the Front/Back mount selector here. Default to Front for a
   new transition and restore the saved side when reopening one.
   Use an integer spinbox for PCB copper layers, stepping by one within
   the contract range. List only valid physical exits in the Signal exit layer
   dropdown. Apply spin-button changes immediately and typed counts when the
   user commits the field. Preserve a still-valid exit after a count change. If it falls
   outside the new board, show a required choice and flag Layers until the
   user selects an exit. Update **Layer cross-section** when the count, exit or
   mount changes. Keep L1 at the top and LN at the bottom. Draw the connector
   on its mount face. For every pin type, draw a single schematic via tube
   ending at the selected exit, with a labeled trace leaving it. Group
   intervening layers by count and omit empty groups.
4. **Transition.** Open on **Signal vias**. Show the signal microvia hole and
   pad only for a mapped SMD signal. Disable both fields for a PTH or unresolved signal.
   A source geometry finding preserves the identified pin type. Clicking it shows the reason and the footprint path in Messages. The cross-section
   shows the signal conductor and via span. **Ground vias** holds the ground
   via settings. Label the stacked/staggered choice **Pattern** and the
   radius, count and angle section **Radial Pattern**. Show calculated **Pitch**
   in degrees beside the pattern inputs. For a partial arc, divide the swept
   angle by count minus one. For a full ring, divide 360° by count.
   **Signal exit** groups trace width and ground gap under **Transmission
   line geometry**, with **Channel width** equal to trace width plus twice
   the gap. Use the Workflow read-only cell for both calculated values, with a separate
   label and the unit beside the value. Keep Signal microvia, Vias and Transmission line geometry
   in one field column at every window width. Keep the Radial Pattern pairs
   Radius/Count and Start/End on their own rows, with Pitch below.
   Omit captions summarizing extent, pitch, trace length or via construction. Author the exit along local +X
   (right) and write a zero default clock. Keep clock out of the editor.
   Workflow applies the gang’s connector rotation to the footprint and
   transition together during placement. In the **Layers** tab, show Layer,
   Base copper, Tuned copper ⌀ and Antipad ⌀ in that order. Selecting a row
   shows that physical layer in the plan view. On taller stacks, scroll the
   layer rows only after the grid fills the available editor height. Keep short tables
   at their content height. While scrolling, the headings and previews stay visible.
   Base copper is a readout of the footprint or generated copper on that layer
   before signal tuning. **Use base** keeps that feature as drawn. A numeric
   entry specifies the finished signal copper diameter on that layer. Edit each physical row independently, including during typing.
   The initial pattern may repeat values. An antipad cell’s unit menu offers
   **Use minimum** to enter that layer’s current signal diameter plus twice the
   ground gap as a numeric value. On a
   PTH opposite face the tuning starts at Use base. Beyond an SMD exit both
   tuning columns are disabled. The disc is read-only base copper. The ground via pad diameter comes from the
   ground via stack. Enclose the tabbed editor in a native static box labeled
   **Transition definition** on the left. The matching **Transition preview** box on the right encloses
   two titled boxes, **Plan view** above **Cross-section**. Each contains its
   own controls and drawing. Beside the plan layer selector, use solid caret buttons: ▲ steps one
   physical layer toward L1 and ▼ steps one toward LN, on either mount side. Follow Workflow’s **Define RF gangs** step for the group border,
   8 px inset and 8 px gap between panes. Keep both drawings in place on
   all four tabs. Align both edges of the Channel width readout with the
   Trace width field above it.


### Transition implementation frames

Each tab has one 1280 × 800 reference screen on the left. The examples to its right show what changes within that tab.

| Tab | Nominal screen and variations |
| --- | --- |
| [Signal vias](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=632-740) | PTH default with disabled microvia fields; enabled SMD inputs and six-layer preview. |
| [Ground vias](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=632-741) | Stacked and staggered microvias. Through vias with invalid copied dimensions, field markers, checklist findings and the resulting overlap in plan. |
| [Signal exit](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=632-742) | Transmission line geometry and calculated channel width. Compare Flat and Realistic at the same scale. |
| [Layers](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=632-743) | Four-layer PTH, six-layer SMD and a 30-layer table with scrolling rows beneath a fixed header. |

Draw the current entries whenever they define geometry, including a rule violation.
Show overlapping lands or an obstructed exit at the entered dimensions. Keep
blocking findings active and Save disabled. If a missing or unparseable value
prevents drawing a feature, omit the dependent geometry and keep the rest visible.

### Plan view

Fit the transition to the canvas. Show one opaque physical layer on a dark
drawing surface in both application themes. The layer selector, caret buttons
and Layers table select the same layer. Dimensions can be turned on or off.
Label the signal and ground diameters **Sig pad**, **Sig hole**, **Gnd pad**
and **Gnd hole**, each with ⌀. Also show antipad, trace, ground gap, channel and ring diameter. On the exit layer, continue the
trace and its clearance to the right edge. This depicts the adjoining board
route. The saved trace and clearance corridor end at the handoff.
[Dimensions and physical-layer examples](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=632-744)

Copper colour follows physical layer number on either mount side. L1 is red
and LN is blue. From L2 through L(N−1), repeat green, orange, teal and rose.
Fill each ground via land to its diameter with a 50% white tint of the plane colour.
Draw the darker hole directly inside the land with no outer stroke.
On a layer without transition copper, show the solid layer colour and only
**No transition copper** inside the drawing. Always display the physical layer number. Clearances expose the dark canvas.
Use the bound Figma swatches for copper, lands, holes and dimension marks.
[Palette and sequence](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=632-746)

### Cross-section

Use two mutually exclusive radio buttons, **Flat** first and selected on opening,
then **Realistic**. Both show the same longitudinal cut and horizontal scale.
Draw the PTH stub or adjacent-layer signal microvias, lands at their actual pad
diameters, and the opposing SMD ground disc out to the outer tangent of the ground
via lands. A through ground via continues to the opposite face, including past
the SMD disc. Draw each microvia wider toward physical L1 and narrower toward LN on either mount side, in both finishes. The taper is illustrative. Stacked microvias meet at shared lands. Continue the exit trace to
the right edge as in the plan. [Construction and finish examples](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=632-745)

For a PTH signal pin, scale the bore from the footprint hole diameter. In the
examples the pin is two-thirds of the bore diameter and each cut wall is 9%,
drawn outward to preserve the loose-pin clearance. These two proportions are
illustrative. Start the visible exit trace at the exit-side barrel wall.

- **Flat** uses red for signal copper and gold for ground. Lands are darkest,
  barrels are midtone, and planes and traces are lightest. Show the grey pin
  against a white bore.
- **Realistic** uses material shading. Use a warm neutral connector insulator.
  Keep the PTH bore continuous behind the pin, with a visible neutral gap, a
  narrow shaded inner surface and a brighter cut wall joined to the annular
  lands. Fill etched clearances with the board dielectric hue and a slightly
  flatter gradient. Give through vias and microvias the same copper finish,
  with the highlight across the barrel width.

Transitions Library and Connector both use the
[family sizing rules for browsing tables](../../docs/plugin-ui.md#size-the-stepped-shell-and-browsing-tables).

**Save** is a window toolbar action. Show **New · unsaved**, **Saved** or
**Modified** beneath the active name. Enable Save for new or changed content
that passes blocking checks. Warnings allow saving. Show each blocking finding
in its step’s blue checklist and mark every affected step. Keep the current
page, focus and scroll position until the user navigates.
An unchanged file keeps its timestamp. Confirm before replacing different
content. On a write failure, show the destination and reason, keep the edits
and allow retry or a folder change. If Save is disabled on exit, identify the unsaved
transition or edits that will be lost and offer Exit and Cancel, defaulting to Cancel. Update the saved state only after success.

### Visual review states

Alongside each main frame, compare the views that change what the user sees.

| Step | Supporting views |
|---|---|
| Transitions Library | [Selected row differs from open file](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=529-445) · [Folder](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=470-1083) · [New](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=398-648) · [Duplicate](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=398-662) · [Replace](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=402-1210) |
| Connector | [Pinout](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=399-728) · [Missing signal pad](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=529-200) |
| Layers | [Bottom mount](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=399-923) · [Exit invalidated by layer count](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=529-281) |

When the exit needs selection, keep the mount and board faces visible in the
cross-section. Draw the signal path again once the user chooses a valid exit.

### Current implementation

Transitions Library and Connector use the shared shell and filtered table.
Connector lists enabled local KiCad libraries first. It reads footprints only in
the chosen library. Reopening an assigned connector selects its library. Project library
nicknames take precedence over global ones. Filtering preserves the assigned
source. Pad choices include the current assignment even when it is missing
from the selected footprint. Source geometry that the recipe cannot capture
is reported on Transition. Layers edits the physical layer count, exit and
mount side in the same draft that drives the Transition controls and previews. Opening a transition verifies its saved payload. Saving a recipe with a directly selected footprint
rechecks the source hash.

### Transition validation and review

The four tabs share one draft. Switching tabs, selecting a preview layer,
switching finish or changing toolbar units preserves its modified state.
Length inputs use Workflow’s independent unit selectors. Enter or leaving the field moves a typed suffix into its selector. Changing the selector applies that unit to the entered number. Toolbar units control readouts and dimensions. Pitch stays in degrees. Check transition vias
and added tuning lands. The nominal 23 mil footprint land with a 15 mil
hole belongs to the footprint. Its 25 mil tuned exit has a 5 mil annulus.

Show annular-ring warnings on the **Annular rings** row in the blue box.
For one warning, show the measurement and threshold. For several, show the
count and list the individual findings in Messages. Clicking the checklist
row takes the user to the affected setting. If the row groups findings,
successive clicks visit each one. Mark Transition with the warning
indicator and keep Save available when a changed draft has warnings only.
A blocking finding takes precedence and disables Save.
[Warning example](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=649-29)

Compare the four native tabs with their reference frames at 1280 × 800.
Also check the 980 × 640 window, 30-layer scrolling, back-mounted SMD,
warning-only Save and recovery from overlapping ground lands and an obstructed
exit. Reopening a recipe preserves each physical layer’s diameters.

### Starting recipe

The starting values are specified in mils and converted once to the recipe's
millimetres. KiCad reports the
source part's geometry in its native units for inspection.

The current generator uses these example dimensions.

| Setting | Starting value |
|---|---|
| Layers and exit | Four copper layers, exit on physical L3 |
| SMD signal microvias | 5 mil (0.127 mm) drill, 10 mil (0.254 mm) pad |
| Ground vias | Stacked microvias with the same drill and pad, centered on the annular ground pad's mid-radius |
| Ground arc | 11 positions from 30° to 330°, spaced by 30° |
| Trace and ground-pour gap | 10 mil (0.254 mm) trace and 8 mil (0.2032 mm) gap |
| Antipads | 43 mil (1.0922 mm) for mount and exit, with all other required layers taking the exit value |
| Signal tuning | 25 mil (0.635 mm) on the exit layer. The mount, other inner layers and opposite outer PTH land retain the source or via geometry |
| Clock | 0° |

For the example GPPO the ground ring radius is 43.75 mil (1.11125 mm).
The first land clears the exit corridor by 0.098 mm (3.9 mil), requiring
an offset of at least 24.3°. Neighbouring lands are 0.575 mm apart.
The same pattern also validates as a staggered ring. The default 2.5 mil
microvia annular ring meets the warning threshold exactly.

## Artifact boundary

The Designer writes the `gppo.artifact/3.0` envelope. Supported consumers read
the `3.x` envelope with a `gppo.rf/3.0` payload. The envelope fields are
`schema`, `name`, `kind` (`rf-transition`), `payload_schema`, `recipe`,
`payload`, `compatibility`, `required_capabilities` and `hashes`.
`compatibility` contains `part_id`, `part_sha256`, `mount`, `side` and
`copper_layer_count`. The exit layer is `payload.layer_roles.signal`.

The `gppo.rf-recipe/5.0` recipe pins generator identity and version, units,
parameters and the inspected source descriptor. Source inspection is
independent of stackup. Reopening requires a known generator and recipe
schema and exact payload regeneration. Placement uses the validated saved
payload directly, independently of a running Designer or a reopenable recipe.
Regenerate artifacts from their source when the envelope or payload schema
is unsupported.

Canonical JSON is UTF-8 with `sort_keys=True`, `separators=(',', ':')`,
`ensure_ascii=False` and `allow_nan=False`. SHA-256 covers the `recipe`,
the `payload` and the complete `artifact` excluding `hashes`. Changing the
name or compatibility changes the envelope hash. Object iteration follows
explicit stackup order, so sorting JSON keys preserves object-list order.
Hashes verify integrity. Approval comes from the librarian's source selection.

Payload geometry uses millimetres and `x-right-y-up-ccw`. `net_roles` are
`signal` and `ground`. `pin_roles` maps those roles to the inspected source
pad identifiers. `layer_roles` records the physical `mount` and `signal`
layer numbers. Every payload and recipe layer reference is an integer,
numbered from 1 at the top to N at the bottom on either mounting side. Via
spans record the two endpoints in ascending physical order. The anchors
are `signal` at `[0, 0]`, `exit_direction_deg` at `0` and
`handoff` at the trace end. `default_clock_deg` is a separate default pose.
Objects use stable local IDs.

| Object `type` | Fields and constraints |
|---|---|
| `via` | `id`, `net`, `at`, `layers`, `diameter`, `drill`, `via_type` (`through` or `microvia`), `fill` (`copper`) |
| `copper` | `id`, `net`, `shape` (`circle`), `at`, `layer`, `diameter`, `purpose` (`signal-overlay` or `ground-disc`) |
| `keepout` | `id`, `net`, `shape` (`polygon`), `layers`, `points`, `prohibit` (`["copperpour"]`), `purpose` (`antipad` or `exit-corridor`), plus `tolerance_mm` for an antipad |
| `track` | Exactly one, with `id` `exit-trace`, `net` `signal`, `layer`, `width`, `start` at `[0, 0]` and `end` at the handoff |

The required native capabilities are `native-vias`, `net-copper-shapes`,
`layer-rule-areas`, `native-tracks` and `filled-vias`. Add
`adjacent-microvia-stacks` when a payload contains microvias. A consumer must
reject an artifact whose required capabilities it cannot satisfy.

The library directory itself is the catalog. It contains one
`<name>.gppo-rf.json` per transition, with no manifest or embedded timestamp.
Saving uses same-directory staging and atomic placement. An explicit
overwrite can replace a concurrent save. The Workflow compares the envelope
hash with its pinned copy to detect changes. Project manifests own placed
instances and their UUIDs.

## Implementation interfaces

- `model.py` has no KiCad or Workflow imports.
  `default_recipe(part, copper_layer_count=4, signal_layer=3)` constructs the
  starting recipe and `ground_ring_default_radius(part)`
  returns the via-in-pad radius. `review_draft(recipe)` supplies the previews
  with drawable geometry, all findings and their navigation targets. Its
  payload is available only when blocking checks pass. `review_recipe(recipe)` returns
  `{"payload": …, "warnings": […]}` or raises `RFError` at the first blocking
  finding. `generate_payload` and `recipe_warnings` expose the corresponding
  fields. Each warning has `code`, `subject` and `message`. Measured warnings
  also carry `value_mm` and `limit_mm`. Warnings are derived on review and are
  absent from the saved artifact.
- `native.read_base_part(path, signal_pad="1", ground_pad="2", side="front",
  approved=False)` uses pcbnew for pad geometry and data-only S-expression
  inspection for the exact annular custom primitive, whose shared-pointer
  vector the binding cannot reliably iterate. It pins the source hash,
  identity and filename together with approval, mount, selected side, pad roles,
  signal geometry, ground annulus diameters and solid ground zone connection.
- `make_artifact(recipe, name)`, `load_artifact(path, reopen=False)`,
  `artifact_path(directory, name)` and
  `save_artifact(directory, artifact, overwrite=False)` build, read and
  publish files. Saving different content to an existing name without
  explicit overwrite raises `RFExistsError`.
- `list_library(directory)` sorts rows by name. Each row has `name`,
  `connector` (part ID), `pin_type` (`through-hole` or `SMD`), `side`,
  `copper_layer_count`, `exit_layer`, `last_modified` (filesystem seconds
  since the epoch), `path` and `error`. An unreadable artifact keeps its file
  basename as the name, leaves its transition fields empty and gives the reason
  in `error`.
- `GPPORFTransitionDesignerPlugin` is registered as `PLUGIN` on KiCad import.
  RF coverage lives in [test_gppo_rf_transition.py](../../tests/test_gppo_rf_transition.py).
  Use the [development environment guide](../../docs/development-environment.md)
  for validation commands.
