# RF transition contract

This contract governs the approved connector footprint, the transition
authored by the GPPO RF Transition Designer and the Connector to Interposer
Workflow that places them. The [Designer design](../plugins/gppo_rf_transition/DESIGN.md)
defines authoring behavior and the saved artifact format.

| Owner | Responsibility |
|---|---|
| Footprint | Minimum manufacturable connector copper, mask, paste and mechanical outline, independent of the board stackup and exit layer |
| Transition | Additive geometry for one footprint, mount side, copper layer count and exit layer. Preserve the footprint copper |
| Workflow | Place the footprint and transition at one pose, lock the transition, bind nets and keep exact project copies. Designer-owned routing starts at the handoff |

## What the footprint must provide

- Exactly two electrical pads, one signal and one ground. The authoring
  defaults are pin 1 for signal, pin 2 for ground and front mounting.
- One circular signal pad at the footprint origin. It can be SMD copper on
  the mount side or a circular plated through-hole pad with KiCad's ordinary
  padstack. Set a through-hole pad to **remove unused layers, keep start and
  end**. Its minimum land then appears on both outer layers and each inner
  layer with connecting copper. Other inner layers carry the bare barrel.
- One SMD annular ground pad on the mount side, centred on the signal. Its
  inner and outer diameters fit the connector body so the ground flood can
  fill inside and around it. Use a custom pad drawn with a single unfilled
  circular primitive and keep the anchor wholly within the annulus.
- A solid zone connection on the ground pad itself or inherited from a
  footprint set to solid. Thermal relief and inheritance from the zone
  default are invalid.
- All approved source copper is classified as signal or ground. The native
  reader rejects additional copper graphics and unsupported signal shapes,
  including non-plated signal holes and custom signal lands.

A back-mounted connector uses a source drawn for the back and its own
transition. The connector and transition use literal layer names and retain
their authored side.

## Transition geometry and checks

The local signal centre is `[0, 0]`, with the exit along +X. Both pin types
require an inner exit layer. The exit direction and signal origin rotate with
the whole transition on placement. Unsatisfiable geometry blocks validation
unless the check is identified as a warning. The Designer reports findings
without silently changing values.

### Signal and tuning copper

The through-hole pin's barrel carries the signal through the board. The
transition adds a continuous stack of one-layer microvias at the origin
for an SMD pin, from the mount layer to the exit layer.

Signal tuning uses circular native copper on the signal net. It can enlarge
a footprint land or via land, or add a tuning disc on a layer without a
connected land. A disc around a bare barrel must exceed the hole diameter.
For through-hole generation, the model uses the base land on the outer layers
and the exit layer, and the bare barrel on the remaining layers. The
fabrication notes identify intentional inner copper at RF launches.

