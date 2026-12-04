---
name: spec-writing
description: How to write NIVI Factory requirements at system level (UC, SYS.2/SYS.3) and software level (TRS, SWE.1) — classification, allocation to ECU and team, block format, EARS wording, thin system level, signals and IDs. Replaces reading the constitution and design §14/§17 for the UC writer, the system architect, the TRS writer and the SW architect.
sources: constitution v1.4 §2–§3, design §14 (UC structure), §17.2–17.3 (block format, TRS), §21.6 (thin system level), nivi-uc.md. Checked 2026-11-09.
---

# Writing requirements (NIVI Factory skill, v0.13)

These rules are binding (they are the constitution's §2–§3 in working form). The scripts check most of them:
`uc_tools.py lint` (format, EARS, vague words) and `uc_tools.py check` (allocation, IDs, caps, collisions).

## 1. Classify: who does what (v0.19.23)
| Requirement | Written by | Attributes |
|---|---|---|
| System requirement (SYS, UC) | UC writer (the OEM part) | **ECU** only: the ECU it runs on, an ID from UC §3; X-COM is `xcom-gateway`. No team, layer or domain. |
| Software requirement (SWR, TRS) | SW architect + TRS writer (the supplier) | **ECU**, **Component** (the part of the ECU's software, from the SWE.2 architecture) and **Responsible team**: exactly one team of that ECU's stack (UC §11.3): app team `sw-app-…` (design §1.1) or platform team S-CORE `SCORE-COM/PER/CFG/LCM/ORC/LOG/DIAG/SEC/TIME/BASE/INT/AI` · AUTOSAR Adaptive `AP-COM/LCM/LOG/SEC/UCM/BASE/INT` · X-Verse `XV-XCOM/MCU/HPC/SIM/AAOS` · X-Verse vNext `XV-STUDIO/PLATFORM` on the entry `xverse-studio` (v0.20) (planned, PO first: `XV-OTA`, `XV-SAFETY`, `AP-PER/DIAG/TIME`). |
- The **Layer** (Application / Platform) follows from the team and is never written.
- A SYS that needs several teams is allocated to each of them by the SW architect; each team writes its own SWR with that
  SYS as `Parent` (and its share of any time budget).
- Old attributes (IT, SIT on a SYS, ITD, Teams touched) are no longer used: lint warning CLS-14.
- **No multi-ECU tag:** a cross-ECU function becomes one requirement per ECU, plus a §10 gateway requirement for each signal
  crossing X-COM, all sharing one function ID `F-nn`.
- No OEM-internal codes.

## 2. Allocate: where a requirement goes
- **UC §6.n `<ecu>`:** what that ECU does at its boundary (inputs, outputs, timing, visible states, fault reactions).
- **§10 gateway:** one requirement per bridge instance (e.g. `bridge-e2e`) naming its §10.1 routes, not one per route.
- **§7:** cross-ECU timing (an end-to-end budget plus per-hop budgets that add up). §8 holds diagnostics others read. §12 holds modes and the state machine, once.
- **Work package = ECU × team.** One TRS per package (`TRS-<ecu>-<team>.md`): its §4 copies the allocated SYS read-only,
  and its §5 derives the SWRs, each with one parent SYS.
- Every SYS is allocated to exactly one package. Nothing is left unallocated and nothing is allocated twice (A7 checks this).

## 3. Thin system level (UC `SYS profile | thin`)
- **A SYS says *what* is visible at the vehicle or ECU boundary:** network values and timing, visible states, reactions to faults and lost inputs, cross-ECU constraints. Keep the PO's values (e.g. TTC 2.5 s / 1.5 s).
- **The *how* goes in the team SWR:** algorithms, internal state machines, timeout tables, filters, config files, threads, code.
- **Caps:** ≤ 8 SYS per ECU, ≤ 30 in all, ≤ 15 rows in §13 (CHK-22..24). Merge SYS that share an ECU and a trigger into one
  SYS with a value table. Never drop a need to meet a cap: every STK traces to a SYS. If a cap cannot be met, report it.

## 4. Block format (UC and TRS)
```
#### SYS-07 — <short title>
| Attribute | Value |
|---|---|
| ECU | score-adas |
| Type | functional |
| ASIL / cyber | QM / – |
| Parent | STK-03 · function F-02 |
| Verification | <pass criterion> · T · SYS.4 |
| Status | draft |

**Requirement:** When <trigger>, the <ECU> shall <response> within <n> ms.
**Rationale:** <one sentence>.
```
- **IDs:** `STK/SYS/SWR/SIG-nn`, `F-nn`, `CR-nnn`, `PR-nnn`, `OP-nn`. They are unique per UC, never renumbered and never reused.
- **Wording:** EARS form — "The X shall…", "When…", "While…", "If <fault>, then the X shall…". Use one "shall", the ECU of the block as subject, no vague words (fast, appropriate, etc.), a unit on every number, and timing as "within n ms of <trigger>".
- **Verification:** criterion · method `T|A|I|D` · level (`SYS.4` bench/replay, `SYS.5` CARLA runtime; `SWE.4` unit,
  `SWE.5` integration). Every SYS appears in a §13 scenario row, and every SWR names a test ID.

## 5. Signals and IDs
- Start from the signal catalog (`~/xverse-factory/scripts/signal_catalog.py show <key|id>`) and reuse an existing key. Take new transport IDs from
  `~/xverse-factory/scripts/signal_catalog.py free`; CHK-20 fails on a collision. Never invent an ID or an interface: an unknown one goes in §14 as an open point.
- A §4 `SIG-nn` block needs: producer, consumers, type, unit, range, cycle or event, default and invalid value, timeout, Zenoh key, and the SOME/IP service / eventgroup / event or the CAN ID.
- Payloads to Python consumers are strings, and an S-CORE eventgroup equals the event id (see the `score-cpp` skill).

## 6. Edit discipline
- Write a new file with one `Write`. Change an existing file with `Edit` on the named blocks only; never rewrite the whole file.
- Read the UC through `uc_tools.py index` / `blocks`, never whole.
- Before you finish: `uc_tools.py lint <file>` at 0 errors; for a UC also `check` and `stats`.
