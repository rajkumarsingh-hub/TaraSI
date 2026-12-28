# Migration Step 11/14 plan and Hindi UI assessment

_Created 2026-12-26 as groundwork. This is a plan, not a code migration.
Current-state statements are taken from
[ARCHITECTURE_MIGRATION_PLAN.md](../ARCHITECTURE_MIGRATION_PLAN.md)
(status table dated 2026-12-10) and
[PYTHON_RESPONSIBILITY_AUDIT.md](../PYTHON_RESPONSIBILITY_AUDIT.md)
(last source review 2026-12-16). Re-verify against code before starting any
phase; backend/frontend fix passes after those dates may have moved details._

## Step 11 — Agent policy/orchestration authority into Rust (High)

### Current state (per the audit)

- Rust already owns, in packaged mode: tool-to-required-skill mapping,
  encrypted skill/approval persistence, settings authority, allowed tool
  catalog and permission checks, storage/keys, job identity/lifecycle, and
  worker supervision.
- Python still owns: enabled-skill decisions, tool schemas/selection, and
  orchestration/dispatch (`tara/agent.py`, `tara/tools.py`). That is the
  remaining authority gap: the component that proposes actions also decides
  which tools exist and dispatches them.
- Unbrokered paths (arbitrary shell/app control, public web/MCP, skill
  downloads) are blocked in the packaged app pending Rust support. Their
  presence in Python source is not proof they are enabled in the packaged app.
- Target boundary (already agreed in the audit): Rust authorizes and
  constrains one bounded operation; Python performs it and returns
  result/progress. Python must not grant itself access, dispatch another
  tool, or broaden a target.

### Risks

- **Dual authority drift:** policy expressed in both Rust and Python will
  diverge; the Python copy is the one that runs the loop today.
- **Behaviour regression:** tool selection/orchestration is user-visible
  (chat quality, approvals, cancellations). Moving it without contract tests
  risks silent changes.
- **Blocked-feature pressure:** each blocked capability (web, MCP, app
  control) tempts a Python-side shortcut that re-creates the authority gap.
- **Legacy divergence:** the PySide rollback path has its own policy path;
  Step 11 changes must state explicitly whether legacy behaviour changes or
  is frozen.

### Sequencing (each phase gated, no big-bang rewrite)

1. **Inventory (docs/tests only).** List every tool, its schema, required
   skill, approval rule, and current dispatch path. Mark each as brokered,
   blocked-in-packaged, or legacy-only. Add contract tests pinning current
   packaged behaviour before moving anything.
2. **Enabled-skill policy into Rust.** Rust decides which skills are enabled
   for a request; Python receives the resulting allowed set and cannot widen
   it. Verify with tests that a Python-side request for a disabled skill is
   refused.
3. **Tool-schema selection into Rust.** Rust owns the catalog/schemas offered
   to the model per request. Python no longer assembles the tool list.
4. **Dispatch authority into Rust.** Rust validates the model's chosen tool
   and arguments against the grant, then hands Python one bounded operation.
   Python cannot chain a second tool from inside a handler.
5. **Re-enable blocked capabilities one at a time** (web, MCP, app control,
   skill downloads), each behind its Rust broker path, approval UX, and
   tests. None is re-enabled as a side effect of phases 2–4.
6. **Remove Python authority code** that phases 2–4 made dead, update
   [PYTHON_RESPONSIBILITY_AUDIT.md](../PYTHON_RESPONSIBILITY_AUDIT.md) to
   Complete with evidence, and update the migration plan Step 11 status.

### Acceptance gates

- A test demonstrates Python cannot authorize, widen, or chain operations in
  packaged mode.
- Approval, cancellation, and error behaviour for existing tools is unchanged
  (contract tests from phase 1 still pass).
- Blocked capabilities stay blocked until their own phase-5 item lands.

## Step 14 — Retire legacy compatibility APIs and PySide rollback

### Current state (per the migration plan and audit)

- The packaged frontend renders directly in React; it no longer loads the
  legacy HTML, scripts, or workspace iframe.
- Some APIs still use compatibility requests over the private worker pipes
  (HTTP-shaped calls adapted in memory, not a Python HTTP listener in
  packaged mode).
