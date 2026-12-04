# 14 — Build and container hygiene (every stack)

**Layer: stack / tooling.** Rules that cost REQ-001/002 or the PO's reference projects hours. Factory process
lessons (baseline delta, circles, heavy test slot) are in guide 10; QNX specifics in guide 11.

| # | Rule | Why (where it happened) |
|---|---|---|
| H-1 | **Pin every image and toolchain version** (devcontainer tag, Bazel, module versions); never `latest` | reproducible builds; `ghcr.io/eclipse-score/devcontainer:v1.11.0` + Bazel 8.7.0 for S-CORE |
| H-2 | **Upstream artifacts disappear or change** (yanked versions, re-tagged archives with a new checksum). Fix with a version override (`single_version_override(... "1.11.3")`) or a repository cache holding the verified archive; the cache must be **writable** | `score_devcontainer@1.11.1` (S-CORE KT §10 #1; REQ-002 QNX build) |
| H-3 | **One persistent Bazel cache volume per project**, never shared between projects that pin different versions | the factory's `xvt-<feature>-*-cache`, the reference `fusion-radar-score-bazel-cache` |
| H-4 | After a build, **check the binaries can load**: Linux `ldd <bin> \| grep "not found"`; QNX: follow `NEEDED` (`readelf -d`) and fail on a missing library. **`ldd` the real file** (`ldd $(readlink -f bazel-bin/…/someipd.exe)`): `*.exe` are symlinks into `external/…`, and `ldd` on the link resolves `$ORIGIN` from the link's folder (false "not found") | stale Bazel disk cache (guide 13 §2); QNX archive without vsomeip libraries (REQ-002 F-Q4); false alarm on REQ-002's live build (2026-11-13) |
| H-5 | **Disk: keep ≥ 10 GB free** on the Docker root and work folders; prune build cache after a build phase (`docker builder prune`), remove unused factory images (`diskguard.py`) | backend build failed at 100 % disk (openDuT KT §10); PO rule "delete unneeded images" |
| H-6 | **Recreate, do not just start**, a container after a config/compose change (`docker compose up -d`, or `rm` + `run`); `docker start` reuses the creation-time settings | CAPI KT §12.6 |
| H-7 | `docker logs \| grep -q` under `set -o pipefail` fails at random (SIGPIPE): use `grep -c` over the whole stream | CAPI KT §12.5 |
| H-8 | **A second architecture tests the build system**: missing dependencies hidden by build order on x86 show on arm64/QNX; build both when the product ships both | Pi KT §20 (`ara-core` not found) |
| H-9 | Emulated arm64 root file systems: pin a QEMU user-emulation version that works (9.2.2; 8.1.5 crashes `ldconfig`) | Pi KT §20 |
| H-10 | Container clocks can differ from the host (~1 h seen): compare times within one container's log | X-Verse gotcha 15 |
| H-11 | **Files with CRLF endings stay CRLF** (`run_autoverse.py`): edit in place, never rewrite with LF | CAPI KT §12.7 |
| H-12 | **Root-owned leftovers** of an earlier run (`/tmp/mw_com_lola`, `/tmp/score-xverse`, bind-mounted output folders) block the next run: clean them at start inside the container, or ask the PO for the one `sudo rm` | REQ-002 Studio enrolment |
| H-13 | **Network plans: no two Docker networks may share a subnet** (the twin bridge and the Pi macvlan both use 172.31.42.0/24: only one at a time, `net-switch.sh`) | REQ-002: every container on `xverse-someip` failed with "network is unreachable" |
| H-14 | **One heavy build/test at a time** on a shared PC; Bazel `--local_cpu_resources` to the CPU share | REQ-002 timing tests under load (guide 10 L-04) |
| H-15 | Build inside the project's own build container (S-CORE devcontainer, CAPI devcontainer); host toolchains are not the product's | every stack |
| H-16 | **Harness check lines use only tools that exist in the build container** (coreutils, the toolchain's own `readelf`); `file` is not in the S-CORE devcontainer: ELF check = `od -An -tx1 -N4` (`7f454c46`) + machine byte at 18 (`3e00` x86-64, `b700` aarch64) | REQ-002 SCORE-COM: green QNX build reported red, two builder sessions in a circle |
| H-17 | **Epoch milliseconds overflow `mawk`'s `printf "%d"`** (clipped to 2147483647; Debian/Ubuntu default awk): use `%.0f` or `print`, and test scripts with a real 13-digit time | REQ-002 XV-HPC health check: offers every 1 s reported as "57 years old" |

## Checks a script can run (no tokens) before a build or a run
Disk free (H-5), subnet overlaps (H-13), image tags pinned (H-1), root-owned leftovers in known paths (H-12),
binaries load (H-4). Candidates for the machine profile (P-002) and for B1/B11.
