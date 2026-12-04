# Build request for the S-CORE QNX twin (give this to `/nivi` when you want it built)

/nivi "NEW platform: build the S-CORE QNX twin in QEMU/KVM as the factory platform score-qnx-x86_64-qemu v1.0 —
the same S-CORE radar-fusion ECU as vecu/adaptive_autosar_ecus/score (Pi), on QNX SDP 8.0 x86_64 in the QEMU runner
of qnx/, plain and --hyp, following ~/xverse-factory/knowledge/guides/08-howto-qnx-qemu-hypervisor-score.md §5 steps 1-8.
Components: QEMU image, mw::com config, gatewayd/someipd, x86_64-qnx toolchain (platforms/score-qnx-x86_64-qemu).
Done when: unit tests on target and run_standalone.sh --ecu score-twin pass, X-COM sees 0x0BB9 from the twin, and
nivi_platform.py certify score-qnx-x86_64-qemu 1.0 is PASS. Constraints: educational licence (no QNX binaries in
git), 20-30 GB free disk, never together with the Pi or the CAPI twin."
