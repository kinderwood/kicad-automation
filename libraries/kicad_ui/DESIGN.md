# Shared UI design

Workflow is the native reference for the shell. It supplies the toolbar
spacing and button states, the selection highlight and separate icon gutter,
the blue checklist, the focus outline, and window sizing against the current
display. Operating-system colours, font measurements and KiCad artwork come
from the running installation.

## Tables and filters

Use the common cells, column measurement and search control wherever the
same interaction recurs. Today’s Workflow has a search field above its
assignment tables. The RF browsers share a tinted filter band directly beneath the headings.
Each control fills its column with a 4-unit inset on each side and 5 above
and below at the design scale. The band extends across unfiltered columns.
When that browser is implemented, put header/filter alignment, shared column
widths, scrolling, full-row selection and overflow handling here. Supply the
rows, filter values and matching predicates from the plugin. Prove the
composite first on Transitions Library against its frame, then use it on
Connector.

## Initial acceptance

Compare every Workflow step and its tabs before and after extraction, with
matching data, window sizes, themes and focus. Include the part picker,
workbook data dialog, messages, units palette and a highlighted finding.
Inspect differences at their original resolution. Keep the one-time captures
outside the repository. Existing behavioral and package-loader tests remain
the regular checks. [Family UI guide](../../docs/plugin-ui.md)
