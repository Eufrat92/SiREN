"""Dispatch is a proposal, not a command (docs/newFinding.md item 1).

An operator assembles a crew for a *verified* report and proposes it to each involved
team's komandan. Nothing moves until the komandan answers: accepting creates the
assignment rows and moves the members to Dispatched; rejecting — with an optional reason
the operator sees — leaves everyone Standby. Only the team's komandan may answer; the
simulator answers on their behalf in game mode (siren.game).
"""
from __future__ import annotations

from typing import Any, Callable

from siren import routing as routing_mod
from siren import state as state_mod
from siren import texts
from siren.config import Config
from siren.store import Conflict, StateConflict

# emit(event_type, payload, text, *, incident_id=None, member_id=None)
Emit = Callable[..., None]


class Busy(Exception):
    """A member or vehicle is still on another active incident (HTTP 409)."""


class DispatchError(Exception):
    """Refused at the flow level (verification gate, komandan authorization).
    `status` is the HTTP status the API layer maps it to."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def crew_warnings(config: Config, store: Any, members: list[dict], vehicle_id: str | None) -> list[str]:
    """Operational warnings shown before dispatch; the UI never blocks on them (§5.5)."""
    flags = config.get("dispatch", {}) or {}
    warnings: list[str] = []
    if not vehicle_id and flags.get("warn_missing_vehicle", True):
        warnings.append(texts.warn_missing_vehicle())
    teams = {m["team_id"] for m in members}
    if len(teams) > 1 and flags.get("warn_cross_team", True):
        warnings.append(texts.warn_cross_team(len(teams)))
    if vehicle_id:
        veh = store.vehicle(vehicle_id)
        if veh["status"] != "Standby" and flags.get("warn_vehicle_in_use", True):
            warnings.append(texts.warn_vehicle_in_use(veh["name"], config.label("vehicle_status", veh["status"])))
        if veh["fuel_pct"] <= float(config.get("fuel.low_threshold_pct", 20)) and flags.get("warn_low_fuel", True):
            warnings.append(texts.warn_low_fuel(veh["name"], veh["fuel_pct"]))
    if flags.get("warn_stale_gps", True):
        for m in members:
            fresh, age = store.freshness(m["id"])
            if fresh != "live":
                warnings.append(texts.warn_stale_gps(m["name"], fresh, age))
    return warnings


def busy_members(store: Any, incident_id: str, member_ids: list[str]) -> list[str]:
    """Members already on another active incident — the same message the API returns."""
    busy = sorted(
        f"member {store.member(a['member_id'])['name']} is already dispatched to {a['incident_id']}"
        for a in store.assignments()
        if a["status"] in state_mod.ACTIVE_ASSIGNMENT
        and a["member_id"] in member_ids
        and a["incident_id"] != incident_id
    )
    return sorted(set(busy))


def team_name(store: Any, team_id: str | None) -> str:
    if not team_id:
        return "-"
    team = store.team(team_id)
    return team["name"] if team else team_id


def _request_text(config: Config, store: Any, inc: dict, req: dict) -> str:
    members = [store.member(mid)["name"] for mid in req["members"]]
    veh = store.vehicle(req["vehicle_id"])["name"] if req.get("vehicle_id") else None
    water = store.water_source(req["water_source_id"])["name"] if req.get("water_source_id") else None
    komandan = store.komandan(req["team_id"])
    return texts.dispatch_requested(
        config, inc, members, veh, water, team_name(store, req["team_id"]),
        komandan["name"] if komandan else None,
    )


def propose(config: Config, store: Any, emit: Emit, account: dict | None,
            incident_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Operator proposal: validate the report and the crew, then create one pending
    dispatch_request per involved team. No member, vehicle or incident moves yet.

    Returns {"requests", "warnings", "route"} — `route` is a preview only.
    """
    inc = store.incident(incident_id)
    if account and account.get("role") != "operator":
        raise DispatchError("only an operator can propose a dispatch", 403)
    if config.get("dispatch.require_verification", True) and not inc.get("verified_at"):
        raise DispatchError(f"incident {incident_id} is not verified yet (POST /incidents/{id}/verify)", 409)

    member_ids = list(body.get("members") or [])
    if not member_ids:
        raise Conflict("at least one member is required")
    if len(member_ids) > int(config.get("dispatch.max_members_per_assignment", 12)):
        raise Conflict("too many members in one assignment")
    busy = busy_members(store, incident_id, member_ids)
    if busy:
        raise Busy("; ".join(busy))

    members = [store.member(mid) for mid in member_ids]
    vehicle_id = body.get("vehicle_id")
    if vehicle_id:
        store.vehicle(vehicle_id)
    water_source_id = body.get("water_source_id")
    if water_source_id:
        store.water_source(water_source_id)

    warnings = crew_warnings(config, store, members, vehicle_id)

    # Preview the route without touching vehicle state: the crew departs on approval.
    route = None
    if vehicle_id:
        try:
            route = routing_mod.build_route(config, store, vehicle_id,
                                            {"lat": inc["lat"], "lon": inc["lon"]}, water_source_id)
            warnings.extend(route.get("warnings", []))
        except routing_mod.RoutingError as exc:
            warnings.append(f"route not planned: {exc}")

    requests: list[dict] = []
    for team_id, ids in sorted(_by_team(members).items()):
        komandan = store.komandan(team_id)
        if komandan is None:
            raise DispatchError(f"team {team_name(store, team_id)} has no komandan to approve dispatch", 409)
        req = store.create_dispatch_request({
            "incident_id": incident_id,
            "team_id": team_id,
            "members": ids,
            "vehicle_id": vehicle_id,
            "water_source_id": water_source_id,
            "requested_by": account["id"] if account else None,
        })
        emit("dispatch.requested", {"request": req}, _request_text(config, store, inc, req),
             incident_id=incident_id)
        requests.append(req)
    return {"requests": requests, "warnings": warnings, "route": route}


