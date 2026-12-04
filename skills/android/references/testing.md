# Android tests in the factory (v0.12)

| Level | Where | Runs in the harness? | Use for |
|---|---|---|---|
| JVM unit (JUnit4) | `app/src/test` | yes | parsing, thresholds, mapping, state transitions, timing with a fake clock |
| Compose UI on JVM (Robolectric) | `app/src/test` | yes (warm the `android-all` jar) | each warning state renders: tag, text, color-independent cue |
| Instrumented (`androidTest`) | emulator / device | **no** | only if the TRS demands; verification level "system / runtime" |
| Live (simulator → Zenoh → cluster) | X-Verse runtime | no (B14 runtime step) | end-to-end, CARLA scenarios |

Patterns (adapted from NowInAndroid via dpconde/claude-android-skill, MIT, and Google's testing-setup skill, Apache-2.0):
- **Fakes, not mocks:** a test double implements the production interface and has hooks (`fun send(level: Int)`).
- **Name by behaviour** and carry the SWR: ``fun `UT_03_SWR_21 level 3 shows brake warning`()``.
- **ViewModel/state:** set a test main dispatcher (`Dispatchers.setMain(StandardTestDispatcher())`), drive the fake,
  assert the emitted state (`runTest`, `advanceUntilIdle()`); Turbine `test { awaitItem() }` if it is on the classpath.
- **Compose:** `@get:Rule val rule = createComposeRule()`; `rule.setContent { Theme { Screen(state = …) } }`;
  `rule.onNodeWithTag("aeb_warning").assertIsDisplayed()`; one test per state; callbacks asserted with a local flag.
- **Don't** unit-test Activities, DI modules or layouts without behaviour (Google testing-setup).
- **Timing requirements** (e.g. "shown within 100 ms", "blinks at 2 Hz"): test the logic with a virtual clock
  (`advanceTimeBy`), never with `Thread.sleep`.
- **Robolectric setup:** `testImplementation` of `org.robolectric:robolectric`, `androidx.compose.ui:ui-test-junit4`,
  `androidx.test.ext:junit`, plus `debugImplementation(ui-test-manifest)`; `android.testOptions.unitTests.isIncludeAndroidResources = true`.
