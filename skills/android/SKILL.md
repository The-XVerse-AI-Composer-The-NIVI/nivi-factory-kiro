---
name: android-expert
description: Android / Android Automotive (AAOS) expert rules for NIVI Factory agents working on a Kotlin + Jetpack Compose package (architecture, Compose, tests, Gradle, offline harness, AAOS cluster). Loaded into the brief of every package whose repo is a Gradle Android project.
sources: dpconde/claude-android-skill (MIT, NowInAndroid patterns); android/skills testing-setup (Apache-2.0, Google); the cluster app's own README. Checked 2026-11-09.
---

# Android expert (NIVI Factory skill, v0.12)

Apply these rules on top of `_common.md`. Open a reference only when the task needs it:
`references/architecture.md` · `references/compose.md` · `references/testing.md` · `references/gradle-harness.md` ·
`references/aaos-cluster.md` (all under `~/xverse-factory/skills/android/`). Read with `offset`/`limit`.

## 1. Follow the app you are in
- **The existing app's patterns win** over generic best practice. Before writing, find the closest existing example
  (`Grep -n` for it) and mirror it: same package layout, naming, DI style, state model, threading.
- The cluster app (`android/digital-cluster-app`): MVVM + Compose + Hilt; `ZenohClusterBinder` is the single source of
  truth (subscribe → queue → `processBatchByTopic()` → immutable `ClusterState` → `StateFlow`); wire values are parsed
  by an enum companion (`WarningLevel.fromRaw(Int): WarningLevel?`, invalid → `null` → ignored); UI composables only
  draw. A new signal = topic constant + subscriber in the binder + field on `ClusterState` + parse function + UI.

## 2. Architecture (UDF)
- State flows down, events flow up. ViewModels expose `StateFlow<UiState>` (immutable data class or sealed interface);
  never `MutableStateFlow`, `LiveData` or Android `Context` in the public API.
- Data comes as `Flow`; parse and validate at the boundary (binder / repository), never in a composable.
- Pure functions for logic (thresholds, mapping, timing) so they are JVM-unit-testable without Android.
- Time and dispatchers are injectable (a clock / `CoroutineDispatcher` parameter); no `System.currentTimeMillis()` or
  hard `Dispatchers.IO` inside logic you must test.

## 3. Compose
- Screens are stateless: data + callbacks in, `modifier: Modifier = Modifier` as the first optional parameter, passed to
  the root. Collect flows with `collectAsStateWithLifecycle()` at the route/screen entry only.
- No logic or I/O in composables; derive display values in the state/VM. `remember`/`derivedStateOf` for computed
  values; `key` in lazy lists; animations via `animate*AsState` / `InfiniteTransition`, not threads.
- Every element a test must find gets a `Modifier.testTag("…")` and, for warnings, a `contentDescription`
  (accessibility and tests).
- Safety-relevant visuals (warnings) must not depend on theme/dynamic color for their meaning: fixed colors, text
  or icon in addition to color.

## 4. Tests (the factory harness has no emulator and no network)
- **JVM unit tests** (`app/src/test`, JUnit4): every parse / threshold / mapping / state-transition rule.
  Names say behaviour: ``fun `level 3 maps to brake warning`()``.
- **Compose UI tests on the JVM with Robolectric** (`app/src/test`, `createComposeRule()`, `@RunWith(AndroidJUnit4::class)`,
  `@Config(sdk = [34])` or the highest SDK Robolectric supports): render each state, assert by `testTag` /
  `contentDescription`. These replace emulator tests in the harness.
- **Fakes, not mocks**: implement the interface with a test hook (`fun emit(x)`); no Mockito/MockK unless unavoidable.
- Flows: `kotlinx-coroutines-test` (`runTest`, `StandardTestDispatcher`, `advanceTimeBy`) and Turbine if available.
- `app/src/androidTest` (instrumented, needs an AAOS emulator + Zenoh) **cannot run in the harness**: write them only
  if the TRS asks, give them the verification level "system / runtime", and never count them as passing.
- Every test that verifies a SWR carries the SWR ID in its name, e.g. `UT_07_SWR_12_…`, so results map to requirements.

## 5. Gradle
- Versions only in `gradle/libs.versions.toml`; modules use `libs.*` aliases. Kotlin 2.x: Compose compiler via the
  `org.jetbrains.kotlin.plugin.compose` plugin (no `kotlinCompilerExtensionVersion`).
- Add test-only dependencies with `testImplementation` (Robolectric, compose ui-test-junit4, coroutines-test);
  don't touch the AGP/Kotlin/Gradle versions unless the TRS requires it.
- Builds and tests run `--offline` inside the harness image; a new dependency must also be added to the harness image's
  dependency warm-up (see `references/gradle-harness.md`), or the offline build fails.

## 6. Secrets
- `app/keystore/*.keystore` and similar files are untracked on purpose: never read, print, copy, commit or move them,
  never put their passwords into new files. The debug build may use them where they are; that is all.
