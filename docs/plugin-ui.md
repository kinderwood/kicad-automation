# Plugin UI design

Each step should reduce the user's mental load. Start with the job the user came to do, the decisions already made upstream, and what they need to do next. A field, readout, drawing or sentence earns its place if it helps the user identify the right item, act, verify the result or recover from a problem on this screen. Remove text that merely narrates a button or explains a later step.

## Choose the shape of the tool

Use a single sheet for a task that can be completed in one place. Tabs can group related settings on that sheet. Use the stepped shell when the work has distinct tasks in sequence. Give each step one task and use tabs within it to avoid a wall of settings. The BGA footprint wizard uses KiCad’s supplied wizard UI.

The blue About box is useful on a single sheet when there is guidance to give or a finding to resolve. Keep a simple sheet simple when its controls already tell the whole story.

## Make the interaction familiar

- Give columns distinct purposes such as picking, editing and viewing. Within each, read top to bottom. Put previews where they inform the work. Show a value once.
- Keep controls, actions and status areas in place as state changes. Reserve space for error markers. Buttons retain their labels and behavior. Window actions go in the toolbar and task actions beside the task.
- Make editable cells recognizable before the first click. Use a visible entry affordance, distinct readouts and the system selection highlight. Open a picker with one click, Space or Enter. Dismissing it preserves the previous value. Commit a complete edit once and show clipped values on hover.
- Follow KiCad’s native controls, icons and interaction conventions. Use theme-aware colours with consistent meanings in light and dark. Keep each input’s unit beside its value and accept a typed unit suffix. Preserve precision when switching readout units.
- Use the designer’s terms. State the condition and action briefly. Keep diagnostic records in Messages.

## Size the stepped shell and browsing tables

Start full-shell plugins at 1280 × 800, capped at 95% of the display work area's width and 92% of its height. Keep the toolbar and step list in place as the content pane resizes.

Measure each browsing column from its heading, filter and values in the system font. Bound widths by column purpose. Extra window width can remain beside a compact table. Keep headings, filters and cells aligned during resizing and horizontal scrolling. Show clipped values on hover.

Use native single-line row heights. Initially fit the results up to 12 rows or about a third of the display work area's height, whichever is smaller. Reserve one row when empty. In shorter windows, scroll the results beneath the headings and filters. Carry alternating shading, cell borders and the selection highlight consistently across each row.

## Guide the user to a fix

In the stepped shell, each step has one status icon. Its blue box holds a short description and one checklist line per concern. Green check means complete, red X means invalid or required now, yellow exclamation means outstanding for the final result while work can continue, and grey dash means optional.

Mark an invalid setting in place and preserve the entered value. Validation preserves the current tab, focus and scroll position. Clicking a checklist finding opens the relevant tab, scrolls smoothly when needed and briefly outlines the control. Recheck after the edit. Where the fix belongs upstream, identify the affected input and the limit it violates so the user can take it back to its owner.

A finding can block Save or Apply while remaining visible on the sheet. Ask for confirmation when the user must decide whether to proceed, such as replacing a different saved transition. The general presentation of failures during an operation is still open.

## Develop and verify the design

Use KiCad exemplars, shared Figma Foundations and Components, and realistic sample data. Explore meaningful alternatives on a Proposal page. Draw the tabs, dialogs and invalid states beside the step they belong to. Include enough context to judge what happens to the user’s work when a choice changes.

Promote approved layouts, grouping, wording and states to Spec. Keep the Spec and shipped UI in sync. Compare the actual native screen with the frame and exercise the interaction in KiCad. Keep durable behavior in the repo, brief visual annotations beside the screen, and chronology in Git.

## Plan for a shared stepped shell

1. Capture the running Connector to Interposer Workflow at its default and reduced sizes in both themes. Include a selected step, an invalid setting and its checklist target. These screens and their existing native tests are the baseline for extraction.
2. Extract Workflow's palette, icon loading, toolbar buttons, step list, checklist, focus outline and page sizing into one wxPython source package. Make Workflow its first caller. The shell accepts page windows, actions, step states and finding targets from the tool. Keep workbook, board and RF logic with their respective plugins. Allow a tool-specific panel above the step list for the RF transition name and file state.
3. Bundle the same shared source privately into each participating PCM archive. Support the source-checkout development path and direct installation, and exercise each installed plugin alone and both together. The BGA wizard continues to use the KiCad wizard UI.
4. Use the RF Transitions Library to prove the shell works in a second plugin. Give the implementer the exact RF frame and the corresponding native Workflow capture. Compare the running screen at matching size and state before extending the shell to Connector. For a discrepancy in a frame, record the specific issue and resolve it before introducing a new control or graphic.

For visual review, inspect the toolbar treatment, sidebar and status hierarchy,
page boundaries and backgrounds, control placement, and what moves or scrolls
when the window shrinks. Use comparable sample data. The reviewer should open
the frame and the native capture together. Interaction tests cover selection,
validation, focus and persistence.
