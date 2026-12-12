# SiREN — spec, decisions, open questions

**Provenance note (2026-12-05).** This file was referenced by `README.md` and `docs/blackbox.md`
but did not exist in this fork's working tree (`docs/` is gitignored; the original was never
committed here). Reconstructed from: repo code + contracts, `README.md`, `docs/blackbox.md`,
`docs/newFinding.md`, and session work up to 2026-12-05. The original D1–D10 decision text is
**unrecoverable** — only code-comment references survive (D4, D6); they are listed in §12 with
their surviving meaning. Anything not verifiable from the repo is marked `[INFERENCE]`.

## 1. Product

**Si**liwangi + **REN**. Fire-brigade response & dispatch: receive a fire report, decide who gets
sent where — crews, truck, water source, route, ETA — then track them in real time. Radio and
phone stay the emergency channel; SiREN never becomes the only dispatch path (limit L1).

| Screen | Who | What |
| --- | --- | --- |
| `/ops` | operator (laptop) | create/verify incidents, pick crew + water, dispatch (komandan-approved), verify restrictions, watch GPS pings, right-click map to pin new points |
| `/field` | petugas (phone) | assignment view, GPS ping loop, one-tap status transitions, water level, impassable-road reports |
| `/db` | operator only | master-data GUI: accounts, members, vehicles (no map) |

UI copy Bahasa Indonesia; enum **values** are Indonesian operational names
(`Baru`, `Dispatched`, `EnRoute`, `OnScene`, `Returning`, `IsiUlang`, `Istirahat`, `Selesai`);
`label` = UI string, `gloss` = English explanation (contracts/config.yaml).

## 2. Architecture

- **One FastAPI process** serves REST + WebSocket hub + static apps + PMTiles byte-range (`/tiles/{name}`, HTTP 206). No separate services required for dev.
- **Contracts-first**: `contracts/openapi.yaml`, `contracts/events.json` + `events.md`,
  `contracts/db.sql`, `contracts/config.yaml` are source of truth. UI fetches enum labels from
  `/config/{key}`; nothing hard-coded (decision D6 per code comment in ops).
- **Wire format**: snake_case JSON, positions `{lat, lon}`, WS envelope
  `{id, type, ts, v, payload}`; illegal transitions → HTTP 409 with the allowed list.
- **One repo, one database per device**: SQLite at `.sandbox/data/siren.sqlite` (never
  committed); seed loads only into a fresh DB. `gamemode` uses a scratch `.sandbox/data/game.sqlite`
  wiped on every start.
- **Everything installs under `.sandbox/`** (repo rule attributed to `docs/rules.md`, which is
  missing in this fork; rule restated in README + blackbox). Heavy builds run `nice` with capped `-j`.

## 3. Contracts inventory

`contracts/config.yaml` top-level keys (enum + tuning source of truth):
`auth`, `roles_member`, `vehicle_types`, `vehicle_status`, `member_status`, `incident_level`,
`dispatch_request_status`, `incident_status`, `assignment_status`, `transitions`, `water_level`,
`water_source_types`, `water_source_status`, `restriction_reason`, `restriction_status`,
`restriction_kinds` `[point, line, polygon]`, `restriction_affects` `[truck, motorbike, patrol_car, all]`,
`game_speed` `[8, 16, 32, 64]`, `app`, `game`, `position`, `geodata`, `routing`, `water`, `fuel`,
`dispatch`, `reporter_link`, `stats`.

REST surface (backend/siren/api.py, ~57 routes): auth (`/auth/login`, `/auth/refresh`), accounts,
members, teams, vehicles + fuel/refill/water-level, vehicle-profiles, water-sources, incidents
(+ `/{id}/verify`, `/{id}/dispatch-requests`, `/{id}/reporter-link`, `/{id}/report`), assignments,
dispatch-requests (+ `/{id}/decision`), road-restrictions (+ `/{id}/verify`), routing
(`/routing/route`, `/routing/water-source-options`), reporter (`/reporter/{token}/location`),
game (`/game/incident`, `/game/state`), `/stats/today`, `/snapshot`, `/log`, `/log/text`,
`/reset-operations`, `/config` + `/config/{key}` (PUT operator-only), `/tiles/{name}`.