def _by_team(members: list[dict]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for m in members:
        out.setdefault(m["team_id"], []).append(m["id"])
    return out


def _authorized_komandan(config: Config, store: Any, req: dict, account: dict | None,
                         by_member: str | None) -> dict:
    """The team komandan who may answer `req`. `by_member` is the simulator's way of
    acting as that member without an account."""
    komandan = store.komandan(req["team_id"])
    if komandan is None:
        raise DispatchError(f"team {team_name(store, req['team_id'])} has no komandan", 409)
    if by_member is not None:
        if by_member != komandan["id"]:
            raise DispatchError("decision by a member who is not the komandan of that team", 403)
        return komandan
    if not account or account.get("role") != "officer":
        raise DispatchError("only the team komandan (officer) can answer a dispatch request", 403)
    if account.get("member_id") != komandan["id"]:
        raise DispatchError("this officer is not the komandan of that team", 403)
    return komandan


def decide(config: Config, store: Any, emit: Emit, account: dict | None, request_id: str,
           decision: str, reason: str | None = None, by_member: str | None = None) -> dict[str, Any]:
    """Answer a pending request. `accepted` creates the assignments and puts the crew on
    Dispatched; `rejected` keeps everyone Standby and records the operator-visible reason.

    Returns {"request", "assignments", "warnings", "route"} (assignments empty when rejected).
    """
    if decision not in ("accepted", "rejected"):
        raise ValueError("decision must be accepted or rejected")
    req = store.dispatch_request(request_id)
    if req["status"] != "pending":
        raise StateConflict(f"dispatch request {request_id} is already {req['status']}")
    komandan = _authorized_komandan(config, store, req, account, by_member)
    decided_by = account["id"] if account else None
    decided_member = by_member or (account.get("member_id") if account else None)
    inc = store.incident(req["incident_id"])

    if decision == "rejected":
        out = store.decide_dispatch_request(request_id, "rejected", decided_by, decided_member, reason)
        emit("dispatch.decided", {"request": out}, texts.dispatch_rejected(config, out, team_name(store, out["team_id"])),
             incident_id=inc["id"])
        return {"request": out, "assignments": [], "warnings": [], "route": None}

    # Approve: the crew may have become busy while the request waited, so re-check.
    member_ids = req["members"]
    busy = busy_members(store, req["incident_id"], member_ids)
    if busy:
        raise Busy("; ".join(busy))
    assignments = store.create_assignments(req["incident_id"], member_ids, req["vehicle_id"],
                                           req["water_source_id"], request_id=req["id"],
                                           created_at=req["requested_at"])
    for mid in member_ids:
        state_mod.apply_member_status(config, store, mid, "Dispatched")

    warnings = crew_warnings(config, store, [store.member(mid) for mid in member_ids], req["vehicle_id"])
    route = None
    if req["vehicle_id"]:
        try:
            route = routing_mod.build_route(config, store, req["vehicle_id"],
                                            {"lat": inc["lat"], "lon": inc["lon"]}, req["water_source_id"])
            store.update_vehicle(req["vehicle_id"], {"eta_minutes": route["total_minutes"]})
            warnings.extend(route.get("warnings", []))
        except routing_mod.RoutingError as exc:
            warnings.append(f"route not planned: {exc}")

    out = store.decide_dispatch_request(request_id, "accepted", decided_by, decided_member)
    emit("dispatch.decided", {"request": out},
         texts.dispatch_accepted(config, out, team_name(store, out["team_id"])),
         incident_id=inc["id"], member_id=decided_member)
    updated = [a for a in store.assignments(req["incident_id"]) if a["status"] in state_mod.ACTIVE_ASSIGNMENT]
    emit("assignment.updated", {"incident_id": inc["id"], "assignments": updated,
                                "vehicle_id": req["vehicle_id"], "water_source_id": req["water_source_id"],
                                "request_id": req["id"]},
         texts.dispatch_sent(config, inc, store.vehicle(req["vehicle_id"])["name"] if req["vehicle_id"] else None,
                             [store.member(mid)["name"] for mid in member_ids],
                             store.water_source(req["water_source_id"])["name"] if req["water_source_id"] else None,
                             len(member_ids)),
         incident_id=inc["id"], member_id=decided_member)
    for mid in member_ids:
        row = store.member(mid)
        emit("member.status", {"member_id": row["id"], "status": row["status"], "incident_id": inc["id"]},
             texts.member_status(config, row), incident_id=inc["id"], member_id=decided_member)
    inc_row = store.incident(req["incident_id"])
    emit("incident.updated", {"incident_id": inc["id"], "status": inc_row["status"], "incident": inc_row},
         texts.incident_updated(config, inc_row), incident_id=inc["id"], member_id=decided_member)
    return {"request": out, "assignments": updated, "warnings": warnings, "route": route}


def withdraw(config: Config, store: Any, emit: Emit, account: dict | None, request_id: str) -> dict[str, Any]:
    """The operator cancels their own proposal before the komandan answers."""
    if not account or account.get("role") != "operator":
        raise DispatchError("only an operator can withdraw a dispatch request", 403)
    req = store.dispatch_request(request_id)
    if req["status"] != "pending":
        raise StateConflict(f"dispatch request {request_id} is already {req['status']}")
    out = store.withdraw_dispatch_request(request_id, account["id"])
    emit("dispatch.withdrawn", {"request": out}, texts.dispatch_withdrawn(config, out),
         incident_id=req["incident_id"])
    return {"request": out}
