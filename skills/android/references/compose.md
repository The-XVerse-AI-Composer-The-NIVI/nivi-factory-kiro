# Compose rules (v0.12)

- **Route / Screen split:** the route gets the ViewModel and collects (`collectAsStateWithLifecycle()`); the screen and
  every component are stateless (state + callbacks in), so they preview and test without Hilt.
- **Modifiers:** `modifier: Modifier = Modifier`, first optional parameter, applied to the root only.
- **State:** hoist it; `remember { }` only for UI-local state; `derivedStateOf` when derived from fast-changing state.
- **Recomposition:** pass immutable data (data classes of vals, `List` not `MutableList`); stable lambdas
  (`remember(key) { { … } }` when allocated in a hot path); `key = { it.id }` in lazy lists; read fast-changing values
  (animation, offsets) as late as possible (lambda modifiers like `Modifier.graphicsLayer { alpha = a }`).
- **Side effects:** `LaunchedEffect(key)` for suspend work tied to a key, `DisposableEffect` for listeners,
  `rememberUpdatedState` for callbacks used inside long effects; never start coroutines in the composable body.
- **Animation:** `animateColorAsState`, `rememberInfiniteTransition` (blinking warnings) — frame-synced, testable with
  `rule.mainClock.advanceTimeBy(ms)` (set `rule.mainClock.autoAdvance = false`).
- **Canvas drawing** (cluster gauges, lanes): pure function of the state; compute geometry from `size`; no allocation
  of Paths/Brushes per frame if avoidable (`remember`).
- **Previews:** one per state with `@Preview` and fixed sample data (private vals).
- **Accessibility & tests:** `testTag` + `contentDescription` on every warning element; text in addition to color.
