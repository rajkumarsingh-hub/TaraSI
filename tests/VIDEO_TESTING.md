# Backend and frontend test guide

Keep test data isolated from the active Tara profile. Do not run migration or destructive-storage tests against `~/.tara`.

## Python backend

Install development dependencies and run the suite with a temporary home:

```sh
.venv/bin/pip install -r requirements-dev.txt
TARA_TEST_HOME=$(mktemp -d /tmp/tara-tests.XXXXXX)
mkdir -p "$TARA_TEST_HOME/data"
HOME="$TARA_TEST_HOME" TARA_DATA_DIR="$TARA_TEST_HOME/data" .venv/bin/coverage erase
HOME="$TARA_TEST_HOME" TARA_DATA_DIR="$TARA_TEST_HOME/data" .venv/bin/coverage run --branch --source=tara -m unittest discover -s tests
HOME="$TARA_TEST_HOME" TARA_DATA_DIR="$TARA_TEST_HOME/data" .venv/bin/coverage report -m
```

Focused video services and API tests:

```sh
.venv/bin/python -m unittest discover -s tests -p 'test_video_service.py'
.venv/bin/python -m unittest discover -s tests -p 'test_video_api.py'
```

## React and Rust

```sh
npm --prefix frontend run test:react
npm --prefix frontend run coverage:react
cargo test --manifest-path src-tauri/Cargo.toml --lib
```

Use the actual React DOM tests for shipped components; the older imperative DOM fixture suite is not a reliable check for React-owned UI. Review coverage output to identify untested paths; historical test counts and percentages are omitted because they change over time.

## Video release checks

Automated tests should cover project persistence, storyboard and section updates, job cancellation, media-library lifecycle, frame-review fail-closed behavior, retakes, and MP4 stream validation. For an app-level release check, use disposable local media and verify a compatible local vision reviewer, adjacent-frame review, subtitle burn-in rejection, retake behavior, one MP4 containing video/audio/selectable subtitles, and no subtitle sidecar. Do not leave test projects or generated media in the user library.
