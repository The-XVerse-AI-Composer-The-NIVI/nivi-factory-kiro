# Using the X-Verse knowledge base (for agents)

The KB lives in `~/xverse-kb` (OKF files in `kb/`, ChromaDB collection `xverse` in `chroma/`).

```bash
xverse-kb q "how does the radar distance reach the QNX ECU"          # semantic search
xverse-kb q "ctl.sh up network" --source autoverse-code -k 5         # only code
xverse-kb q "add ECU" --source xverse-guide                          # only these guides
xverse-kb q "lights" --tag zenoh-can-bridge                           # by component tag
xverse-kb grep 'near_obstacle_level'                                  # exact text
xverse-kb stats                                                       # status
xverse-kb refresh                                                     # rebuild after code/doc changes
```

| Source key | What it holds |
|---|---|
| `xverse-guide` | these hand-written guides (start here) |
| `xverse-catalog` | generated: Zenoh topics, SOME/IP mappings, CAN mappings, launcher steps, component index |
| `autoverse-doc` | every README/playbook/proposal in autoverse and its component repos |
| `autoverse-code` | code + configs, one file each, with component/layer/Zenoh keys in the header |
| `autoverse-repo` | one card per component repo: remote, branch, recent commits, layout |
| `xverse-slides` | SDx/SDV Hub decks (X-Verse vision, ECUs, radar use case) + an AAOS deep-dive deck |

Tags on every file: component (e.g. `zenoh-someip-bridge`, `adaptive-autosar-radar-fusion`) and layer
(`x-com`, `vecu`, `ecu`, `simulation`, `diagnostics`, `launcher`, `process`, `tooling`, `docs`).
Always open the full source file (`path:` in the OKF header) before changing anything, and cite it.

## CARLA sources

- `carla-docs`: carla.readthedocs.io; titles `CARLA 0.9.15: …` (the version X-Verse runs: Python API, sensors
  reference, sensors, synchrony) and `CARLA 0.9.16: …` (all other pages, latest).
- `carla-repo`: carla-simulator/carla at tag 0.9.15 (PythonAPI examples, agents, util, co-simulation, CHANGELOG) +
  `_repo` card with releases. `carla-site`: carla.org news/releases. `carla-pypi`: package versions/wheels.
- X-Verse wiring questions: `--source xverse-guide` first (guide 07), then CARLA API detail with `--source carla-docs`.

