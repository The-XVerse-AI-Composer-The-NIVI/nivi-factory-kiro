# Offline Gradle harness for an Android repo (NIVI Factory, v0.12)

The factory harness builds an image once (network allowed), then runs the tests in it with `--network none`
(`harness.yaml` keys: see the architect brief "Factory facts"). For Gradle that means: **every dependency the tests
need must be downloaded at image build time**, and the test command runs `--offline`.

## Image recipe (the architect writes it as `10-teams/<ecu>/<team>/harness.Dockerfile`, absolute path in harness.yaml)
- Base: a JDK 17 image (`eclipse-temurin:17-jdk`); the app uses Java 17 (`compileOptions`, `jvmTarget = "17"`).
- Android SDK: download `commandlinetools-linux-*_latest.zip` to `/opt/android-sdk/cmdline-tools/latest`, set
  `ANDROID_HOME=/opt/android-sdk`, accept licences (`yes | sdkmanager --licenses`), install exactly what the build needs:
  `platforms;android-<compileSdk>` and `build-tools;<version>` (compileSdk is in `app/build.gradle.kts`).
  No emulator, no system images (the harness cannot run them).
- Project: `COPY . /home/source` (build context = the repo root; the keystore is in the working tree, untracked, and
  the debug signing config needs it: keep it in the context, never `cat` it).
- Warm-up (fills `~/.gradle` and the wrapper distribution):
  `./gradlew --no-daemon :app:assembleDebug :app:testDebugUnitTest -x lint || true`
  (`|| true`: red tests must not fail the image build; a compile error should, so prefer
  `./gradlew --no-daemon :app:compileDebugUnitTestKotlin` first without `|| true`).
- JUnit merge: Gradle writes one XML per test class to `app/build/test-results/testDebugUnitTest/*.xml`; copy the
  factory's merger (see `~/xverse-factory/harness/docker/vecu-s-core.Dockerfile`, the `junit-merge.py` heredoc) or
  concatenate the `<testcase>` elements into one `/out/junit.xml` with ElementTree.

## test.cmd
`cd /home/source && ./gradlew --offline --no-daemon :app:testDebugUnitTest; rc=$?; python3 /usr/local/bin/junit-merge.py app/build/test-results/testDebugUnitTest /out/junit.xml; exit $rc`
(the builder's changed sources are copied into the image by `harness.py check`; a new library therefore needs a new
image warm-up: add it to `libs.versions.toml` + `build.gradle.kts`, then the warm-up downloads it).

## Pitfalls
- `--offline` fails on any dependency not in the cache: Robolectric also downloads an `android-all` jar per SDK level
  on first use. Warm it up by running at least one Robolectric test at image build time, and pin the SDK with
  `@Config(sdk = [N])` so the offline run asks for the same jar.
- `kapt` (Hilt) is slow; unit tests of pure logic should not need Hilt.
- Gradle daemons and file watching are useless in a one-shot container: `--no-daemon`, `org.gradle.vfs.watch=false`.
- Image size: SDK + Gradle cache is several GB; disk is limited, prune superseded tags.
