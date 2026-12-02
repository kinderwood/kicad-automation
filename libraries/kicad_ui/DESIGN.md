# Shared UI design

Workflow is the native reference for the shell. It supplies the toolbar
spacing and button states, the selection highlight and separate icon gutter,
the blue checklist, the focus outline, and window sizing against the current
display. Operating-system colours, font measurements and KiCad artwork come
from the running installation.

## Guidance box height

With `guidance_sizes`, the shell measures complete steps at the current rail
width and font size, reserves the tallest height below the step list and
leaves spare space beneath it. It recomputes when rail width, DPI or system
appearance changes. The measurement sets the box size within the window's
existing layout budget. Without guidance measurements, the About box uses
the available rail height. [Family sizing and review rules](../../docs/plugin-ui.md#size-the-stepped-shell-and-browsing-tables)

## Tabbed editors and previews

Use native notebook tabs with the shell’s `TAB_INSET`. Workflow’s Define RF
gangs step is the reference for a tabbed editor beside a persistent preview.
The family guide covers titled view groups and the read-only cells used for
calculated values beside inputs. [Family interaction rules](../../docs/plugin-ui.md#make-the-interaction-familiar)

For a page whose notebook or grid owns scrolling, use a fixed page host so the
child receives the available client area on first open and after navigation.
Use the shared dimension field for a numeric length and its independent unit selector.

Checklist rows can include a second line for a measurement or limit.
Both lines select the same finding. Reserve the extra row when sizing the blue box.

## Tables and filters

Use the common cells, bounded grid sizing and search control for assignment
tables. `FilteredTable` is the shared browser used by RF Transitions Library
and Connector. Its tinted filter band runs under all headings, including
unfiltered columns. Controls fill their column with an inset of 4
device-independent units on each side and 5 above and below.

The enclosing viewport scrolls headings, filters and results together
horizontally. The result list scrolls vertically beneath the filters. Filtering
refits the list and updates the viewport's scroll range while keeping column
widths stable. The current open item uses full-row bold text. Selection uses
the native highlight and can identify a different row.

## Initial extraction acceptance

The shared shell’s first acceptance criterion was pixel-identical Workflow
screens before and after extraction, with matching data, window size, theme
and focus. Coverage included all steps and tabs, dialogs, Messages, the units
palette and a highlighted finding. This comparison was specific to extraction.
Subsequent changes use the family’s native visual review procedure and the
regular behavior and packaging tests.
