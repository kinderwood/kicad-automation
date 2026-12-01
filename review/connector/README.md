# Connector review

Captured in the running RF Transition Designer on KiCad 10.0.8, Linux/GTK.

![Connector selection with validated default pinout](light/connector.png)

| Native view | Light | Dark |
|---|---|---|
| Before choosing a footprint | [View](light/unchosen.png) | [View](dark/unchosen.png) |
| Connector selection | [View](light/connector.png) | [View](dark/connector.png) |
| Default Pinout | [View](light/pinout.png) | [View](dark/pinout.png) |
| Back mount on Layers (interim JSON editor) | [View](light/back.png) | [View](dark/back.png) |
| Missing signal pad | [View](light/missing.png) | [View](dark/missing.png) |
| After clicking the finding | [View](light/pinout-finding.png) | [View](dark/pinout-finding.png) |
| Corrected signal pad | [View](light/corrected.png) | [View](dark/corrected.png) |
| 980 × 640 | [View](light/reduced.png) | [View](dark/reduced.png) |
| Filtered table with the chosen footprint hidden | [View](light/filtered.png) | [View](dark/filtered.png) |

The example B014 footprint uses signal pad `S`. Choosing it leaves the existing assignment at `1` and disables Save. Clicking the finding opens Pinout. Selecting `S` clears the finding.

[Connector design](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=399-490) · [Pinout design](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=399-728) · [Missing pad design](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=529-200)