Events (contracts/events.json): `snapshot`, `incident.created/updated`, `assignment.updated`,
`dispatch.requested/decided/withdrawn`, `member.status/position/updated`, `vehicle.water_level/fuel/updated`,
`team.updated`, `restriction.reported/updated`, `waterSource.updated`, `config.updated`,
`account.updated`, `ops.reset`. WS also carries client→server `position.ping`, `status.set`,
`heartbeat`, `snapshot.request` (replays via `events_since` when the gap is covered, else full snapshot).

## 4. Backend modules (`backend/siren/`)

- **config.py** — `Config` view of config.yaml: `get/replaced/enum_values/entry/label/gloss/validate/transitions/can_transition/next_action/levels/level_label/validate_level/freshness`; `ConfigError` with allowed list.
- **geo.py** — haversine, polyline, `bbox_from_station`, `point_in_ring`, `point_to_segment`, `distance_to_line`, `normalize_geometry`, `affects`, `is_expired`, `blocks`.
- **state.py** — dispatch state machine: `check()` (config-driven, `TransitionError` + allowed list), `recompute_incident` (strongest active assignment → incident status), `recompute_vehicle`, `apply_member_status` (cascades; `RELEASE_STATUSES` withdraw assignments); `MEMBER_TO_INCIDENT`/`MEMBER_TO_VEHICLE`; `INCIDENT_RANK`/`VEHICLE_RANK`.
- **restrictions.py** — `selection()` (verified, not expired, vehicle-type applicable), `sample_leg`, `crossing()` (estimate-mode detection).
- **routing.py** — `COSTING_BY_TYPE` (truck→truck, motorbike→motorcycle, patrol_car→auto), `estimate_leg` (haversine × detour factor), `costing_for` (D4: costing locked from VehicleProfile), `access_point`, `_decode_shape`, `build_route` (Valhalla `/route` with restriction penalty; estimate fallback), water-source-options matrix (A vehicle→source, B source→incident, cached 30 s).
- **water.py** — `estimated_level` (pump flow × minutes, discrete level drops), `tick` (estimate readings while IsiUlang/OnScene).
- **store.py** — SQLite mirror of `contracts/db.sql`: schema init/migration, `load_seed` (idempotent), `sync_config_tables`, CRUD all entities, `record_ping`, `water_state/record_water_level`, `record_event`, `snapshot()`, `events_since`, `reset_operations`, `freshness`, `expire_overdue`, `active_restrictions`, `stats_today`. Geometry as JSON text; distances in Python.
- **texts.py** — Indonesian event-log sentences (`incident_created`, `dispatch_sent`, `member_status`, `water_level`, `restriction_reported`, `warn_*`).
- **timeutil.py** — UTC ISO-8601 helpers.
- **dispatch.py** *(untracked, new)* — dispatch-request queue: operator proposes (members + vehicle + water) → request per team; komandan (officer bound to that team) accepts/declines with optional reason; accept creates assignments, decline stops that request (newFinding item 1).
- **report.py** *(untracked, new)* — plain-text report/log export for other agencies (`/log/text`), newFinding item 3.
- **api.py** — routes per §3; in-memory `ACCESS_TOKENS`/`REFRESH_TOKENS`; `dispatch_warnings()` (missing vehicle / cross-team / in-use / low fuel / stale GPS); `water_loop` background task (60 s pump-estimate tick); `_account(request, role=…)` guard.
- **ws.py** — `Hub`: `/ws`, envelope, coalesced `member.position` (2 s min interval), `snapshot.request`, `position.ping`, `status.set` (officer may only set own status), heartbeat; `_emit_status` mirrors REST broadcasts.
- **game.py** — `GameClock` (virtual clock scaled by `game.speed`), `Simulator` (synthetic reporters, officer movement along route geometry, water consumption, restriction reports; deterministic with seed).
- **main.py** — `build_app()`: env (`SIREN_DB`, `SIREN_CONFIG`, `SIREN_MODE`, `VALHALLA_URL`, `SIREN_ROUTING_PROVIDER`, `SIREN_HOST`, `SIREN_PORT`), game-mode scratch-DB wipe, GameClock, Store, Hub, Simulator, static mounts (ops/field/db/shared/vendor/data/tiles), `run()` uvicorn entry.

