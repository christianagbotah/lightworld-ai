# Lightworld AI — Frontend

The web workspace for **Lightworld AI** (Ghana-first AI platform). This folder contains
only the frontend: a Next.js 15 (App Router) + TypeScript (strict) chat workspace that
talks to the FastAPI backend which is developed separately (see `../src` in the repository
root). There is **no backend logic, no mock users, and no fake data here** — every screen
state comes from the real API.

## Stack

- Next.js 15 (App Router), React 19, TypeScript with `strict: true`
- Tailwind CSS 4 (via `@tailwindcss/postcss`), hand-rolled components only — no UI kit
- State is 100% client-side React hooks; no server components perform API calls
- `bun` for package management

## Setup

Requirements: `bun` >= 1.1 (and the Lightworld AI backend running somewhere reachable).

```bash
bun install
```

Point the app at the backend with `NEXT_PUBLIC_BACKEND_URL` (default `http://localhost:8000`).
Create `.env.local` if you need a different value:

```
NEXT_PUBLIC_BACKEND_URL=http://localhost:8000
```

Note: the backend must allow CORS from this frontend origin (for example
`http://localhost:3000`), including the `Authorization` header — otherwise every request
will fail as a network error with a "Cannot reach the backend" message.

## Scripts

| Script | What it does |
| --- | --- |
| `bun run dev` | `next dev` (port 3000). If 3000 is already taken, run `bunx next dev -p 3001`. |
| `bun run lint` | ESLint (flat config, `eslint-config-next` core-web-vitals + typescript) |
| `bun run typecheck` | `tsc --noEmit` (strict) |

Do not run `next build` / `next dev` inside this folder unless you intend to; commits are
handled by the lead engineer, so no git commands are run from here either.

## Routes

- `/` — the chat workspace (client-side auth gate: verifies the stored token via
  `GET /api/v1/auth/me`; 401 clears the token and redirects to `/login`)
- `/login` — sign in (`POST /api/v1/auth/login`)
- `/register` — create an account (`POST /api/v1/auth/register`), auto sign-in, then the
  first-run onboarding overlay

## Architecture

```
src/
  app/                 App Router routes (server pages are thin wrappers around client screens)
    layout.tsx         Root layout, theme bootstrap script, metadata
    globals.css        Tailwind 4 theme tokens (Ghana-inspired accents) + dark mode
  lib/
    config.ts          BACKEND_URL from NEXT_PUBLIC_BACKEND_URL (default localhost:8000)
    types.ts           Typed API contract (sessions, messages, citations, sources, auth)
    api.ts             Typed fetch client: Bearer auth, JSON error normalization (ApiError)
    sse.ts             SSE-over-POST parser: manual ReadableStream decoding, no EventSource
    storage.ts         localStorage keys: lightworld_token / lightworld_theme / lightworld_onboarding
    format.ts          Small formatting/validation helpers
  hooks/
    useAuth.ts         Token in localStorage + in-memory, /auth/me verification, login/register/logout
    useSessions.ts     Conversation history (GET/POST/DELETE /api/v1/sessions)
    useChat.ts         Chat state machine: session load, lazy session create, SSE streaming,
                       retry/stop/reload, 401 handling
    useSources.ts      Approved sources (GET /api/v1/sources)
    useHealth.ts       Backend health dot (GET /api/v1/health)
  components/
    ui/                Primitives: Button, IconButton, TextField, Badge, Banner, Dialog, ...
    auth/              Login / Register screens
    workspace/         Sidebar, ChatPane, MessageList/Bubble, Citations, Composer,
                       SourcesPanel, SettingsDialog, OnboardingOverlay, empty/error states
```

### Auth flow

The access token is stored in `localStorage` under `lightworld_token` (and mirrored in
memory). Every authenticated request sends `Authorization: Bearer <token>`. On mount the
workspace verifies the token with `GET /api/v1/auth/me`; a 401 anywhere in the app clears
the token and returns the user to `/login?reason=expired`.

### Streaming chat

`POST /api/v1/chat` answers with HTTP 200 + `text/event-stream`. Because this is SSE over
POST, `src/lib/sse.ts` parses the response `ReadableStream` by hand (frame splitting on
blank lines, `event:`/`data:` fields, JSON payloads) — `EventSource` is not used. The UI
renders `delta` frames token-by-token inside an `aria-live="polite"` region, collects
`citation` frames as they arrive, and finalizes the message on `done` (including the
`provider` and `grounded` flags). `error` frames and network failures render a retryable
banner; nothing crashes.

### Sources honesty requirement

The right-hand Sources panel lists `GET /api/v1/sources` with a visible
**SYNTHETIC FIXTURE** badge on `synthetic: true` entries, plus license reference, approved
uses, content version and a refresh date. Citation chips (`[1]`, `[2]`) under assistant
answers open and highlight the matching source in that panel.

### Accessibility and responsive behavior

- Sidebar becomes an overlay drawer below `lg`; sources panel becomes a bottom sheet on
  phones and a right drawer on tablets, a static column on `xl`
- `aria-live` streaming region, labeled icon buttons, `role=dialog` modals with focus
  trap/restore/Escape, `inert` on closed overlays, global `:focus-visible` outline
- Mobile-first layout with 44px touch targets, dark mode support, and reduced-motion support

## Verification

Run inside this folder:

```bash
bun install
bunx tsc --noEmit   # zero errors
bun run lint        # zero errors, zero warnings
```
