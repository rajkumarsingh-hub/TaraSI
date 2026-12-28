# React frontend

Tara’s Vite + React + TypeScript frontend is the standard desktop UI. It is being migrated incrementally: React owns migrated screens and controls, while remaining legacy routes run in a same-origin compatibility view and use local service bridges. The migration status and retirement criteria are in [the roadmap](../ARCHITECTURE_MIGRATION_PLAN.md).

## Commands

```sh
npm ci
npm run dev
npm run build
npm run typecheck
npm run lint
npm run format:check
npm run check:bundle   # after npm run build; enforces dist size budgets
npm run test:react
npm run coverage:react
```

For browser development, run Tara’s Python local server on `127.0.0.1:8765`; Vite proxies `/api` to it (see `vite.config.ts` — that is the only proxied path). The packaged Tauri app serves the production frontend and communicates with Rust through typed commands/events. Do not treat browser-side checks as authorization; Rust is authoritative in the packaged app.

## Type checking, lint, and formatting

- `strict` is enabled in `tsconfig.app.json` and `tsconfig.node.json`. The rest of `src/` is strict-clean, but `src/workspaceController.ts` and `src/videoProjectController.ts` still carry `// @ts-nocheck`: removing those two comments exposes 869 strict errors (785 + 84, mostly implicit `any` and possibly-null DOM lookups). Treat that as tracked debt to burn down file by file, not as a reason to weaken `strict` elsewhere. Tests under `tests/` are not yet in any tsconfig; including them currently reports 11 pre-existing errors.
- ESLint (flat config in `eslint.config.js`, typescript-eslint + react-hooks) runs with a warning ratchet: `npm run lint` allows at most the 91 pre-existing warnings documented in that file, so new warnings fail the check. Fix warnings in files you touch and lower the ratchet.
- Prettier is configured in `.prettierrc.json` (no semicolons, single quotes, matching the existing style). `format:check` deliberately covers only config and script files for now, so adopting it does not demand a mass reformat of `src/`; widen the scope gradually as files are touched.
- TypeScript is installed side by side, per the TypeScript team's guidance: `@typescript/native` is TypeScript 7 and provides the `tsc` binary used by `build`/`typecheck`, while the `typescript` package name points at `@typescript/typescript6` so typescript-eslint can use the TypeScript 6 API (it does not support the TypeScript 7 API yet). Do not "simplify" this back to a single `typescript` dependency until typescript-eslint supports TypeScript 7.
- `scripts/check-bundle-size.mjs` enforces bundle budgets (largest/total JS, CSS, largest image, total `dist`) based on the 2026-12-26 build plus headroom. Raise a threshold only in the same change that explains the growth.

## Code-splitting

Heavy screens are `React.lazy` chunks: `NewVideoPage`, `ImageStudio`, and
`VideoCharacterDetails`/`VideoCharacterEditor` from `App.tsx`, plus
`StoryboardStudio` from inside `NewVideoPage`. Each mounts in its own root
(the forest-of-roots layout), so each root renders its screen inside
`<Suspense fallback={null}>`; the mount points sit in initially-hidden studio
pages and chunks are local files in the Tauri bundle, so the fallback is at
most a brief blank slot. Components that statically-imported code also
imports (shared video/settings controls) stay in the main chunk — splitting
those would need their importers split first. Result on 2026-12-26: main JS
chunk 945,345 B → 765,906 B, total JS 950,992 B across 6 chunks, main CSS
179,571 B → 167,923 B. `check:bundle` ratchets the largest-JS budget to
900,000 B accordingly.

## Typed API subset

`src/apiTypes.ts` types a first subset of the ~50 `/api/*` endpoints
(pipelines queue, chat jobs/turn, settings, conversations, video projects)
and provides `apiGet`/`apiPost<T>`, which throw an `ApiError` carrying the
server's `error`/`message`, HTTP `status`, and raw `data`. Migrated call
sites: `ChatJobPoller`, `PipelineQueue`, `ApprovalSettings`. Types model only
fields the frontend reads (index signatures for the rest); extend per
endpoint as call sites migrate, and do not weaken them to `any`. The
`tauriBridge` fetch shim itself stays untyped — typing belongs at call sites.

## Coverage scope

Coverage thresholds in `vitest.config.ts` cover the migrated, unit-testable
components (14 files, including `ErrorBoundary.tsx` and `StateViews.tsx`).
Explicitly excluded, with rationale in the config:
`main.tsx`, `App.tsx`, `workspaceController.ts`, `videoProjectController.ts`,
`NewVideoPage.tsx`, `WorkspaceMarkup.tsx`, and `tauriBridge.ts` — integration
monoliths where a line threshold would be noise until they are split into
testable units. When a unit is extracted (e.g. `src/videoCastMapping.ts`,
split out of `NewVideoPage`), add tests and a threshold for it and shrink the
exclusion list; do not lower existing thresholds to make the report green.

## Deferred items (2026-12-26 review)

- **Monolith split (App/NewVideoPage/controllers):** deferred as a programme;
  incremental extractions only, one pure unit at a time with typecheck + tests
  green (first: cast-mapping helpers → `src/videoCastMapping.ts`). The
  forest-of-roots mounting and `@ts-nocheck` controllers make a big-bang split
  unsafe without a dedicated migration pass and manual QA of every screen.
- **Release signing/notarization:** deferred — needs Raj's Apple Developer
  credentials/certificates and a decision on distribution; cannot be done
  from code alone.
- **i18n:** deferred — product decision first (which locales, whether the
  Hindi/English mix in prompts and UI copy is intentional, translation
  ownership). Strings are currently inline throughout ~160 components, so
  retrofitting needs that decision before any extraction is worthwhile.
