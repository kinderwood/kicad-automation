# Connector to Interposer Workflow design

## Design source and standing rules

Figma holds the visual specification and design exploration. Use the Figma MCP
connector to read the file's **Read me** and the relevant **Spec** frame,
including its rendered screenshot and text. The Spec defines layout, grouping,
wording, interaction states and colour tokens. Stock wxPython controls follow
the current platform's appearance and KiCad conventions. [Figma design file](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l)

- Netlist source, Netclass type, Layer assignment and Routing permissions.
  [Spec — Nets & Layers](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=251-2)
- Connector assignments, RF transitions, Define RF gangs, Mechanical placement,
  Interposer microvias and Board outline.
  [Spec — Parts & Geometry](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=283-2)
- Review changes and Apply / results.
  [Spec — Finish](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=325-2)

The Workflow uses the shared stepped shell. [Family UI guide](../../docs/plugin-ui.md) ·
[Shared library usage](../../libraries/kicad_ui/README.md)

- The window is modeless. Each step scrolls within its own area. Opening
  Messages keeps the step area stable.
- Use icons from the running KiCad installation with wx stock art as a fallback.
  Match KiCad hover and pressed feedback. Refresh custom surfaces on a system
  colour change. Previews use the dark drawing surface and `PREVIEW_*` colours
  in both themes. Standalone dropdowns keep their native grey appearance.
- Components name their code counterparts. Foundations colour variables match
  `ui_palette()`. Check the text and screenshot of the relevant Spec frame.
- Connector assignment search fields sit above their tables. The footprint
  picker starts with **Clear assignment**. Size editors for GTK and Windows.
  Commit on Enter, focus departure, unit selection or navigation as applicable.
  Workflow and RF Designer use the same [dimension input](../../libraries/kicad_ui/README.md) for lengths.
- Define RF gangs places the gang list, the selected gang’s tabbed editor and
  the gang preview in separate labeled groups. Changing editor tabs keeps the
  preview in place.
- Placement readouts follow the toolbar’s mm, in or mil setting. Store geometry
  in millimetres and convert at the boundary.

[Native visual review procedure](../../docs/development-environment.md#native-gui-validation)

## State and ownership

`WorkflowController` owns the draft and review freshness. Core records,
workbook parsing, geometry, validation and schematic generation run independently
of wx and pcbnew. The worker loads and verifies saved boards in a matching KiCad
Python subprocess. Runtime discovery checks the installation's AppImage
`AppRun`, Python prefix or Windows sibling executable. Each candidate,
including an explicit override, must import pcbnew and report the editor's exact
version. Active board access and mutation happen on the UI thread. SWIG objects
stay on the thread or in the process that owns them.

The desired state uses stable mechanical identities. RF instances are keyed by
gang and location, DC instances by connector reference, and interposer microvias
by pad occurrence, role and layer span. Stable identities restore the same UUID
after removal and reintroduction. The registry and serialized-state checks
establish ownership separately from native group membership. Manual edits,
removals or reparenting of owned objects surface as review conflicts.

Review freshness covers the draft, source board, accepted drawing revision,
workbook and selected library content. Cached library parses and RF validations
are reused only while the bytes stay unchanged. Pinned copies preserve the
selected library and artifact bytes for reopening. Generated project-local
aliases preserve designer library entries. The designer owns the root schematic
apart from one stable workflow sheet entry. Its managed sheets and symbol
libraries live under `.connector-interposer-managed/`. Generated interposer
sheets use a split signal/ground presentation with the selected symbol's pin,
filter and BOM metadata. Unused DC pins are marked NC in the schematic and their
PCB pads remain netless.

## Placement and native objects

Mechanical placement reads the saved drawing layer and fingerprints its
geometry and UUIDs. A placement carries over only while its circle keeps the same
identity and position. A live selection can resolve uniquely to the current saved
circle even if KiCad gives it a different live UUID. Apply aligns the reviewed
drawing identities before publication so a later editor save preserves them.

The anchor roles are the interposer footprint origin, RF gang location 1, DC
pin 1 and each mounting hole's centre. The DC footprint origin is computed
from the transformed centre of pad 1. The same 0.3 mil default centre tolerance
applies to required RF locations, all DC electrical pads and a complete
interposer pad-circle population. Required sets must match one-to-one. Missing
or partial interposer sets produce a warning. Required mismatches report the
feature, deviation and tolerance. Multiple candidate circles remain ambiguous.
Board outline reconciliation owns only its explicitly captured, validated
contours.

RF transition requirements group locations by netclass, mapped copper layer,
connector footprint and mounting side. Compatibility uses footprint identity and
hash, copper layer count, mounting side, exit layer and the signal pad's mounting
type. The workflow consumes the `gppo.artifact/3.x` envelope with the `gppo.rf/3.0`
payload. The accepted copper layer counts are integers from 3 through 30, with
exits on physical L2 through L(N−1). Placement requires a loadable KiCad board
with the same count. KiCad 10.0.0 and 10.0.8 reject native odd-layer board files.
Physical layer numbers resolve to the board's enabled copper layers in
top-to-bottom order. Saved pin roles bind the approved footprint pads and matching
symbol pins. The transition uses top-view coordinates on either side and shares
the connector's position and clock angle. KiCad flips the approved footprint for
back mounting.
Placed transition objects are locked. The exit trace and its clearance corridor end at the saved handoff.
The RF Designer draws the adjoining route to the preview edge. Board routing
beyond the handoff belongs to the layout designer. For same-name content
changes, Review shows short hashes beside the transition name. KiCad 10.0.8
sets via filling through `PCB_VIA.SetFillingMode(FILLING_MODE_FILLED)`.
KiCad 10.0.0 uses a native template via loaded with `(filling yes)` because
its Python binding lacks the enum constant. [RF transition physical contract](../../docs/rf-transition-contract.md#what-the-workflow-must-do)

Interposer microvias form a separate locked group. Their uniform diameter/drill
pair comes from Board Setup presets that satisfy the microvia minima and
minimum copper clearance at the smallest interposer pad pitch. A ground pin
spans every adjacent copper pair. A signal pin spans from the mounting side
to its internal routing layer, skips the next pair, and uses GND on the
remaining pairs. Back mounting reverses the traversal. The generated vias
carry no IPC-4761 treatments.

## Reconciliation and recovery

Apply verifies an isolated candidate and stages exact before and after project
files. On the UI thread it reconciles the active board, verifies managed and
designer-owned objects, and publishes the staged files. Close Schematic Editor
for Apply. Journal recovery requires all project editors closed because native
Undo cannot reliably restore every state and group membership covered by the
transaction.

An isolated designer track/via component may be retagged when it connects at
least two affected pads and all its boundary pads move together to one new net.
It retains its UUIDs and geometry. The RF transition handoff is also a valid
routing endpoint. Physical or topology changes affecting designer copper,
incomplete boundaries, zones and net-bearing shapes block reconciliation.
