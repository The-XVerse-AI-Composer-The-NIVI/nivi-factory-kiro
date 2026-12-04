VERDICT: GO  (0 major, 3 minor)

Basis: SWR-53 (TRS xverse-studio 0.2) leaves SYS-11 wording and its §13 criteria (SYS-T-07: cruiseStatusMaxMs <= 300 ms, bridgeP95Ms <= 60 ms, enrolled digest) unchanged. It changes how the hpc card delivers SOME/IP to Zenoh (a second instance of the existing bridge image), not what the vehicle does. It adds no signal, route, system test, timing or diagnostic of another team. SIG-06/07 and IF-04 are only referenced. Lint on the TRS: warnings only (INC-06 "and"). Rows §2 0.2 and §9 SWR-53 (STU-UT-23, STU-ITC-21) are present.

Facts vs hpc: vsomeip-hpc.json (vecu/s-core/cc_s-core/deployment/hpc) has unicast 172.31.42.20, routing someipd, SD 224.244.224.245:30490 udp, service 0x0BB8/1 port 31000. This matches SWR-14. 172.31.42.1 is the host side of xverse-someip (PR-007, different node from .20, no clash). Linux cards unchanged. Testable by mocked docker (T, SWE.4/5).

| # | Severity | Ref | Finding | Proposed fix |
|---|---|---|---|---|
| 1 | Minor | UC SYS-21 (l.539), §7 step 2 (l.795) | SYS-21 conflict check names "a bridge-e2e other than its own instance (172.31.42.2)"; the new host-network `hpc-someip-bridge` is a second bridge-image instance at 172.31.42.1. Risk of self-refusal if the check goes by image. | Builder/test writer: exclude `hpc-someip-bridge` in the SYS-21 check, or add a test. Optional UC wording at next UC revision. |
| 2 | Minor | UC §7 l.795, §11 l.91 | UC still says the card starts `bridge-e2e`; it does not say that on the hpc card the SOME/IP side is `hpc-someip-bridge`. Whether the Zenoh bridge-e2e instance (.2) also stays is not stated in SWR-53. | Say in the CR or at next UC revision that bridge-e2e at .2 stays for Zenoh/CARLA signals. |
| 3 | Minor | SWR-53 | One "shall" with a long refusal list (INC-06 warning); the digest refusal duplicates SYS-21. | Accept; split only if the writer wants. |
