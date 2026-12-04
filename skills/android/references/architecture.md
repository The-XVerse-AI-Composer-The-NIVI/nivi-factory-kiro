# Architecture rules (v0.12; NowInAndroid patterns via dpconde/claude-android-skill, MIT)

- Layers: UI (composables + ViewModel) → optional domain (use cases for shared/complex logic) → data (repositories,
  data sources). Events down, data up (UDF).
- Repository: one public interface, internal implementation; expose `Flow<T>`, not snapshot getters.
- ViewModel: `StateFlow<UiState>` via `stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), initial)` when
  derived from a flow; writes in `viewModelScope.launch`. UiState as an immutable data class or a sealed interface
  (`Loading`, `Success(...)`).
- Hilt: constructor injection (`@Inject constructor`), modules only for interfaces/third-party types; `@Singleton` only
  for real singletons (the Zenoh session/binder).
- **This app deviates on purpose** (a cluster, not a feed app): no Room/offline-first; the binder holds the live state;
  `ClusterState` is one immutable data class copied on every change (`copy(field = …)`), committed only when changed.
  Extend it the same way; do not introduce a parallel state holder.
- Validation at the edge: parse wire payloads to domain types in the binder (`fromRaw(): T?`), drop invalid ones,
  keep a safe default (e.g. `NONE`). Stale data: if the TRS has a timeout, model it as a state (e.g. `STALE`) driven by
  an injectable clock, not by UI timers.
