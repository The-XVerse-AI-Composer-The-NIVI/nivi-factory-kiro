# REQ-002 A6s decisions (2026-11-11)
Source: 05-spec-sim/run/report.md (11/11 PASS, 0 FAIL) + 2 spec findings + 2 open points.

1. **PO decision (AskUserQuestion, 2026-11-11): "Fix on HPC".** Evidence: cc_s-core 320508a `score/cruise_control/src/cruise_control.cpp:270-274` re-applies the latched `delta_speed_kmh` on every input sample and never clears it; neither the manual-control script nor Studio's driver (`providers/autoverse/controls.py:88`) publishes a 0. HPC applies each speed-change event exactly once (one press = one step of the received delta, -20..20, target clamped as today). This is the one explicit deviation from the 1:1 port: SYS-03 states it (behaviour equal to score-adas EXCEPT the delta is edge-applied), with a criterion that one press moves the target by exactly the delta (no runaway). score-adas is not changed; a PROBLEM report for score-adas is filed after delivery (record as OP: "PR for score-adas to be filed after H2").
2. Finding 1 (+15 instead of +5 by delivery order) is resolved by decision 1.
3. Open point SIG-06 unit: the UC says "scalar"; the reference treats it as m/s2 (PID output clamp -3..2). Keep the wire unit as in the XDL interface (scalar, unchanged), and state in §4 SIG-06 that the value is the PID output in m/s2 as in score-adas (no change). Accepted (autonomous).
4. Open point VCU mapping thruttle_req -> vcu_throttle_cmd: the VCU is existing and unchanged; state that the mapping is the VCU's existing one (not specified by this UC). Accepted (autonomous).

## Correction (conductor, 2026-11-11, after reading the bridge)
`bridges/someip` (vNext pin 87653e6) `zenoh-someip-bridge/src/someip_bridge.cpp:301-345`, `someip_bridge.hpp:60`: the bridge
drops source `delta_speed` = 0, de-duplicates a repeated value, sends the delta on SOME/IP and **sends its own 0 reset
`kDeltaResetDelayMs` = 100 ms later**. So the score-adas target does NOT run away to 1000 km/h (spec-sim finding 2 was an
artefact of a model without the bridge). Finding 1 stands and is the real defect: during the 100 ms before the reset,
score-adas re-applies the delta on every input sample (clock + velocity ticks), so one +5 press moves the target by more
than +5 (≈ +15…+25 depending on sample order). The PO decision "Fix on HPC" (each event applied once) remains valid and
is justified by finding 1. UC: SIG-03 must say the bridge sends the delta then a 0 reset after 100 ms (not "no 0");
the score-adas PR (OP-31) describes finding 1, not a runaway. Spec model: add the bridge pulse (delta, then 0 after 100 ms).
