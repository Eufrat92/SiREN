# UI rework — orientation notes

Snapshot of every UI-related file in this repo, taken **2026-12-05** (dev server stopped, working
tree uncommitted). Read this before touching anything; §"Map subsystem" and §"Conventions" contain
things that were paid for with debugging time and must not be silently re-broken.

## What this folder is (and is not)

- **Read-only reference snapshot.** The live apps are served from `apps/` by the FastAPI backend at
  `/ops/`, `/field/`, `/db/` (same process serves REST + WebSocket + static files). This folder is
  not served by anything and is not committed (`docs/` is gitignored).
- Rework drafts may live here; **shipping a rework means editing `apps/`** (or replacing files in
  it). The snapshot lets you diff "before" against "after".
- It cannot run standalone: every app calls the backend API (REST + WS) and the tile endpoint.
  To run anything: `./setup.sh gamemode` (scratch DB, port 8094, opens `/ops/`), or manually
  `cd backend && ../.sandbox/py/bin/python -m uvicorn siren.main:app --port 8094`.

## File map

| File | Role | Authored vs vendored |
| --- | --- | --- |
| `ops/index.html` | operator console SPA — single inline `<script type="module">`, ~806 lines | authored |
| `field/index.html` | petugas phone SPA — same pattern, phone-first | authored |
| `db/index.html` | operator-only master-data GUI (accounts/members/vehicles), no map | authored |
| `shared/api.js` | session + auth + REST + WS client shared by all three apps | authored |
| `shared/map.js` | MapLibre/PMTiles map factory, snapshot→GeoJSON fold, mouse bindings, label layers | authored |
| `shared/styles.css` | one stylesheet for all three apps; palette via CSS custom properties | authored |
| `data/basemap.geojson` | synthetic grid fallback basemap (used when PMTiles probe fails) | authored |
| `vendor/maplibre-gl.js`, `vendor/maplibre-gl.css` | MapLibre GL JS, vendored (no CDN at runtime) | **third-party — never edit** |
| `vendor/pmtiles.js` | PMTiles reader for the byte-range basemap | **third-party — never edit** |
| `vendor/glyphs/Open Sans Semibold/*.pbf` | glyph sheet for map labels, served at `/vendor/glyphs/` | third-party font data |

Current look (before any rework): `assets/screenshots/ops.png`, `field.png`, `database.png` at repo
root (not copied here). Full project spec: `docs/siren.md` (§1–§7); session history: `docs/blackbox.md`;
the feature requests that shaped today's UI: `docs/newFinding.md`.

## Project context you need

- **Contracts-first.** `contracts/openapi.yaml`, `events.json`/`events.md`, `db.sql`, `config.yaml`
  are source of truth. REST is snake_case JSON; WS envelope is `{id, type, ts, v, payload}`;
  illegal state transitions return HTTP 409 with the allowed list — the UI surfaces those lists.
- **No build step, by design.** Plain ES modules loaded straight from disk (`import … from '/shared/api.js'`),
  no npm, no bundler. Any rework that introduces a build step is a deliberate architecture change
  (see open questions), not a free choice.
- **One database per device**; `gamemode` runs on a wiped scratch DB — handy for rework testing
  (nothing persists between runs).

## Conventions (binding)

- **UI copy is Bahasa Indonesia.** Enum *values* are Indonesian operational names
  (`Baru`, `Dispatched`, `EnRoute`, `OnScene`, `Returning`, `IsiUlang`, `Istirahat`, `Selesai`, …).
- **Never hard-code enum labels.** Fetch from `/config/{key}` (`opts()`, `lab()` helpers in the apps);
  each enum entry carries `label` (UI) + `gloss` (English). This is decision D6 in `docs/siren.md`.
- **Status colors** live in CSS custom properties: ops injects `--st-<Status>` from its `STC` map;
  styles.css consumes `var(--c)` / `--st-*`. Keep palette tokens in CSS, not scattered inline hex.
- **Three viewports, three densities**: ops = desktop (rails + dock + map), field = phone
  (one-tap targets, small minimap), db = plain forms. A rework that unifies them should say so.
