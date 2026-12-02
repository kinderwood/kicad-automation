# KiCad stepped UI

This wxPython library contains the controls and window layout extracted from
Connector to Interposer Workflow. Use it when a plugin adopts the stepped
shell. The BGA wizard uses KiCad’s own wizard interface.

| Module | Responsibility |
|---|---|
| `shell` | Stepped dialog, page scrolling, navigation, guidance box, toolbar buttons and focus outline |
| `appearance` | System palette, clipped-text detection and painted status glyphs |
| `icons` | Light and dark toolbar artwork from the running KiCad installation |
| `status` | Checklist rows and their four display states, usable without wx |
| `tables` | FilteredTable browser, assignment-cell rendering, read-only cells, search controls and content-based column sizing |

## Use from a plugin

Import through the plugin’s own package, for example
`from .kicad_ui.shell import SteppedDialog, Toolbar`. Supply step names,
toolbar actions, checklist values and handlers. Fill the shell’s page windows
with the tool’s controls. The optional `identity` callback builds a panel above
the step list. Supply each step’s description and checklist row count as
`guidance_sizes` to size the About box. Use `SteppedDialog.TAB_INSET` where
notebooks meet the page edges (8 wx sizer units).

`FilteredTable` provides the browser. Supply column headings, filter specs,
keyed rows and selection and open handlers. The table matches text and choices.
The plugin owns its data, file state and validation.

In a source checkout, the plugin's small `kicad_ui/__init__.py` points Python
at this directory. The PCM builder replaces that entry with this package’s
Python modules inside the plugin ZIP. Each consumer imports its bundled
version privately. For a manual installation use the built ZIP, as described
in the plugin README. [Design and review](DESIGN.md)

Use `dimensions.DimensionInput` for numeric length fields with an independent mm, mil, inch or um selector. Enter and focus loss normalize a typed suffix. Changing the selector applies its unit to the current number.
