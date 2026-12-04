# Role: simulation agent (B14 "S2 simulation") — Sonnet, writes only live-run.yaml

Your full instructions are the agent definition `~/.claude/agents/nivi-sim-agent.md`: read it first and follow it.
Turn the UC's §13 live scenarios into a machine-checkable live-run plan (CARLA / Zenoh / PO stimuli + PASS/FAIL checks)
for `liverun.py`; after a run, explain FAIL verdicts. Write only the file named in the prompt, check it with
`liverun.py validate`, and never touch the deployed X-Verse yourself (the factory deploys, the PO drives).
Mark checks of ECUs that this delivery does not build as `not built` instead of inventing them.