- **Login flows differ**: ops prefills `operator` / `siren-dev` (dev-only password, limit L4);
  field picks an officer; db requires role `operator`. Sessions in sessionStorage
  (`siren.session`, `siren.credentials`); `rest()` auto re-logins on 401.

## Map subsystem — do not silently break

- `createMap(container, { bounds, onRightClick })` (shared/map.js): probes `/tiles/siren.pmtiles`
  (HTTP 206 byte-range); falls back to `data/basemap.geojson` grid if absent.
- **Mouse bindings (decided 2026-12-05, verified)**: left-drag pan; **middle-drag = 3D orbit**
  (bearing + pitch); **right-click = point-assign menu** (ops only, via `onRightClick`);
  right-drag inert; built-in `dragRotate` disabled; browser contextmenu suppressed on the canvas.
  If the rework changes map controls, replace these bindings consciously, not by accident.
- **Right-click point menu (ops)**: `openCtx` / `openCtxForm` / `closeCtx` + `.ctx` CSS. Options:
  Insiden baru / Titik air baru / Pembatasan jalan → POST `/incidents`, `/water-sources`,
  `/road-restrictions` with the cursor's lat/lon. Keep the endpoint contracts if you restyle.
- **Road-name labels**: symbol layers `road-label-major` / `road-label-minor` over the PMTiles
  `roads` layer (`name` property), plus `road-labels-grid` for the fallback basemap. Font is
  `Open Sans Semibold` from the vendored glyph sheet — **no network glyph fetching**. Delete or
  mis-path the glyphs and labels vanish silently (no console error beyond a 404).
- **`mapData(state, ui)`** folds the snapshot into named GeoJSON sources (`stations`, `water`,
  `incidents`, `vehicles`, `members`, `restrictions`, `route`); `applyMap(map, data)` diff-applies
  them by JSON identity.
  - **Hard-won fix (2026-12-05):** `applyMap` writes its diff cache *only after* `setData` really
    ran. Before the style loads, `getSource()` is undefined; caching then made static sources
    (water/incidents/stations/restrictions) skip every later paint forever — dots never rendered.
    Do not reintroduce cache-before-`setData` or unconditional caching.
  - **Route semantics** (`docs/siren.md` §12): no straight-line placeholder routes; solid polyline
    only for real Valhalla geometry; estimate fallback stays dashed.
- **Dev hooks used by verification**: `globalThis.__map`, `globalThis.__openCtx`, `globalThis.__perf`
  (ops). Keep them or update the manual test recipe.

## Shared client contracts (api.js / fold)

- `rest(method, path, body)`, `text(method, path)` (plain-text report/log export), `ensureSession()`,
  `connectWS(app, token, {onEvent, onError})` — reconnect 1 s, heartbeat 30 s, sends
  `snapshot.request` with `since_event_id` on connect.
- `fold(ev)` in ops/field applies WS events onto state `S`; the snapshot shape is defined by
  `contracts/events.json`. Restyling must not rename or reshape fields `fold`/`mapData` depend on.

## Verifying a rework

- No frontend test suite exists. The 112 backend tests (`pytest backend/tests`, deterministic)
  only matter if you touch contracts or backend.
- Verify in a real browser at both widths (ops desktop, field phone). Server: `./setup.sh gamemode`.
- **Headless-testing pitfall observed in sessions**: rapid programmatic `zoomTo`/wheel cancels
  in-flight tile loads, so labels/dots look absent for a few seconds. Let the map settle before
  judging rendering (`map.isStyleLoaded()`, tile idle), or you will chase phantom bugs.

## Open questions for the rework discussion

1. Scope: restyle in place, or restructure (split the inline module scripts into files? introduce
   a build step — currently absent by design)? Include the `db` app?
2. Design language: keep the dark blueprint theme + CSS-variable palette, or new tokens?
3. Map interactions: keep middle-drag orbit / right-click menu? What touch gestures for field?
4. Labels stay Indonesian-only, or add a gloss (English) toggle driven by config `gloss` fields?
5. What happens to the dev hooks and the manual test recipe?
6. Does the rework keep the one-stylesheet-for-three-apps model, or split per app?