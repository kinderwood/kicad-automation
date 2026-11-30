# Experimental RF library fixtures

On a four-layer board, RF-L2 exits on physical layer 2 and RF-L3 on layer 3,
counted from the top. Both use the `Example:GPPO_B012_L13_01_EXPERIMENTAL`
footprint from vendor drawing OL-B012-L1X-01 revision B. Either transition serves the CLOCK and DATA nets.

The plated center pin carries the signal. Eleven stacks of ground microvias
sit in the footprint’s solid-connected ground pad at a radius of 43.75 mil,
from 30° through 330°. Each stack spans all three layer pairs, with a 5 mil
drill and 10 mil pad marked copper plated shut. Each fixture has an antipad
on every layer and extra signal copper on the exit layer. The exit trace and
its clearance corridor end at the ground ring, where board routing begins.

Expect one Designer warning. The footprint’s 23 mil land around the 15 mil
drilled hole leaves a 4 mil annular ring, below the 5 mil mechanical-drill
limit. The microvias meet their 2.5 mil ring limit.

Regenerate these files with the [worked example’s fixture generator](../../README.md#current-automated-run).
The native contract tests load both files into Workflow and check the saved
board geometry. These fixtures are for testing and have no RF or manufacturing
qualification.
