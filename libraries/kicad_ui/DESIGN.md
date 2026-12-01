# Shared UI design

Workflow is the native reference for the shell. It supplies the toolbar
spacing and button states, the selection highlight and separate icon gutter,
the blue checklist, the focus outline, and window sizing against the current
display. Operating-system colours, font measurements and KiCad artwork come
from the running installation.

Use native notebook tabs for settings within a step. Apply the shared
`TAB_INSET` around the notebook where it meets the page edges.

## Guidance box height

RF Designer supplies each step’s description and checklist row count to
`build_shell(guidance_sizes=...)`. The shell measures complete steps at the
current rail width and font size, reserves the tallest height below the step
list and leaves spare space beneath it. Changing steps keeps the box still.
At the default and minimum window sizes, every title, description and
checklist line must fit without resizing the dialog or scrolling the box.
Overflow fails visual review. Shorten the guidance or adjust the rail layout
within the existing window budget.

Workflow still fills the available rail height. Its RF transitions step clips
at both review sizes on Linux. Check all twelve steps after revising its copy
and compact layout.

## Tables and filters

Use the common cells, column measurement and search control wherever the
same interaction recurs. Today’s Workflow has a search field above its
assignment tables. The RF browsers share a tinted filter band directly beneath the headings.
Each control fills its column with a 4-unit inset on each side and 5 above
and below at the design scale. The band extends across unfiltered columns.
FilteredTable owns header/filter alignment, column widths, full-row
selection and clipped-value tooltips. The step scrolls the whole table
horizontally. Results scroll vertically beneath the filters. The plugin
supplies the rows, filter choices and identity of the open item. Review the
composite on Transitions Library against its frame before using it on Connector.

## Initial acceptance

Compare every Workflow step and its tabs before and after extraction, with
matching data, window sizes, themes and focus. Include the part picker,
workbook data dialog, messages, units palette and a highlighted finding.
Inspect differences at their original resolution. Keep the one-time captures
outside the repository. Existing behavioral and package-loader tests remain
the regular checks. [Family UI guide](../../docs/plugin-ui.md)
