# Python UI behavior baseline

This records the pre-migration PySide/Qt WebEngine behavior used for parity checks. It is a historical reference, not a statement that the current React app still uses Qt. Migration status is tracked in [ARCHITECTURE_MIGRATION_PLAN.md](ARCHITECTURE_MIGRATION_PLAN.md).

## Captured references

The Step 1 chat record contains three screenshots captured on 2026-12-06 from a 2360 × 1778 screen, System/light appearance, expanded sidebar, and 100% WebEngine zoom:

| ID | Screen |
|---|---|
| UI-01 | Home, welcome cards, conversation sidebar, model and voice controls |
| UI-02 | Settings Overview |
| UI-03 | Video Studio Create |

Screenshot payloads are in the chat record, not checked into this repository. Capture equivalent content, theme, and window states when comparing. OS fonts, scaling, and webviews can differ. The capture list, procedure, storage location (`docs/ui-parity/captures/`), and acceptance criteria are in the [UI parity capture checklist](docs/ui-parity-capture-checklist.md) (added 2026-12-26); completeness can be checked read-only with `python3 scripts/check_ui_parity_captures.py`.

## Reference behavior checklist

- **Shell:** title-bar sidebar toggle; utility rail for Home, Video Studio, Settings, Bin, and Tara remembers; expanded/collapsed navigation; status, language, and reply-style controls.
- **Chat:** new/select saved conversations, welcome shortcuts, text and attachments, model selection, voice typing, Hands-free, streaming/progress, message navigation, cancellation and errors.
- **Settings:** Overview, AI models, Voice library, Speaker profiles, Skills, Save locations, and MCP tools. Include model install/removal, voice enrollment/admin actions, approvals, validation, and permission states in parity checks.
- **Memory and library:** saved facts/actions; Images, Videos, Characters, and recoverable Bin with preview, rename, download, restore, and permanent deletion.
- **Video Studio:** Create, Story plan, Saved projects, Local Setup; project settings, draft persistence, generation, progress/cancel, frame review/retake, section updates, and export.
- **Data and permissions:** local-first data under Tara’s app data; local model/runtime requirements; microphone permission; external actions require approval.

## Known capture gaps

Only the shared shell, Settings Overview, and Video Studio Create have screenshot references. Populated chat, attachments, errors/cancellation, settings workflows, populated library/Bin, story plan, saved projects, generation/review/export states, dark theme, narrow window, keyboard focus, and enrollment need equivalent captures before their respective parity sign-off. Do not change text, spacing, colors, controls, or interaction order during architecture-only work.

## React workspace migration

The packaged app renders the workspace directly in React. It no longer loads the standalone HTML document, its scripts, or an iframe for navigation. The standalone files remain available to the separate Python rollback app.

The React suite covers the workspace mount and reply-style initialization, utility navigation, studio panes, conversation controls, settings, media and individual workflow components. The original screenshot payloads are not in the repository; full visual comparison against those captures remains a manual parity gate.
