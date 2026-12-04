# Platform knowledge (v0.22)

What the factory has learnt about a platform or stack (for example `qnx-score`: Eclipse S-CORE on QNX 8.0 with the QNX
Hypervisor in a QEMU twin), stored here so every machine gets the same result. The factory writes it (harvest step,
approved by the PO at H2); crews get it through the ECU catalogue (`references` / `gotchas`).

One folder per platform:

| File | Content |
|---|---|
| `README.md` | what the platform is, the build and run recipe in short steps, and the machine paths it needs (`config.yaml machine:`) |
| `templates/` | small working files to copy (configs, launcher and image scripts, Bazel settings); no vendor binaries |
| `traps.md` | one line per known trap: symptom, cause, fix, and where the fix lives |
| `SOURCES.md` | where each piece was learnt (public upstream, a request's evidence), so it can be re-checked |

Rules: pointer-first and short (A/B 2026-11-11: copied working code beats prose); no machine paths; no QNX or other
vendor binaries, images or licence files; every item verified by a request's evidence before it is kept.
