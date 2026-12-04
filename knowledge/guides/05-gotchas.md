# X-Verse gotchas (things that silently break)

> Condensed from `ZENOH_SOMEIP_SCORE_MEMORY.md` §11 (read it for the details and history) and component READMEs.

1. **Silent drops are the default failure mode** on SOME/IP: wrong major, wrong eventgroup, wrong payload encoding give no
   error. Check OFFER/SUBSCRIBE majors in both logs first.
2. vsomeip parses `service`/`instance` as **decimal** unless `0x`-prefixed: write `"0x1234"` or `"4660"`.
3. The vsomeip fork only accepts the plain `"unreliable": 30500` form for ports; object form gives `ILLEGAL_PORT`.
4. Per-route `"major"` in `mapping.json` (default 0); S-CORE outputs (0x0BB8) need `"major": 1`. Change routes, not C++.
5. vsomeip starts SD only with an explicit multicast route: `ip route replace 224.0.0.1/32 dev eth0` in each container.
6. CAPI (Adaptive AUTOSAR) wire event IDs = ARXML EVENT-ID + 0x8000; floats big-endian.
7. CAPI boot race: wait for `<runtime>/<id>/ipc/emd` before querying state management.
8. Zenoh consumers parse **text**; numeric `zenoh_type` from a bridge breaks them silently.
9. `adas/cruise_control/thruttle_req` is spelled wrong on purpose (historical) — keep it.
10. Only one radar ECU may offer 0x0BB9; the board slot 172.31.42.22 is shared by RPi4 and Qualcomm (one at a time).
11. The bridge reaches Zenoh at `tcp/172.31.42.1:7447`; the router must listen on all interfaces (launcher's does).
12. `docker start` keeps old container settings; use `compose up -d` / recreate when networks change.
13. `docker logs | grep -q` under `pipefail` fails randomly (SIGPIPE); use `grep -c`.
14. `run_autoverse.py` has CRLF line endings; Python rewrite turns the whole file into a diff — edit in place.
15. Container log clocks are ~1 h behind the host; compare times within one container.
16. Diagnostic campaigns (openDuT) and the interactive supervisor share ports (7447, CARLA 2000/2100): run one at a time.
17. Raspberry Pi needs the official 5.1 V / 3 A supply (PC USB → ~60 % frame loss).

- Factory process lessons (baseline delta, circles, heavy test slot, PO answers): see `10-factory-lessons.md`.
- QNX stacks (S-CORE/CAPI on QNX, twin, hypervisor, Pi; build, packaging, runtime): see `11-qnx-stacks-build-run.md`.
- SOME/IP across stacks: `12-someip-across-stacks.md`; S-CORE on Linux: `13-score-on-linux.md`; build hygiene: `14-build-hygiene.md`.
