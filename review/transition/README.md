# Transition review

Native RF Transition Designer on KiCad 10.0.8, Linux/GTK. The four tab captures use the same front-mounted PTH connector, four physical copper layers and an L3 exit. Each window is 1280 × 800 unless marked otherwise.

![Ground vias tab with the exit layer in plan view and a flat cross-section](light/ground-vias.png)

| Tab | Light | Dark | Figma |
| --- | --- | --- | --- |
| Signal vias | [View](light/signal-vias.png) | [View](dark/signal-vias.png) | [Reference](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=571-1902) |
| Ground vias | [View](light/ground-vias.png) | [View](dark/ground-vias.png) | [Reference](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=571-2133) |
| Signal exit | [View](light/signal-exit.png) | [View](dark/signal-exit.png) | [Reference](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=571-2406) |
| Layers | [View](light/layers.png) | [View](dark/layers.png) | [Reference](https://www.figma.com/design/0AlFgdUMXXgdWwcJDLmx7l?node-id=571-2656) |

| Additional state | Light | Dark |
| --- | --- | --- |
| Signal exit at startup size, rear-mounted PTH | [View](light/signal-exit-default.png) | [View](dark/signal-exit-default.png) |
| Ten layers at startup size, L10 ground ring | [View](light/ten-layer-default.png) | [View](dark/ten-layer-default.png) |
| PTH in Realistic mode | [View](light/realistic.png) | [View](dark/realistic.png) |
| Ground microvia with a 2 mil annulus, Save enabled | [View](light/warning.png) | [View](dark/warning.png) |
| Overlapping through vias intrude on the exit, Save disabled | [View](light/invalid.png) | [View](dark/invalid.png) |
| Through ground vias in Realistic mode | [View](light/through-ring.png) | [View](dark/through-ring.png) |
| Back-mounted SMD in Flat mode | [View](light/back-smd-flat.png) | [View](dark/back-smd-flat.png) |
| Back-mounted SMD in Realistic mode | [View](light/back-smd.png) | [View](dark/back-smd.png) |
| L1 beyond the back-mounted SMD ground disc | [View](light/below-disc.png) | [View](dark/below-disc.png) |
| 30-layer board at 980 × 640 | [View](light/compact.png) | [View](dark/compact.png) |