- The separate PySide rollback app remains, with plain (unencrypted) SQLite
  paths and its own policy path. It cannot read encrypted databases directly;
  rollback requires the documented export/recovery path.
- Storage is therefore implemented twice (Rust broker vs Python SQL) and kept
  in sync by hand — the main ongoing cost Step 14 removes.

### Risks

- **Data loss on rollback:** retiring PySide before parity + a tested
  recovery procedure removes the only fallback.
- **Hidden compatibility consumers:** an API route may look dead while a
  screen still calls it through the bridge.
- **Encrypted-data trap:** users in encrypted mode have no direct legacy
  path; the export/recovery route must be proven, not assumed.
- **Indefinite deferral:** without a date/decision, dual maintenance is paid
  forever and Step 11 work must be done twice.

### Sequencing

1. **Finish Step 4 parity first** using
   [ui-parity-capture-checklist.md](ui-parity-capture-checklist.md). No legacy
   retirement while priority parity gaps are open.
2. **Inventory compatibility routes.** List every compatibility API call the
   frontend/worker still makes, its caller, and its typed-IPC replacement or
   deletion. Migrate or delete route by route, with tests.
3. **Prove recovery.** On disposable data: encrypted → export → rollback-app
   read (or documented restore) → back to packaged app, records intact.
   Record date and result in the migration plan.
4. **Decision point for Raj:** set a retirement date or explicitly keep the
   rollback app and accept dual-maintenance cost. Record the decision in
   [ARCHITECTURE_MIGRATION_PLAN.md](../ARCHITECTURE_MIGRATION_PLAN.md).
5. **Remove legacy code** (PySide shell, standalone web UI, Python direct-SQL
   paths, legacy-only policy) in reviewable pieces, then update README build
   instructions and this plan.

### Acceptance gates

- Step 4 parity signed off per the checklist criteria.
- Zero compatibility routes remain, or each remainder has a named owner and
  removal date.
- Recovery procedure tested end to end on disposable data before the
  rollback app is removed.

## Related decisions (not decided here)

- **Windows:** deferred in the migration plan (Steps 12–13) yet a maintained
  Windows build script exists. Decision needed from Raj; see
  [README](../README.md#decisions-needed-raj). Step 11/14 work should not
  assume Windows support.
- **Local-only vs distribution:** local/self-signed signing is not Developer
  ID/notarization. Distribution needs Raj's Apple Developer credentials.
  See [README](../README.md#decisions-needed-raj).

## Hindi UI internationalisation assessment

### Current state

- **Content languages exist.** `tara/languages.py` defines enrollment/TTS
  languages including Hindi (`hi`, `hi-IN`, Devanagari enrollment paragraph
  and voice-preview phrases) alongside other Indian languages, plus
  language-switch detection. Video language selection exists in the frontend
  (`frontend/src/VideoLanguages.tsx`).
- **UI internationalisation does not exist.** There are no i18n/locale files
  under `frontend/src/` (checked 2026-12-26), and UI strings are hardcoded in
  React components and the workspace controller/markup. A Hindi-speaking user
  can generate Hindi content but must navigate an English UI.
- No frontend code was changed for this assessment; scaffolding belongs with
  the frontend work area, not this docs pass.

### Plan (when Raj prioritises a Hindi UI)

1. **Decide scope:** Hindi UI only, or a general locale system with Hindi
   first. Reuse the language codes already in `tara/languages.py` so content
   and UI locales cannot drift apart.
2. **Inventory strings** screen by screen, starting with shell/navigation,
   chat, and Video Studio Create. Extract to keyed message catalogues with
   English fallback; keep keys stable once shipped.
3. **Choose the mechanism** (small in-house catalogue vs an i18n library)
   based on pluralisation, interpolation, and date/number formatting needs —
   not by default. Record the choice and why.
4. **Layout/typography checks:** Devanagari font rendering, line height, and
   longer Hindi labels in narrow windows; add Hindi variants to the
   [parity captures](ui-parity-capture-checklist.md) once the UI exists.
5. **Tests:** catalogue completeness check (no missing Hindi keys for shipped
   screens), fallback behaviour, and at least one rendered-screen test per
   translated screen.
6. **Roll out behind a language setting** defaulting to current behaviour, so
   existing users see no change until they opt in.
