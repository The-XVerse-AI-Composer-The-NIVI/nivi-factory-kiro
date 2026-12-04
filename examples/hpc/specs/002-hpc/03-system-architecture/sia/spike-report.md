# SIA spike report REQ-002 (hpc) — 2026-11-15T03:32:36+00:00

**interfaces proven: 0 of 22 hops fully measured; fields 0 measured, 135 assumed, 0 contradicted (live, 2026-11-15T03:32:35+00:00)**

Map: `<tryout>/hpc/specs/002-hpc/03-system-architecture/sia/integration-map.md` · contract: `<tryout>/hpc/specs/002-hpc/03-system-architecture/sia/verified-contract.yaml` · acceptance: `<tryout>/hpc/specs/002-hpc/03-system-architecture/sia/acceptance.yaml`

## Findings (contradicted = the contract or the system is wrong: a SYS.3 finding)

none

## Assumed (not measured: each one on a route is a readiness finding at A7)

- H-SIG-01-hpc-1 `key`: no sample in the window
- H-SIG-01-hpc-1 `type`: not probed
- H-SIG-01-hpc-1 `cycle`: not probed
- H-SIG-01-hpc-2 `service`: not probed
- H-SIG-01-hpc-2 `instance`: not probed
- H-SIG-01-hpc-2 `major`: not probed
- H-SIG-01-hpc-2 `eventgroup`: not probed
- H-SIG-01-hpc-2 `event`: no event 0x7724 in 0 records
- H-SIG-01-hpc-2 `type`: not probed
- H-SIG-01-hpc-2 `offerer`: not probed
- H-SIG-01-hpc-2 `subscriber`: not probed
- H-SIG-01-hpc-2 `offer`: no capture
- H-SIG-01-hpc-2 `subscription`: no SUBSCRIBE_ACK for 0x7724 in the window (cyclic SD; a subscription made before the capture is not repeated)
- H-SIG-02-hpc-1 `key`: no sample in the window
- H-SIG-02-hpc-1 `type`: not probed
- H-SIG-02-hpc-1 `range`: not probed
- H-SIG-02-hpc-1 `cycle`: not probed
- H-SIG-02-hpc-2 `service`: not probed
- H-SIG-02-hpc-2 `instance`: not probed
- H-SIG-02-hpc-2 `major`: not probed
- H-SIG-02-hpc-2 `eventgroup`: not probed
- H-SIG-02-hpc-2 `event`: no event 0x7725 in 0 records
- H-SIG-02-hpc-2 `type`: not probed
- H-SIG-02-hpc-2 `offerer`: not probed
- H-SIG-02-hpc-2 `subscriber`: not probed
- H-SIG-02-hpc-2 `offer`: no capture
- H-SIG-02-hpc-2 `subscription`: no SUBSCRIBE_ACK for 0x7725 in the window (cyclic SD; a subscription made before the capture is not repeated)
- H-SIG-02-vcu-1 `key`: no sample in the window
- H-SIG-02-vcu-1 `type`: not probed
- H-SIG-02-vcu-1 `range`: not probed
- H-SIG-02-vcu-1 `cycle`: not probed
- H-SIG-02-aaos-cluster-1 `key`: no sample in the window
- H-SIG-02-aaos-cluster-1 `type`: not probed
- H-SIG-02-aaos-cluster-1 `range`: not probed
- H-SIG-02-aaos-cluster-1 `cycle`: not probed
- H-SIG-03-hpc-1 `key`: no sample in the window
- H-SIG-03-hpc-1 `type`: not probed
- H-SIG-03-hpc-1 `range`: not probed
- H-SIG-03-hpc-1 `cycle`: not probed
- H-SIG-03-hpc-2 `service`: not probed
- H-SIG-03-hpc-2 `instance`: not probed
- H-SIG-03-hpc-2 `major`: not probed
- H-SIG-03-hpc-2 `eventgroup`: not probed
- H-SIG-03-hpc-2 `event`: no event 0x7726 in 0 records
- H-SIG-03-hpc-2 `type`: not probed
- H-SIG-03-hpc-2 `offerer`: not probed
- H-SIG-03-hpc-2 `subscriber`: not probed
- H-SIG-03-hpc-2 `offer`: no capture
- H-SIG-03-hpc-2 `subscription`: no SUBSCRIBE_ACK for 0x7726 in the window (cyclic SD; a subscription made before the capture is not repeated)
- H-SIG-04-hpc-1 `key`: no sample in the window
- H-SIG-04-hpc-1 `type`: not probed
- H-SIG-04-hpc-1 `range`: not probed
- H-SIG-04-hpc-1 `cycle`: not probed
- H-SIG-04-hpc-2 `service`: not probed
- H-SIG-04-hpc-2 `instance`: not probed
- H-SIG-04-hpc-2 `major`: not probed
- H-SIG-04-hpc-2 `eventgroup`: not probed
- H-SIG-04-hpc-2 `event`: no event 0x7727 in 0 records
- H-SIG-04-hpc-2 `type`: not probed
- H-SIG-04-hpc-2 `offerer`: not probed

## Boundary desk (0 questions, 0 open)

none

## Limits

- ECUs without a bench copy (stand-in from the contract or live read-only): aaos-cluster, carla-sim, vcu, xverse-studio
