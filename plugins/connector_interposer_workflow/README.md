# Connector to Interposer Workflow

Version **0.11.1**, testing release. Supports KiCad **10.0.0 through 10.0.8**.
Automated compatibility checks run on **10.0.0** and **10.0.8**. [Runtime evidence
and limitations](../../docs/connector-interposer-implementation.md)

The PCB Action Plugin reconciles an open project against a netlist, a mechanical
drawing and librarian-approved library parts. RF locations use individual
signal-plus-shield connectors. Each DC connector uses one single-unit multi-pin
symbol and footprint. Footprint and RF transition authoring use independent tools.

Install through the Plugin and Content Manager catalogue or use its **Install
from File** action with the Workflow ZIP. For manual installation, copy the
ZIP’s `plugins/` contents into a `connector_interposer_workflow/` folder in
KiCad’s user scripting plugins directory. The ZIP includes the shared UI.
Restart PCB Editor or refresh plugins. Save the PCB in its project, then open
**Tools → External Plugins → Connector to Interposer Workflow**.

## Workflow settings

Settings are edited in memory. **Save workflow settings** writes the draft and
accepted inputs to the project sidecar and asks before replacing it.
**Delete workflow settings** removes the sidecar and leaves the current draft
open. **Reset workflow settings** clears the draft while retaining the project
identity, board stackup and saved sidecar. Closing with unsaved changes prompts
you to save.

If the sidecar cannot be loaded, **Delete and open** starts with fresh settings
and retains the existing project identity when available. **Keep and close**
preserves the sidecar and exits.

The About checklist explains what each step needs. Click a line to find its
control. Use the toolbar units button to cycle through mm, in and mil for
readouts, or hold it to choose a unit. **Refresh libraries** rereads KiCad's
footprint libraries and searches the project for RF transition files. The
message log holds review and Apply details.

## Steps

1. **Netlist source.** Open an `.xlsx`, UTF-8 `.csv` or delimited UTF-8 `.txt`
   file. Choose the worksheet, header row and any rows to exclude. Map seven
   fields to unique populated columns (`Signal`, `NetClass`, `Interposer`,
   `Interposer Pin`, `Connector`, `Connector Pin` and `Layer`). Exact, unique
   headers map automatically when choosing a worksheet or reloading. In an empty
   mapping, choosing Signal can fill the next six consecutive populated columns.
   Changing the header row preserves mappings by physical column. **Open Full
   Table…** shows the included rows, their original source row numbers and the
   mapped values. Correct malformed included rows before review. Use **Reload**
   for same-path workbook edits, then review the detected mappings again.
2. **Netclass type.** Classify each imported netclass as RF or DC. **Auto Assign**
   fills empty rows from exact `J#` DC references, exact `J###` RF references, or
   the exact `DC` netclass. Resolve conflicting evidence before review.
3. **Layer assignment.** Map each netlist layer to enabled KiCad copper.
   **Auto Assign** fills empty rows with unambiguous numeric matches.
   `F.Cu`, `In1.Cu` and `B.Cu` are physical layers 1, 2 and the final layer.
   Custom names must contain one numeric run to participate.
4. **Routing permissions.** Set which netclass and mapped-layer combinations
   are allowed. New combinations start allowed and existing restrictions stay
   in effect. A disallowed combination blocks Review Changes. The matrix
   applies to workflow validation only.
5. **Connector assignments.** Select the interposer and each RF gang's
   two-pin symbol, and a single-unit multi-pin symbol per DC connector.
   Interposer and DC symbols must contain every used pin. The footprint picker
   follows the chosen symbol's footprint filters and requires an exact
   electrical pin/pad match. Unused DC pins become explicit no-connects. The
   **All** row sets a symbol or footprint for every RF or DC row in its table,
   including filtered rows. Edit individual rows to override them. Native
   `.pretty` and `.kicad_sym` libraries are read from the loaded project and global
   tables, with project entries taking precedence.