## 5. Domain rules

- **Incident lifecycle**: report → operator verify (`/incidents/{id}/verify`) → operator proposes crew
  (`POST /incidents/{id}/dispatch-requests`) → each team's **komandan** accepts/declines
  (`/dispatch-requests/{id}/decision`, optional reason box) → accepted = assignments created;
  declined = that request stops. `Baru` → `Dispatched` → `EnRoute` → `OnScene` → `Returning` → `Selesai`/`Dibatalkan` per config `transitions`.
- **Incident level** `Rendah`/`Menengah`/`Tinggi` assigned manually by operator (newFinding item 2); UI-only colors in ops `STC`.
- **Status cascades**: member status drives assignments/vehicle/incident recompute; leaving a status releases (withdraws).
- **Water**: options matrix ranked per vehicle; pump-estimate water levels tick while IsiUlang/OnScene; refill via `/vehicles/{id}/refill-done`; gauges air + bensin on ops vehicle cards.
- **Restrictions**: reported by field/ops (point/line/polygon), operator-verified (L2 — OSM lacks width tags), affect vehicle types, expire by config; verified+active ones penalize routing.
- **Freshness**: position age → `live`/stale; stale GPS warns at dispatch.
- **Game simulator**: virtual clock ×8/16/32/64; synthetic reporters + officer movement; `/game/incident` spawns a report; mock toggle in real mode.

## 6. Apps (`apps/`)

- **ops/index.html** (~806 lines) — header (logo, tabs, game speed, KPI strip, clock); left/right rails (team cards), center map (`#map`, `#tl` toggles, `#zm`, `#lgd` legend, `#dc` dispatch card), bottom dock tabs: Insiden / Rekomendasi air / Pembatasan jalan / Titik / Statistik / Log kejadian. Dispatch flow: select incident → pick members → `pickVeh()` → `refreshReco()` → `fetchPreview()` → `send()`. **Right-click on map** → context menu `openCtx` (Insiden baru / Titik air baru / Pembatasan jalan — POST `/incidents`, `/water-sources`, `/road-restrictions` at cursor coords) via `createMap` hook `onRightClick`. **Mouse**: middle-drag = 3D orbit (bearing+pitch), right-click = point menu, right-drag inert, left-drag pan. Plain-text log modal with "Salin". Dev hooks: `globalThis.__perf`, `__map`, `__openCtx`.
- **field/index.html** — phone layout: GPS status bar (live/stale/offline + Wake Lock), `#who`, `#stat`, `#incinfo`, mini-map `#fmap`, crew chips, big next-transition button, water sheet, road-report button. Ping loop 1 s: `navigator.geolocation` with jitter fallback → `position.ping` over WS. Login: pick officer + password.
- **db/index.html** — operator-only master-data GUI: accounts (role, password, optional member link), members, vehicles (free name, plat optional, type truck/motorbike/patrol_car). Deleting a dispatched member/vehicle refused; passwords hashed, never returned.
- **shared/api.js** — `siren.session`/`siren.credentials` in sessionStorage; `login()`, `rest()` (bearer, auto re-login on 401), `text()`, `ensureSession()` (probe `/auth/refresh`), `connectWS()` (heartbeat 30 s, reconnect 1 s, `snapshot.request` with `since_event_id`).
- **shared/map.js** — `createMap(container, {bounds, onRightClick})`: bbox from `/config/geodata.bbox`; `realBasemap()` probes `/tiles/siren.pmtiles` (range request, `PMT` magic) → pmtiles vector source with protomaps layers + label symbols `road-label-major`/`road-label-minor`; else synthetic grid from `/data/basemap.geojson` with `road-labels-grid`. Glyphs vendored at `/vendor/glyphs/` (Open Sans Semibold, pbf ranges 0–511). Mouse rebind block (middle-drag orbit, right-click hook, `dragRotate` disabled, contextmenu suppressed). `mapData(state, ui)` folds snapshot → GeoJSON. `applyMap(map, data)` skips unchanged-JSON sources; **cache written only after `setData` really ran** (pre-style-load `getSource()` is undefined; caching then skipped static sources forever — fixed 2026-12-05) + 250 ms retry while sources are missing.
- **Road-name labels** (2026-12-05): `text-field: ['get','name']` on pmtiles `roads` (`kind` major_road/minor_road), minor from zoom 11; verified rendering on ops + field with real OSM names ("Jalan Insinyur Haji Juanda" etc.).

