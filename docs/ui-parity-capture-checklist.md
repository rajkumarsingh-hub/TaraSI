# UI parity capture checklist (migration Step 4)

_Created 2026-12-26. Groundwork only: this checklist defines what to capture
and how to judge it. It does not claim any capture below already exists._

Step 4 (port UI and behaviour) cannot be signed off visually because the
reference captures are missing from the repository. [UI_BASELINE.md](../UI_BASELINE.md)
records three 2026-12-06 screenshots (Home, Settings Overview, Video Studio
Create) whose payloads live in a chat record, not in this repo, and lists the
known gaps. This checklist turns those gaps into capturable items.

## Where captures live

- Directory: `docs/ui-parity/captures/`
- One PNG per checklist ID, named exactly `<ID>.png` (for example
  `UI-04.png`). Dark/narrow/keyboard variants use the suffix in the table
  (for example `UI-04-dark.png`, `UI-04-narrow.png`, `UI-04-focus.png`).
- A `docs/ui-parity/captures/README.md` index (created with the first capture
  batch) recording, per file: date, app build/commit, macOS appearance,
  window size, zoom, data set used, and who captured it.
- Check completeness any time with the read-only helper:
  `python3 scripts/check_ui_parity_captures.py` (reports present/missing;
  writes nothing). Keep its expected list in sync with the table below.
- Privacy: use disposable/sample data only. No personal conversations, file
  paths with private names, API keys, or real media-library content in any
  capture. If a screen cannot be shown without private data, capture it with
  sample data or mark the row blocked with the reason — do not commit the
  private version.

## Capture procedure

1. Use the packaged app (or state clearly in the index if a dev build was
   used). Record build/commit, date, appearance (light/dark), window size,
   and zoom for the batch.
2. Seed disposable data first: a few sample conversations, one sample image,
   one sample video project, one character, one Bin item. Same seed data for
   baseline and comparison captures.
3. Capture the full Tara window only (not the whole desktop), at 100% zoom,
   expanded sidebar unless the row says otherwise.
4. For state rows (error, cancelled, progress), trigger the state with
   disposable data and capture while it is visible; note how it was triggered
   in the index.
5. Name files by ID, add index rows, then run
   `python3 scripts/check_ui_parity_captures.py` and paste its summary into
   the Step 4 status update.
6. Comparison pass: place baseline and current captures side by side at the
   same size. Log differences as behaviour, layout, text, or accessibility
   gaps. Architecture-only work must not change text, spacing, colours,
   controls, or interaction order (per [UI_BASELINE.md](../UI_BASELINE.md)).

## Screens and states to capture

Baseline rows UI-01–UI-03 exist only as chat-record screenshots; re-capture
them into the repo. Remaining rows are the known gaps, expanded to cover the
screens that exist in `frontend/src/` today (for example `ImageStudio.tsx`,
`NewVideoPage.tsx`, `StoryboardStudio.tsx`, `VideoCharacterScreens.tsx`,
`SettingsTabs.tsx`, `StorageProtection.tsx`).

| ID | Screen / state | Notes |
|---|---|---|
| UI-01 | Home, welcome cards, conversation sidebar, model and voice controls | Re-capture of baseline |
| UI-02 | Settings Overview | Re-capture of baseline |
| UI-03 | Video Studio Create | Re-capture of baseline |
| UI-04 | Populated chat (sample conversation, streaming/progress visible) | Variants: `-dark`, `-narrow`, `-focus` |
| UI-05 | Chat attachments and message toolbar | Sample attachment only |
| UI-06 | Chat error and cancelled states | Note trigger in index |
| UI-07 | Settings: AI models (installed, install/remove, permission state) | No real credentials visible |
| UI-08 | Settings: Voice library and speaker profiles / enrollment | Sample profile only |
| UI-09 | Settings: Skills, approvals, and MCP tools | Include a pending-approval state |
| UI-10 | Settings: Storage protection (encrypted and plaintext choice) | Do not show recovery secrets |
| UI-11 | Memory / Tara remembers (populated, sample facts) | |
| UI-12 | Image Studio (empty and populated/job-progress states) | Two captures: `UI-12.png`, `UI-12-progress.png` |
| UI-13 | Video Studio: New Video / story plan | |
| UI-14 | Video Studio: Storyboard | |
| UI-15 | Video Studio: Saved projects and project settings | |
| UI-16 | Video Studio: Characters (list and editor) | Sample character only |
| UI-17 | Media library: Images and Videos (populated, preview) | Sample media only |
| UI-18 | Bin (populated, restore/permanent-delete controls) | |
| UI-19 | Video generation progress and cancel state | Note trigger in index |
| UI-20 | Frame review / retake and section update | |
| UI-21 | Export (including a blocked-export message if reachable) | Blocked state is the priority capture |
| UI-22 | Dark appearance: Home and Video Studio Create | `UI-22.png`, `UI-22-video.png` |
| UI-23 | Narrow window: Home and Settings | `UI-23.png`, `UI-23-settings.png` |
| UI-24 | Keyboard focus order: shell navigation and one dialog | `UI-24.png`, `UI-24-dialog.png`; note tab order in index |

## Acceptance criteria for Step 4 visual sign-off

- [ ] Every ID above has a capture in `docs/ui-parity/captures/` (or a written
      blocked reason in the index), and
      `python3 scripts/check_ui_parity_captures.py` reports no unexplained
      missing files.
- [ ] Each capture has an index row: date, build/commit, appearance, window
      size, zoom, seed data, capturer.
- [ ] Baseline vs current comparison logged per screen; differences classified
      as intended change (with Raj's approval noted), gap to fix, or
      platform/font rendering difference.
- [ ] No capture contains personal data, secrets, or real library content.
- [ ] Priority behaviour/accessibility gaps found during comparison are filed
      as follow-ups; Step 4 is not marked complete while a priority gap is
      open without Raj's explicit acceptance.
- [ ] [ARCHITECTURE_MIGRATION_PLAN.md](../ARCHITECTURE_MIGRATION_PLAN.md)
      Step 4 status updated with the capture date and checker summary.

## Out of scope

- Automated screenshot diffing / visual-regression tooling (decide after the
  first manual batch proves the naming and seed-data approach).
- Capturing the legacy PySide app beyond what [UI_BASELINE.md](../UI_BASELINE.md)
  already records, unless a specific parity dispute needs it.