6. **RF transitions.** Assign an optional saved transition per netclass, mapped
   layer, connector footprint and mounting side. Choose from the project files or use
   **Browse…** for another library. Compatibility checks the footprint identity
   and content, copper layer count, mount side, exit layer and signal pad type.
   Transition files accept 3 through 30 copper layers and an inner exit layer.
   Placement requires a matching board. KiCad 10.0.0 and 10.0.8 reject saved
   boards with an odd copper layer count.
   The saved physical exit layer resolves to the board's current layer name.
   If the transition uses custom pin numbers, choose a symbol with matching pins.
   A transition can serve any netclass. Apply copies the exact file into the project.
   If its library file is re-saved, explicitly reselect it to adopt the new
   content, then review the affected instances. A changed file without a pinned
   copy blocks review until it is reselected. Designer routing starts at the
   end of the placed transition's exit trace. [Physical contract](../../docs/rf-transition-contract.md)
7. **Define RF gangs.** Select a gang and enter row populations, X offsets,
   position pitch and row pitch for multirow patterns. Linear inputs default to
   mil and accept `mm`, `mil`, `inch` or `um` suffixes. Choose row-major,
   serpentine, column-major or custom numbering. Set pattern rotation,
   connector orientation, side and optional mirror independently. The
   numbered preview marks location 1 as the drawing anchor. A gang becomes
   defined once its geometry and numbering match the netlist. Copying gang
   settings preserves each target's anchor and selected library parts.
8. **Mechanical placement.** Import the drawing using PCB Editor's
   **File → Import → Graphics**, then save the PCB. Choose the drawing layer
   (default `User.Drawings`) and a part row. **Pick in Editor** takes the next
   selected drawing circle for the interposer origin, RF location 1, DC pin 1
   or mounting-hole centre. **Use Proposed Match** accepts a unique full
   pattern fit; **Show in Editor** highlights the occupied circles. Set
   interposer and DC side and rotation under their tables. To place an
   optional mounting hole, select its footprint and add its reference first.
   Mounting holes are board-only. **Advanced** holds the circle centre
   tolerance (default 0.3 mil). Every RF location and DC pad, including NC
   pins, must have an unambiguous match. A complete interposer pad
   circle set is checked at the same tolerance. A missing or partial
   interposer set warns and can proceed. Repick moved or re-imported anchors.
9. **Interposer microvias.** Optionally enable generated stacks and choose a
   valid predefined via size from Board Setup. Ground pins connect through
   every adjacent copper span. A signal pin connects to its internal routing
   layer, skips the next span and uses GND for the remaining spans. Apply
   creates locked, untreated native microvias. An invalid size or outer signal
   layer blocks review.
10. **Board outline.** To manage an outline, enable it and select the outer
    boundary and any centre cutout separately. Use **Pick in Editor** for the
    segments and **Show in Editor** to inspect them. Review checks closure,
    intersections and ownership. Designer-owned Edge.Cuts are preserved.
11. **Review changes.** Click **Review Changes** and approve saving the PCB.
    Review also saves workflow settings and asks before replacing a sidecar.
    **Problems** lists errors, conflicts and warnings.
    Select one and use **Go to Step**. Errors and conflicts block Apply.
    Select a change summary row to inspect its before and after values.
    Changes to inputs or settings require a fresh review. Designer copper
    affected by physical or topology changes blocks Apply. An isolated
    track/via route may be eligible for a reviewed net reassignment.
12. **Apply / results.** Close Schematic Editor, leave PCB Editor open, and
    confirm **Apply to Board…**. The workflow stages and verifies the update
    before reconciling the live board and publishing project files. The
    result shows the board, report and recovery journal.

## Files and recovery

The sidecar ends in `.connector-interposer-workflow.json`. The accepted workbook
is stored under `.connector-interposer-inputs/`, and pinned parts and RF
transitions under `.connector-interposer-pinned/`. The workflow writes an
instance registry, reconciliation report, BOM and managed schematic files.
One managed sheet entry links the designer's root schematic to children under
`.connector-interposer-managed/`. Keep existing tool references during native
annotation. Changes to owned objects, managed files or the sheet entry can
block the next Apply.

If Apply is interrupted, close the affected project in every KiCad editor. If
Apply already updated the open board, close PCB Editor without saving. Open
Workflow from another saved project and use the **Recovery** tab to select
the interrupted project's `.connector-interposer-recovery/transaction-*/journal.json`.
Click **Recover Project…**. Recovery checks disk hashes and stops if files have
changed since the transaction.

The testing release covers reviewed placement and reconciliation. Fabrication
still requires completed routing, verified planes and stackup, production DRC
and RF qualification. [Known limitations](../../docs/connector-interposer-implementation.md#open-capabilities)