## 7. Map & geodata pipeline

- bbox = station ± radius from `contracts/config.yaml geodata.bbox` (`bbox_from_station`).
- **Basemap**: `scripts/osm_crop.py`/`osm_crop.cpp` (libosmium streaming crop) → Geofabrik
  `indonesia-latest.osm.pbf` → `scripts/tiles_build.sh` (protomaps extract `--bbox --maxzoom=14`)
  → `.sandbox/data/tiles/siren.pmtiles` → served `/tiles/{name}` byte-range 206. Tile `roads`
  layer carries OSM `name`/`kind`/`kind_detail`.
- **Routing**: `scripts/valhalla_build.sh` (mjolnir tiles + admins + optional timezones) →
  Valhalla service 127.0.0.1:8081; `valhalla_keep.sh` restart loop (L5). Without it routing
  falls back to `estimate` (dashed preview routes; solid only for real Valhalla geometry).
- **Fallback basemap**: `/data/basemap.geojson` synthetic grid when the pmtiles probe fails.

## 8. Install & run

- `./setup.sh -init` — venv `.sandbox/py` + backend deps; apt report (never sudo); Valhalla
  compile; `osm_bbox` compile (headers vendored from PyPI osmium sdist); OSM pbf (~1.7 GB,
  `--skip-osm`); routing tiles; PMTiles; cloudflared per-arch; pytest smoke. `--dry-run`, `--no-tests`.
- Modes: `gamemode` (scratch DB, localhost:8094, opens /ops), `realmode` (+ Valhalla :8081 +
  cloudflared quick tunnel, prints public URL, `/field/` for phones), `database` (no Valhalla, opens /db).
  Flags `--fresh` (archive DB to `.sandbox/data/archive/` + `reset_operations`), `--no-browser`.
  Env `THREADS` (build parallelism), `PORT` (default 8094), `SIREN_ARCH`.
- **Protobuf pin**: Valhalla 3.9.3 SIGSEGVs on repeat `/route` with newer protobuf;
  `valhalla_compile.sh` builds 3.21.12 into `.sandbox/deps-pb` + `valhalla_service.pb321` when the
  system version differs; `setup.sh`/`valhalla_keep.sh` prefer the `.pb321` variant.
- Ctrl+C stops server + tunnel + Valhalla; launcher refuses a busy port.

## 9. Data & seed

