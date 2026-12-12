"""Plain-text operational output (docs/newFinding.md item 3).

Two shapes, both pure text so an operator can paste them into another agency's report or
a messaging app: `/log/text` (the running event log) and `/incidents/{id}/report` (one
dispatch report: who was sent, where, when, on what vehicle, and how the komandan answered).

Indonesian labels always come from config; timestamps are rendered in `report.timezone`.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from siren.config import Config


def timezone_of(config: Config) -> ZoneInfo:
    name = config.get("report.timezone") or "UTC"
    try:
        return ZoneInfo(name)
    except Exception:
        return ZoneInfo("UTC")


def stamp(iso: str | None, tz: ZoneInfo) -> str:
    """ISO timestamp -> 'YYYY-MM-DD HH:MM' in the report timezone."""
    if not iso:
        return "-"
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        return str(iso)
    return dt.astimezone(tz).strftime("%Y-%m-%d %H:%M")


def _label(config: Config, group: str, value: Any, missing: str = "-") -> str:
    if value is None or value == "":
        return missing
    try:
        return config.label(group, value)
    except Exception:
        return str(value)


def _row(store: Any, method: str, id_: str | None) -> dict | None:
    """Fetch an entity by id without exploding on a dangling reference."""
    if not id_:
        return None
    try:
        return getattr(store, method)(id_)
    except Exception:
        return None


def log_text(store: Any, config: Config, incident_id: str | None = None,
             limit: int = 200) -> str:
    """The event log, oldest first. incident_id narrows it to one incident."""
    tz = timezone_of(config)
    rows = sorted(store.event_log(limit=limit, incident_id=incident_id), key=lambda r: r["ts"])
    scope = f"insiden {incident_id}" if incident_id else "semua insiden"
    lines = [
        f"LOG OPERASI SiREN — {scope}",
        f"ditulis {stamp(store.now_iso(), tz)} ({config.get('report.timezone') or 'UTC'})",
        "",
    ]
    if not rows:
        lines.append("(belum ada catatan)")
    for row in rows:
        actor = f" · {row['actor']}" if row.get("actor") else ""
        lines.append(f"{stamp(row['ts'], tz)}  {row['text']}{actor}")
    return "\n".join(lines) + "\n"


def incident_report(store: Any, config: Config, incident_id: str) -> str:
    """One dispatch report for an incident: facts, crew, answer trail, per-incident log."""
    tz = timezone_of(config)
    inc = store.incident(incident_id)
    verified = inc.get("verified_at")
    verifier = _row(store, "account", inc.get("verified_by"))

    lines = [f"LAPORAN OPERASI SiREN — {inc['id']}", ""]
    lines.append(f"Insiden       : {inc['type']}")
    lines.append(f"Tingkat       : {_label(config, 'incident_level', inc.get('level'), 'belum ditentukan')}")
    lines.append(f"Status        : {_label(config, 'incident_status', inc['status'])}")
    lines.append(f"Lokasi        : {inc.get('address') or 'tanpa alamat'} "
                 f"({inc['lat']:.6f}, {inc['lon']:.6f})")
    lines.append(f"Pelapor       : {inc.get('reporter_name') or '-'}")
    lines.append(f"Masuk         : {stamp(inc.get('created_at'), tz)}")
    lines.append(f"Diverifikasi  : {stamp(verified, tz)}"
                 + (f" oleh {verifier['username']}" if verifier else ""))
    if inc.get("dispatched_at"):
        lines.append(f"Diberangkatkan: {stamp(inc['dispatched_at'], tz)}")
    if inc.get("arrived_at"):
        lines.append(f"Tiba di lokasi : {stamp(inc['arrived_at'], tz)}")
    if inc.get("finished_at"):
        lines.append(f"Selesai        : {stamp(inc['finished_at'], tz)}")
    if inc.get("cancelled_at"):
        lines.append(f"Dibatalkan     : {stamp(inc['cancelled_at'], tz)}")
    if inc.get("description"):
        lines.append(f"Keterangan     : {inc['description']}")

    assignments = [a for a in store.assignments(incident_id)]
    requests = store.dispatch_requests(incident_id=incident_id)

    lines += ["", "PENUGASAN"]
    if not assignments and not requests:
        lines.append("  belum ada penugasan")
    groups: dict[str | None, list[dict]] = {}
    for a in assignments:
        groups.setdefault(a.get("request_id"), []).append(a)
    order = [r["id"] for r in reversed(requests)]
    keys = [k for k in order if k in groups] + [k for k in groups if k not in order]
    for key in keys:
        rows = groups[key]
        req = _row(store, "dispatch_request", key)
        lines.append(f"  Regu {_team_of(store, req)}" if req else "  Penugasan langsung")
        veh = _row(store, "vehicle", rows[0].get("vehicle_id"))
        water = _row(store, "water_source", rows[0].get("water_source_id"))
        if veh:
            eta = veh.get("eta_minutes")
            plate = veh.get("plate") or "tanpa nopol"
            lines.append(f"    Kendaraan : {veh['name']} ({plate}"
                         + (f", ETA {eta:.0f} menit)" if eta else ")"))
        if water:
            lines.append(f"    Air       : {water['name']}")
        for a in rows:
            member = _row(store, "member", a["member_id"])
            role = _label(config, "roles_member", member.get("role") if member else None, "")
            status = _label(config, "member_status", member.get("status") if member else a["status"])
            name = member["name"] if member else a["member_id"]
            lines.append(f"    - {name}" + (f" ({role})" if role else "") + f" — {status}")

    # Requests that never produced assignments: still waiting, refused, or cancelled.
    answered = {a.get("request_id") for a in assignments}
    for req in reversed(requests):
        if req["id"] in answered:
            continue
        names = [(_row(store, "member", mid) or {}).get("name") or mid for mid in req["members"]]
        lines.append(f"  Pengajuan {_label(config, 'dispatch_request_status', req['status'])} "
                     f"— Regu {_team_of(store, req)}: {len(names)} anggota ({', '.join(names)})")
        if req["status"] == "pending":
            komandan = store.komandan(req["team_id"])
            lines.append(f"    menunggu jawaban {komandan['name'] if komandan else 'komandan'}"
                         + (f" sejak {stamp(req['requested_at'], tz)}" if req.get("requested_at") else ""))
        elif req.get("decided_at"):
            lines.append(f"    dijawab {stamp(req['decided_at'], tz)} oleh {req.get('decided_by') or '-'}")
        if req.get("reason"):
            lines.append(f"    alasan      : {req['reason']}")

    lines += ["", "CATATAN Kejadian"]
    rows = sorted(store.event_log(limit=200, incident_id=incident_id), key=lambda r: r["ts"])
    if not rows:
        lines.append("  (tidak ada catatan untuk insiden ini)")
    for row in rows:
        actor = f" · {row['actor']}" if row.get("actor") else ""
        lines.append(f"  {stamp(row['ts'], tz)}  {row['text']}{actor}")
    return "\n".join(lines) + "\n"


def _team_of(store: Any, req: dict | None) -> str:
    if not req:
        return "-"
    team = _row(store, "team", req.get("team_id"))
    return team["name"] if team else str(req.get("team_id"))
