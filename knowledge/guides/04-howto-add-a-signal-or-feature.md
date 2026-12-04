# How to add a new signal or feature across X-Verse

> Agent playbook (hand-written, 2026-10-28).

1. **Find existing coverage:** `xverse-kb q "<signal meaning>"` and `xverse-kb grep '<candidate/key>'`; check the
   Zenoh topic catalog. Reuse before adding.
2. **Define the contract:** key name, text format (`"12.5"`, `"true"`), unit, range, rate, producer, consumers.
3. **Producer side:** CARLA-derived signals are published by the virtual vehicle (`bridges/carla/examples`); VCU-owned
   logic lives in `vecu/vcu_zenoh/src` (`SIGNAL_CONFIG` in `vcu_controller.py`); ADAS logic in its ECU.
4. **Transport side:** add bridge routes for every non-Zenoh consumer/producer (SOME/IP `mapping.json`, CAN profile).
5. **Consumers:** cluster (AAOS app), CARLA application (virtual vehicle subscribers), diagnostics (SOVD console) as needed.
6. **Safety/plausibility:** decide default/invalid values (e.g. radar `-1.0` = no detection) and timeouts.
7. **Verify** stand-alone, then full stack; extend `aspice/tools/e2e_check.py`; update READMEs; `xverse-kb refresh`.

Feature work that spans several ECUs (e.g. a new ADAS function) = several ECU changes + one contract. Write the contract
first (spec), then implement each ECU independently against it — the X-COM layer is what makes that possible.
