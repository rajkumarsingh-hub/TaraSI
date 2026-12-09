# Video workflow tests

The video feature spans Python persistence/API services and React interface components. Run browser-facing React DOM tests against the shipped components; the former imperative DOM fixture suite targeted UI controls that React now renders and is no longer a valid behavior check.

Install the development dependency with:

```sh
.venv/bin/pip install -r requirements-dev.txt
```

Run the full Python suite with an isolated home and data directory. This keeps migration and database tests away from the active Tara library:

```sh
TARA_TEST_HOME=$(mktemp -d /tmp/tara-tests.XXXXXX)
mkdir -p "$TARA_TEST_HOME/data"
HOME="$TARA_TEST_HOME" TARA_DATA_DIR="$TARA_TEST_HOME/data" .venv/bin/coverage erase
HOME="$TARA_TEST_HOME" TARA_DATA_DIR="$TARA_TEST_HOME/data" .venv/bin/coverage run --branch --source=tara -m unittest discover -s tests
HOME="$TARA_TEST_HOME" TARA_DATA_DIR="$TARA_TEST_HOME/data" .venv/bin/coverage report -m
```

The latest isolated full Python suite passed 275 tests. Its package-wide coverage report was 46%; `tara.attachments` was 74%, `tara.tools` was 40%, and `tara.video` was 73%. Eleven focused attachment tests cover validation, size bounds, text and image handling, DOCX/XLSX extraction, PDF fallback, and malformed or unsupported input. Four focused tool-security tests cover denied and allowed skill enablement, Tauri file-creation approval, and network authorization without side effects when blocked. For whole-project backend coverage, run:

```sh
.venv/bin/coverage erase
.venv/bin/coverage run --branch --source=tara -m unittest discover -s tests
.venv/bin/coverage report -m
```

Run service and local API integration cases:

```sh
.venv/bin/python -m unittest discover -s tests -p 'test_video_service.py'
.venv/bin/python -m unittest discover -s tests -p 'test_video_api.py'
```

Run React behavior tests and V8 coverage:

```sh
npm --prefix frontend run test:react
npm --prefix frontend run coverage:react
```

The latest React run passed 64 tests and measured 31.46% whole-frontend line coverage; the `VideoMediaGroup.tsx` line-coverage gate is at least 90%. Coverage gates protect the critical connection, conversation sidebar, Video Studio navigation, media, characters, bin, memory, settings authorization, and project controls from regression. The desktop media bridge tests exercise image and video preview bytes across the native-window/embedded-web-view boundary, including lazy original loading, downloads, lightbox lifetime, and upload error handling. Authorization tests verify hidden hosts become visible for a pending request and hide again after Allow once or Cancel. Conversation tests verify descriptive native approval, refresh after deletion, retry after cancellation, blocked switching during a reply, and stale history response handling. Memory tests cover add/edit/delete/export and refresh/error events. Settings broker tests verify model removal and speaker-enrollment deletion rely on one native approval in Tauri, while preserving the browser prompt and profile admin-password requirement. Video Studio integration tests mount the actual legacy library bridge beside React Images, Videos, Characters, Bin, and lightbox components and verify only React loads and renders in the packaged ownership mode. The character gallery's Move to Bin action now matches the Python baseline and detail view by moving directly without an extra confirmation. The updated standalone legacy-controller contract tests pass 5/5 under Node. Rust runs 7/7 unit tests, including a test that allows only bounded worker diagnostics and excludes user content. The latest production bundle is installed at `/Applications/Tara.app`; it reached Ready, restored five remaining chat titles, and displayed the uploaded image plus uploaded/generated video previews. The first health request in one launch took 14.267 seconds; a later launch returned health in 627 ms and conversations in 7 ms; latest launch health/conversation calls returned in 1,195/11 ms. The whole-project reports include unrelated existing chat, voice, desktop, and general-purpose code; most migrated React screens remain untested.
