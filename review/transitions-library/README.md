# Transitions Library review

Running RF Designer in KiCad 10.0.8’s Linux wx runtime. **GPPO-TH-4L-L3**
is open in the view below. The blue row, **GPPO-TH-4L-L2**, is selected for
Open or Duplicate. [Approved frame](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=529-445)

![Running Transitions Library with a different row selected](light/selected.png)

| Native view | Light | Dark |
|---|---|---|
| Startup | [View](light/startup.png) | [View](dark/startup.png) |
| File open, selection empty | [View](light/browse.png) | [View](dark/browse.png) |
| Open and selected rows differ | [View](light/selected.png) | [View](dark/selected.png) |
| Filter removes the selection | [View](light/filtered.png) | [View](dark/filtered.png) |
| 980 × 640, left columns | [View](light/reduced.png) | [View](dark/reduced.png) |
| 980 × 640, scrolled right | [View](light/reduced-right.png) | [View](dark/reduced-right.png) |
| Library folder | [View](light/folder.png) | [View](dark/folder.png) |
| Wrapped folder path | [View](light/folder-wrapped.png) | [View](dark/folder-wrapped.png) |
| New | [View](light/new.png) | [View](dark/new.png) |
| Duplicate | [View](light/duplicate.png) | [View](dark/duplicate.png) |
| Replace on save | [View](light/replace.png) | [View](dark/replace.png) |
| Connector to Interposer shell reference | [View](light/workflow.png) | [View](dark/workflow.png) |

RF reserves one height for the tallest step’s guidance. Compare the previous and
current rails at [1280 × 800](checklist-1280.png) and [980 × 640](checklist-980.png).
Workflow still fills the available rail height. Native rows use the system’s
single-line height. The library sorts by transition name.
[RF visual Spec](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=398-382)
