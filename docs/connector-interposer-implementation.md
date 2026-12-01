# Connector to Interposer implementation and acceptance

The Connector to Interposer Workflow is a testing PCM package. It reconciles
approved parts, RF and DC connectivity, and mechanically anchored instances in an
open KiCad project. [User workflow](../plugins/connector_interposer_workflow/README.md) ·
[Design rules](../plugins/connector_interposer_workflow/DESIGN.md)

## Runtime evidence

KiCad **10.0.0 through 10.0.8** is the supported range. The Linux AppImage
integration and packaged-load matrix exercises the two endpoints.

| Check | KiCad 10.0.0 | KiCad 10.0.8 |
|---|---|---|
| KiCad Python and CLI suite | Pass | Pass |
| PCM package loading in the real KiCad runtime | All three packages passed | All three packages passed |
| Native wx dialog under Adwaita light and dark | Pass | Pass |
| Launch Workflow from the native PCB Editor menu and run Review | Unconfirmed | Pass |

The endpoint gate skips display-dependent checks in headless runs. Its
coverage includes workbook and geometry validation, native PCB round trips,
CLI schematic export/ERC, reconciliations, ownership conflicts and interrupted
recovery.
The PCB Editor evidence is from a Linux AppImage session. Windows 11 testing
also reproduced a footprint-menu selection defect. The menu now represents an
empty selection with a **Clear assignment** item, and native regression
coverage checks menu routing. Confirmation on Windows and macOS remains open.

The integration and package gate is `scripts/validate_development.sh`. Add
`--include-native-gui` for the native dialog suite on both endpoints and both
themes. [Development and validation procedures](development-environment.md)

## Worked example

The current automated GPPO demo applies revision C to a fresh copy and requires
a repeated `NOOP`. It checks 28 GPPO locations, the 800-pad interposer with a
complete set of drawing pad circles, and one nine-pin DC connector. The RF
instances use mixed L2/L3 transitions with 924 filled ground microvias, 28 exit
traces and 140 rule areas. Separately, the native A/B electrical reconciliation
checks 29 footprints and 56 reassigned signal pads. Fresh A/B applies and
an A → B → C → A mechanical round trip remain unverified. [Fixture and run instructions](../examples/gppo_demo/README.md)

The demo remains unrouted and lacks completed ground planes. Its physical DRC
reports annular-width, via-diameter, copper-to-edge, dangling-via, dangling-track
and unconnected-item findings. The RF geometry and export checks do not establish
50-ohm impedance, fill feasibility or a qualified fabrication stackup.
Production acceptance requires approved parts, fabrication rules and completed
board DRC. [RF contract and output observations](rf-transition-contract.md)

## Open capabilities

| Area | Remaining work |
|---|---|
| Mechanical input and picking | Retain placements for unchanged circles when a DXF reimport replaces their UUIDs. Re-picking is required today. Validate general magnetic point picking, more DXF structures and repair tolerances, and A/B revision review. |
| Workflow aids | The placement mini-map, first-use help and detachable message log remain deferred. |
| Live transaction and recovery | Validate recovery from the native UI after a PCB Editor interruption. Establish power-loss and concurrent-writer guarantees. Cross-editor reload coordination and full native Undo remain unverified. |
| Cross-platform interaction | Confirm native menu launch on 10.0.0 and investigate Windows/macOS focus, keyboard and accessibility, plus Fedora RPM and Flatpak registration. |
| Guidance layout | The About box fills the available rail height. The RF transitions checklist clips in the Linux captures at [1280 × 800](../review/transitions-library/workflow-checklist-1280.png) and [980 × 640](../review/transitions-library/workflow-checklist-980.png). Fit the guidance to the rail and verify every step at both sizes. |
| Large designs | Measure full-workflow latency, sorting and selection retention. Existing coverage includes a virtual 10,000-row workbook preview. |
| Routing permissions | Decide the per-net UI, search and filtering, reviewable rule edits and `.kicad_dru` ownership. Prototype KiCad router and DRC behaviour before writing rules. |
| Schematic presentation | Assess the labelled gang and paginated interposer sheets on large designs before extending the presentation. |
| RF transition selection | Keep explicit selection until there are reviewed automatic selection rules by footprint, layer and stackup. |
| Via treatment | Decide whether interposer microvias require filling. Establish RF plated-shut feasibility checks for drill size and aspect ratio in the board and fabrication output. |
| Fabrication and RF | Resolve the example's annular ring and cutout clearances with the librarian and fabricator, then re-run DRC and qualify impedance and stackup. |
| Project checkpoints | Define Git integration and recovery policy before adding project checkpoints. |