- `seed/`: HQ "Pos Damkar Tasikmalaya" (`st1`, −7.31192, 108.19916); teams Regu 1 (`t1`, #ff9f68) /
  Regu 2 (`t2`, #c4a1ff); accounts operator + 6 officers (a.asep…f.fajar, `siren-dev`); members
  A–F (komandan/pompa_operator/pemadam across t1/t2); vehicles v1–v4 (Truk 1/2, Mobil Patroli 1, Motor Damkar 1);
  profiles vp_truck/vp_moto/vp_patrol (truck dims are ASSUMPTION placeholders); water sources
  OSM-generated, all `notes: "OSM placeholder, needs field survey"`; restrictions r1 (flood polygon,
  verified) / r2 (narrow point, pending); incidents I-25 (Selesai) / I-27 (Baru).
- Per-device DB; logins always match the DB they live in. `--fresh` / `/reset-operations` clears the
  operational day (incidents/assignments/log; crew back to Standby; accounts + vehicles survive).

## 10. Tests

`.sandbox/py/bin/python -m pytest backend/tests` — 112 deterministic tests (injected clock,
estimate provider, SQLite in temp dir): test_api (auth/role/CRUD/busy guards/config operator-only/snapshot shape/water CRUD),
test_domain (transitions + allowed list, cascades, release/recompute), test_game (mock toggle,
deterministic spawn, lifecycle, fuel burn/refill, freshness, crew movement, restriction reports),
test_geodata (bbox, seed positions, placeholders flagged), test_store (schema repeatable, seed
idempotent, CRUD, migration). `fake_store.py` in-memory fake.

## 11. Known limits & gaps

- **L1** notifications never the only dispatch path (radio/phone fallback).
- **L2** restriction verification is operator-side (OSM lacks road-width tags).
- **L3** Valhalla graph builds are memory-hungry (free RAM, `nice`).
- **L4** dev password `siren-dev` local-only; rotate before public tunnel sessions.
- **L5** pinned Valhalla SIGSEGVs probabilistically under RAM pressure; keep-loop restarts it; routing falls back to `estimate` with a warning; production routing belongs on the VPS.
- **Gaps**: `infra/` compose never executed — `backend/Dockerfile` missing, npm absent (no `dist/`
  builds though the Caddyfile references `../apps/*/dist`), docker/podman absent on this machine.
  `docs/siren.md` (this file, until now) and `docs/rules.md` missing in this fork. `docs/newUI` is an empty file.

## 12. Decisions

Original D1–D10 text is lost; surviving code-comment references:
- **D4** — routing costing locked from the VehicleProfile (`costing_for`).
- **D6** — enum labels fetched from `/config/{key}`, never hard-coded in UI.
- **§Map route semantics** (referenced in ops comment) — no straight-line placeholder routes; solid
  polyline only for real Valhalla geometry, estimate fallback stays dashed.

Design decisions observable in the code/session (recorded here as the decision log):
- Contracts-first; snake_case wire; 409-with-allowed-list on illegal transitions.
- Indonesian enum values; Bahasa UI copy; English developer-facing errors.
- One database per device; seed only into fresh DBs; gamemode scratch wipe.
- Dispatch requires komandan approval per team (newFinding item 1), optional decline reason stops the request.
- Incident levels assigned manually by operator (newFinding item 2).
- Plain-text log export for inter-agency reports (newFinding item 3).
- Self-hosted PMTiles basemap with byte-range serving; MapLibre + glyphs vendored (works offline).
- Mouse binding (2026-12-05): middle-drag = camera orbit, right-click = point-assign menu, right-drag inert.
- `applyMap` payload cache only after `setData` succeeded (2026-12-05 fix).

## 13. Open questions / future work

- Production routing host (VPS) per L5; Valhalla stability under dev-laptop RAM.
- Water sources need field survey (seed notes); road-width verification remains manual (L2).
- Infra stack unrun: Dockerfile + dist builds + compose execution outstanding.
- Decide whether to reconstruct or retire the original D-numbering (text lost).
- Account rotation procedure before any public tunnel session (L4).

## 14. Working-tree state (2026-12-05, uncommitted)

Modified vs HEAD: `apps/{db,field,ops}/index.html`, `apps/shared/{api,map,styles}.js|css`,
`backend/siren/{api,config,game,store,texts,ws}.py`, `backend/tests/{test_api,test_game,test_store}.py`,
`contracts/{config.yaml,db.sql,events.json,events.md,openapi.yaml}`, `seed/incidents.json`.
Untracked: `apps/vendor/glyphs/`, `backend/siren/dispatch.py`, `backend/siren/report.py`, `backend/uv.lock`.
Attribution: prior sessions implemented newFinding items (dispatch queue, levels, text log) and the
2026-12-05 session added road-name labels + glyphs, the mouse rebind / right-click rewire, and the
`applyMap` fix. Two test rows remain in the gamemode scratch DB (`game.sqlite`): water source
"Hidrants uji klik-kanan" and incident I-210 — wiped on the next `gamemode` start.
The dev server on :8094 was stopped on 2026-12-05 at the user's request.

## 15. Session history

Per-session work log: `docs/blackbox.md` (gitignored, local). Feature-request source: `docs/newFinding.md`.