A tuning request must meet or exceed the existing land. Equal diameters
and `null` omit the overlay and retain the base geometry. Ground overlays
enlarge existing ground via lands on selected layers. For the unresolved
SMD tuning extent and ground overlay scope, see [Open questions](#open-questions).

### Ground via ring

Ground vias sit at a specified radius, evenly spaced across an arc about
the signal. The start and end angles are relative to the local trace exit.
A decreasing endpoint wraps across zero. Partial arcs include both endpoints
and require at least two vias. A sweep of ±360° creates a full circle with
no duplicate endpoint. Equal endpoints and sweeps greater than one
revolution are invalid.

Through ground vias span the board. Microvia rings use adjacent layers and
are stacked at the entered positions or staggered between those positions
and their angular midpoints on the same radius. A staggered ring starts
with the entered pattern at the mount layer. A partial arc of N vias
has N−1 midpoint positions. A full circle has N.

A microvia ring covers every layer pair for a through-hole pin. For an SMD
pin it goes from the mount layer to the ground disc. Ground lands may touch
at a tangent. Check for overlap on every occupied layer, including the two
sets on shared layers of a staggered ring and any tuned ground copper.

The permitted via types are through and adjacent-layer microvia. All
transition vias are copper plated shut because the boards cycle between room
and cryogenic temperatures. Plating feasibility, including drill size and
aspect ratio, belongs to board-level DRC and the final output scripts.

### Antipads and ground disc

Antipads are ground-flood openings centred on the signal. A through-hole pin
has one on every copper layer. An SMD pin has one on each layer from the
mount layer to the exit layer. The opening must clear the signal copper
and ground-pour gap. Ground via lands and ground overlays must stay out
of the opening. On the mount layer, signal copper plus the required gap
must clear the footprint's ground annulus. Antipad rule-area polygons
circumscribe the intended circle with at most 0.001 mm radial overshoot.

For an SMD pin, place a solid copper disc on the ground net on the layer
immediately beyond the exit, with the footprint ground pad's outer diameter
and no antipad. The disc joins the flood solid. The ground ring should
connect it to the footprint ground pad so a foreign track or via touching
the disc triggers a short in ordinary DRC. The Designer reports
`ground-disc-not-tied-to-pad` when the ring fails to land on both the footprint
ground pad and the disc. The disc then relies on the board's flood for its
ground connection. A through-hole pin has no ground disc.

Below the SMD ground disc, through vias continue through the board. See
[Open questions](#open-questions) for their overlay treatment.

### Exit trace, handoff and corridor

Place a native signal track on the exit layer with the specified width,
from the signal centre along +X to the ground ring radius. Its end is
the handoff to designer-owned routing. Track length is derived from the
ring radius. Dogbone and jog launches are deferred and will extend the
handoff definition.

Exclude copper pours from the rectangular corridor between the signal
centre and the trace end. The corridor width is the trace width plus
one ground-pour gap on either side. Ground lands, drilled barrels and
overlays on the exit layer must stay outside the corridor. Tangency is
accepted with a contact tolerance of 1e-9 mm.

### Annular ring warning

Report `annular-ring` for an annular ring `(land − drill) / 2` strictly below
5 mil (0.127 mm) for a mechanically drilled plated hole, or 2.5 mil
(0.0635 mm) for a microvia. Apply the limit to the through-hole footprint
signal land, signal and ground via lands and every tuning disc around a
hole on its layer, including inner signal discs around the bare barrel.

## What the Workflow must do

- Match the approved connector footprint's part ID and hash, the copper
  layer count, the mount side and the exit layer. Stackup compatibility
  uses the copper layer count. Recipes and payloads use the literal KiCad
  names for that count. Workflow can group requirements by netclass while
  reusing the same transition across those groups.
- Apply one position and clock to the footprint and transition together.
  Create each saved via, copper disc, antipad, corridor area and exit trace
  exactly, including the saved polygon vertices. Bind signal and ground
  roles to project nets.
- Mark every transition via as filled in KiCad. Call out the copper fill
  material in the fabrication notes. The supported fabrication exports
  report fill, while the material is specified separately.
- Lock every placed transition object, including the exit trace. Start
  designer-owned routing at the handoff point.
- Pin an exact copy of each assignment and its artifact hash in the project.
  A different library hash requires explicit reselection and review before
  changing placed instances.

## KiCad behavior relevant to the contract

These behaviors were verified on a six-layer board with KiCad 10.0.8.

- A connected inner layer carries the through-hole pad's regular land.
  On unused inner layers the flood clears the bare barrel. An added
  signal-net copper disc on an otherwise unconnected inner layer is drawn
  and cleared by the flood without activating the pad land. Gerber tags
  the disc as `Conductor` and preserves its net.
- When Python saves a board, KiCad can assign a touching pad's net to other
  copper, tracks or vias that lack a connection to a pad of their own net.
  Locking a copper disc leaves that behavior in effect. When the ground disc
  has a connection to the ground pad, foreign copper touching it reports
  **Items shorting two nets** through normal DRC.
- Python can set via filling, capping and plugging. Gerber records fill in
  separate `…-filling-<span>.gbr` files, ODB++ uses `filling_…` layers and
  IPC-2581 uses `HOLEFILL` layers. Excellon drill and copper Gerber files omit
  fill.

## Open questions

| Agreed requirement | Current behavior |
|---|---|
| The shared overlay rule permits circular signal tuning on any layer, including a layer without a signal connection. | The generator blocks SMD signal tuning beyond its exit layer, consistent with the current antipad and ground-disc geometry. The intended SMD extent still needs clarification. |
| An SMD transition adds only through ground vias below the ground disc, with no special treatment on those layers. | The generator accepts tuned ground overlays there when the ring uses through vias. |
| Pin 1, pin 2 and front mounting are the default path, with overrides in **Pinout**. | The wx Designer asks for the roles and side every time a source is selected, prefilled with those defaults. |
| The default 21 mil SMD tuning diameter belongs one layer from the exit toward the mount. | The generator sets it on `In1.Cu` for both mounting sides. |
