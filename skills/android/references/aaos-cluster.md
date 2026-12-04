# AAOS cluster app facts (v0.12; from the app README and docs/, checked 2026-11-09)

- App: `com.example.digitalclusterapp`, `MainActivity` in `app/`; minSdk 31, compileSdk/targetSdk 36, Kotlin 2.0.21,
  AGP 8.9.2, Gradle 8.11.1, Java 17, Compose BOM, Hilt 2.57.1 (kapt), `org.eclipse.zenoh:zenoh-kotlin-android:1.1.1`.
- Signal path: Zenoh subscriber in `core/data/zenoh/ZenohClusterBinder` → `"topic:payload"` queue → IO coroutine
  batches (≤10 msgs / ≤50 ms) → `processBatchByTopic()` → `ClusterState.copy(...)` → `_state.value` on Main.
  Batching adds up to 50 ms latency: budget it against display-time requirements.
- Existing ADAS precedent: topic `adas/adas_zone/distance`, int 0..3 → `WarningLevel` (`fromRaw`, `fromDistance`,
  `activeBlocks`) → `ClusterAdasZoneDisplay` (Canvas lanes). Tests: `WarningLevelTest`, `ZenohConfigTest` (JVM),
  `AdasZoneInstrumentedTest` (emulator).
- Zenoh endpoint is runtime config (DataStore + settings screen): emulator `client` / `tcp/10.0.2.2:7447`,
  hardware `peer` / `udp/0.0.0.0:7447` (docs/RUNTIME-ZENOH-CONFIG.md). Zenoh **key names must match the X-Verse
  contract** (`10-teams/interface-contract.yaml`); check the signal catalog, never invent keys.
- Live test without X-Verse: `tools/simulator/adas_fusion_simulator.py` publishes to Zenoh (runtime step only).
- Build/install (runtime step, not the harness): `./gradlew :app:assembleDebug`, `adb install`, `adb shell am start -n
  com.example.digitalclusterapp/.app.MainActivity`. Debug and release are signed with the platform key (untracked).
- `protocol/` exists but is not in `settings.gradle.kts` (not built).
