# React frontend

Tara’s Vite + React + TypeScript frontend is the standard desktop UI. It is being migrated incrementally: React owns migrated screens and controls, while remaining legacy routes run in a same-origin compatibility view and use local service bridges. The migration status and retirement criteria are in [the roadmap](../ARCHITECTURE_MIGRATION_PLAN.md).

## Commands

```sh
npm ci
npm run dev
npm run build
npm run test:react
npm run coverage:react
```

For browser development, run Tara’s Python local server on `127.0.0.1:8765`; Vite proxies `/legacy`, `/api`, and legacy assets to it. The packaged Tauri app serves the production frontend and communicates with Rust through typed commands/events. Do not treat browser-side checks as authorization; Rust is authoritative in the packaged app.
