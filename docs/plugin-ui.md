# Plugin UI design

Each step should reduce the user's mental load. Start with the job the user came to do, the decisions already made upstream, and what they need to do next. A field, readout, drawing or sentence earns its place if it helps the user identify the right item, act, verify the result or recover from a problem on this screen. Remove text that merely narrates a button or explains a later step.

## Choose the shape of the tool

Use a single sheet for a task that can be completed in one place. Tabs can group related settings on that sheet. Use the stepped shell when the work has distinct tasks in sequence. Give each step one task and use tabs within it to avoid a wall of settings. The BGA footprint wizard uses KiCad’s supplied wizard UI.

The blue About box is useful on a single sheet when there is guidance to give or a finding to resolve. Keep a simple sheet simple when its controls already tell the whole story.

## Make the interaction familiar

- Give columns distinct purposes such as picking, editing and viewing. Within each, read top to bottom. Put previews where they inform the work. Show a value once.
- Keep controls, actions and status areas in place as state changes. Preserve field rows, columns and reading order when the window resizes. Let fields and previews use the extra space. Reserve space for error markers. Buttons retain their labels and behavior. Window actions go in the toolbar and task actions beside the task.
- Make editable cells recognizable before the first click. Use a visible entry affordance, distinct readouts and the system selection highlight. Open a picker with one click, Space or Enter. Dismissing it preserves the previous value. Commit a complete edit once and show clipped values on hover.
- When tabs edit geometry beside a persistent preview, give the editor and preview their own labeled native static boxes. When the preview contains multiple independently controlled views, group each view inside its own titled border within the preview box. Keep the drawing and its view controls together, as in Workflow’s Define RF gangs step. Use an 8 px inset in each group and an 8 px gap between them.
- For a calculated value beside editable fields, use Workflow’s flat, theme-grey read-only cell with regular-weight text. Keep the label outside the cell and the unit with the value. [Workflow read-only cell](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=283-168)
- Follow KiCad’s native controls, icons and interaction conventions. Use theme-aware colours with consistent meanings in light and dark. Keep each input’s unit beside its value and accept a typed unit suffix. Preserve precision when switching readout units.
- Use the designer’s terms. State the condition and action briefly. Keep diagnostic records in Messages.

## Size the stepped shell and browsing tables

Start full-shell plugins at 1280 × 800, capped at 95% of the display work area's
width and 92% of its height. The minimum is 980 × 640, with each dimension
bounded by the capped opening size. Keep the toolbar and step list in place
as the content pane resizes. Use native notebook tabs with the shared edge
inset.

Measure each browsing column from its heading, filter and values in the system font. Bound widths by column purpose. Extra window width can remain beside a compact table. Keep headings, filters and cells aligned during resizing and horizontal scrolling. Show clipped values on hover.

Fit the visible results after filtering, up to 12 native single-line rows or
about a third of the display work area's height, whichever is smaller. Reserve
one row when empty. Longer lists scroll beneath the headings and filters.
Carry alternating shading, cell borders and the selection highlight across
each row.

## Guide the user to a fix

In the stepped shell, each step has one status icon. Its blue box holds a short description and one checklist line per concern. Green check means complete, red X means invalid or required now, yellow exclamation means outstanding for the final result while work can continue, and grey dash means optional.

Reserve space for the tallest step's guidance so the box stays still when
switching steps. Verify the complete title, description and checklist at the
opening and minimum sizes. Resolve overflow within that window budget.

Mark an invalid setting in place and preserve the entered value. Validation preserves the current tab, focus and scroll position. Clicking a checklist finding opens the relevant tab, scrolls smoothly when needed and briefly outlines the control. Recheck after the edit. Where the fix belongs upstream, identify the affected input and the limit it violates so the user can take it back to its owner.

A finding can block Save or Apply while remaining visible on the sheet. Ask for confirmation when the user must decide whether to proceed, such as replacing a different saved transition. The general presentation of failures during an operation is still open.

## Develop and verify the design

Use KiCad exemplars, shared Figma Foundations and Components, and realistic sample data. Explore meaningful alternatives on a Proposal page. Draw the tabs, dialogs and invalid states beside the step they belong to. Include enough context to judge what happens to the user’s work when a choice changes.

Promote approved layouts, grouping, wording and states to Spec. Keep the Spec and shipped UI in sync. Compare the actual native screen with the frame and exercise the interaction in KiCad. Keep durable behavior in the repo, brief visual annotations beside the screen, and chronology in Git.

Give the developer a task, the tool’s DESIGN.md, direct links to the applicable
Spec frames and states, this guide, and the shared library docs for shell work.
Open the frames before implementing. Record any newly agreed visual decision
in Spec and behavior in the tool’s DESIGN.md before relying on it in a prompt.
If the sources disagree, surface the specific difference for a decision.

The reviewer opens those same frames and compares them side by side with
native captures of the implemented screen at the same size and state. Compare
shared controls with the running Workflow as well. Exercise selection, errors
and resizing where applicable. Bring visible differences back for review before
reusing the screen on another step.

## Shared stepped shell

Use the [shared wxPython library](../libraries/kicad_ui/README.md) for full-shell
plugins. Connector to Interposer Workflow and GPPO RF Transition Designer use
the same shell.
