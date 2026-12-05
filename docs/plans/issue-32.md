Status: ready

Use case: none
Criteria: none
Pattern: X1
Spec impact: none

## Summary
Add the `web/` front end (React + TypeScript + Vite, P-ADR-005) as an accessible MUI app: one
component library for every screen, a BFF client that sends a W3C `traceparent` on every `/ui/api`
call (web half of P-ADR-007), the `screens.md` route map and login shell, the generic error view
EX-WEB-21 showing the 8-character reference, and the NFR-6 checks wired into CI's existing
`web/package.json`-activated steps. Screen content is left to later stories; owner login is S-007.

## Interfaces
Exact names the tester writes against (all under `web/`):

`src/lib/bff.ts`
- `export const BFF_BASE = "/ui/api";`
- `export interface Traceparent { header: string; traceId: string; spanId: string }`
- `export function newTraceparent(): Traceparent` — `traceId` 32 lowercase hex, `spanId` 16
  lowercase hex, `header` = `00-<traceId>-<spanId>-01`; built from `crypto.getRandomValues`.
- `export class BffError extends Error` — `readonly status: number` (HTTP status; `0` with no
  response), `readonly traceId: string | undefined` (problem+json `traceId`), `readonly
  reference: string` (first 8 chars of `traceId`, else of the call's own trace id), `readonly
  fieldErrors: Record<string, string>`.
- `export function bffGet<T>(path: string): Promise<T>` / `export function bffPost<T>(path:
  string, body?: unknown): Promise<T>` — `path` is relative to `/ui/api` (`"/slots"` → `GET
  /ui/api/slots`). Each call generates its own `Traceparent` and sends it as `traceparent`
  (`bffPost` also sets `content-type: application/json`). 2xx → parsed body as `T`; non-2xx →
  body parsed as problem+json (best effort) and a `BffError` thrown; rejected fetch → `BffError`
  with `status: 0`.

`src/components/ErrorView.tsx`
- `export type UnexpectedError = { kind: "unexpected"; reference: string; message: string }`
- `export function ErrorView(props: { error: UnexpectedError }): JSX.Element` — renders
  `error.message` in a `role="alert"` region and, when non-empty, the 8-char `reference` in a
  `<code>`.
- `export class AppErrorBoundary extends React.Component` — renders
  `ErrorView error={{kind:"unexpected", reference:"", message:"Something went wrong. Please try again."}}`
  when a child throws during render.

`src/App.tsx` routes (each a `ScreenPlaceholder`; owner routes under an `/owner` layout shell;
login enforcement is S-007): `/` (P1), `/book/details` (P2), `/book/review` (P3), `/book/done`
(P4), `/privacy` (P5), `/owner/login` (O1), `/owner` (O2), `/owner/privacy` (O3),
`/owner/google/callback`, `*` → 404 "Not found".

`src/components/ScreenPlaceholder.tsx` — `export function ScreenPlaceholder(props: { title:
string }): JSX.Element` (MUI-styled, accessible `<h1>`).

`src/main.tsx` — mounts `StrictMode → BrowserRouter → ThemeProvider(theme) + CssBaseline →
AppErrorBoundary → App`.

`src/theme.ts` — `export const theme` (`createTheme`): MUI defaults — contrast ≥ 4.5:1, buttons
≥ 44 px (screens.md).

`vite.config.ts` — React plugin; `server.proxy` `/ui/api` → `process.env.VITE_BFF_ORIGIN ??
"http://localhost:8000"` (dev); vitest `environment:"jsdom"`, `setupFiles:["src/test/setup.ts"]`.

`package.json` scripts — `dev`, `build` (`tsc --noEmit && vite build`), `lint` (`eslint .`),
`test` (`vitest run`). CI already runs `npm ci && npm run lint && npx tsc --noEmit` and
`npx vitest run` in `web/` once `web/package.json` exists — no `.github/*` change.

## Files to change
- `web/package.json` + `web/package-lock.json` — scripts/deps: react, react-dom,
  react-router-dom, @mui/material, @emotion/react, @emotion/styled; dev: typescript, vite,
  @vitejs/plugin-react, vitest, jsdom, testing-library (react/jest-dom/user-event), jest-axe,
  eslint + @eslint/js, typescript-eslint, eslint-plugin-react/react-hooks/jsx-a11y. Lock
  committed for `npm ci`.
- `web/tsconfig.json`, `web/tsconfig.node.json` — strict, `noEmit`, `jsx: react-jsx`,
  `moduleResolution: bundler`, testing-library types.
- `web/vite.config.ts` — see Interfaces.
- `web/index.html` — `#root`, entry script, `lang="en"`, viewport meta (NFR-6).
- `web/eslint.config.js` — flat config incl. `eslint-plugin-jsx-a11y` recommended.
- `web/src/main.tsx`, `web/src/theme.ts`, `web/src/App.tsx`,
  `web/src/components/ScreenPlaceholder.tsx`, `web/src/components/ErrorView.tsx`,
  `web/src/lib/bff.ts` — exactly as in Interfaces.

Tests (owned by no step): `web/src/test/setup.ts` (jest-dom + jest-axe extend),
`web/src/App.test.tsx`, `web/src/lib/bff.test.ts`.

## Size
Files: 16 (13 source/config + 3 test/setup)
Diff lines: ~500

## Steps
```yaml
- id: S1
  title: App shell — scaffold, component library, routing, error view
  depends_on: []
  files: [web/package.json, web/package-lock.json, web/tsconfig.json,
          web/tsconfig.node.json, web/vite.config.ts, web/index.html,
          web/eslint.config.js, web/src/main.tsx, web/src/theme.ts, web/src/App.tsx,
          web/src/components/ScreenPlaceholder.tsx, web/src/components/ErrorView.tsx]
  done_when: `npm ci` reproducible; `npm run build`, `npm run lint`, `npx tsc --noEmit` pass;
    every route renders through MUI and a thrown render error shows the EX-WEB-21-style
    ErrorView (App.test.tsx).
- id: S2
  title: BFF client and traceparent
  depends_on: [S1]
  files: [web/src/lib/bff.ts]
  done_when: bff.test.ts passes — newTraceparent yields `00-<32hex>-<16hex>-01`; bffGet/bffPost
    attach a fresh `traceparent` per call and return parsed JSON on 2xx; a 500 `{"traceId":"…"}`
    throws a BffError whose `reference` is the first 8 chars, with `fieldErrors` parsed.
```

## Acceptance criteria
- **P-ADR-005** — `web/` is a Vite + React + TypeScript app; `npm ci`, `npm run build`,
  `npm run lint`, `npx tsc --noEmit` all succeed in CI.
- **consumers/web-ui** — MUI is the single, accessible component library applied to every screen
  via `ThemeProvider` + `CssBaseline`; placeholders and the error view are MUI components meeting
  the 4.5:1 and 44 px rules.
- **NFR-10 / P-ADR-007** — `bffGet`/`bffPost` send a valid W3C `traceparent` on every `/ui/api`
  call, one per call.
- **EX-WEB-21 / P-ADR-007** — `ErrorView` renders kind `unexpected`, the message and the visible
  8-char `reference`; a `{"traceId":"…"}` response yields `BffError.reference` = its first 8
  chars; `AppErrorBoundary` turns any render failure into that view.
- **screens.md** — all nine routes plus the `*` 404 resolve to their placeholders: public portal
  anonymous, owner surfaces under an `/owner` shell (login deferred to S-007).
- **NFR-6** — responsive/accessibility CI checks set up: `eslint-plugin-jsx-a11y` in lint, a
  `jest-axe` scan in `vitest run` with zero violations, and the responsive baseline (viewport
  meta, MUI breakpoints, touch targets) configured.

## Test plan
- P-ADR-005 — CI: `npm ci && npm run build && npm run lint && npx tsc --noEmit`.
- consumers/web-ui — `App.test.tsx::[consumers/web-ui] renders through the MUI theme provider`.
- NFR-10 — `bff.test.ts::[NFR-10] sends a fresh traceparent on each call` (mocked `fetch`; two
  calls differ) and `::[NFR-10] traceparent is valid W3C form`.
- EX-WEB-21 — `bff.test.ts::[EX-WEB-21] maps a 500 traceId to an 8-character reference`
  (`"4bf92f3577b34da6a3ce929d0e0e4736"` → `"4bf92f35"`); `App.test.tsx::[EX-WEB-21] render error <!-- pragma: allowlist secret -->
  shows the generic error view` (throwing child → `role="alert"`; `ErrorView` shows the reference).
- screens.md — `App.test.tsx::[screens.md] routes render their placeholder` (nine paths + 404 via
  `MemoryRouter initialEntries`).
- NFR-6 — `App.test.tsx::[NFR-6] app has no automatic accessibility violations`
  (`axe` → `toHaveNoViolations()`); `jsx-a11y` recommended rules run in `npm run lint`.

## Risks and assumptions
- **Component library is MUI** — web-ui leaves the choice to this story; MUI is accessible and
  meets the NFR-6 baselines out of the box. It and the other runtime deps are new approvals
  authorised by the story's design item; CI's `npm audit` covers them.
- **Dev proxy port** — uvicorn default `http://localhost:8000`, overridable via `VITE_BFF_ORIGIN`;
  S-001 pinned no port. Dev only, not CI tests.
- **EX-WEB-21's full message** embeds the business phone; the skeleton has no settings, so
  `ErrorView` renders a phone-less "Something went wrong…" plus the visible 8-char reference (the
  story's web-half deliverable); the phone clause is appended by S-013.
- **Owner login is a shell only** — O1 content and the `/owner` auth guard are S-007; no session
  check here.
- **Responsive checks in jsdom** can't measure 360 px overflow, so NFR-6's responsive half is the
  configured baseline here; per-screen layout checks belong to the stories owning each screen.
- **No `.github/*` or `.importlinter` change** — CI already activates the `web/` steps when
  `web/package.json` exists, and the Python layering contracts don't govern `web/`.

Status chosen: ready.