"""People who work with the records of a role, and the alerts they must see.

Owners and admins see every role. A member sees only the roles they were given.
"""
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from . import brain
from .store import audit, connection, new_id, now

REPEAT_SECONDS, KEEP_DAYS = 120, 30

def may_see(db, who, role_id):
    return who["role"] in ("owner", "admin") or bool(db.execute(
        "SELECT 1 FROM companion_access WHERE tenant_id=? AND user_id=? AND role_id=?", (who["tenant_id"], who["user_id"], role_id)).fetchone())

def visible(db, who):
    """The roles this person may see, oldest first."""
    rows = db.execute("SELECT id,body FROM companion_roles WHERE tenant_id=? ORDER BY created_at,id", (who["tenant_id"],)).fetchall()
    return [r for r in rows if may_see(db, who, r["id"])]

def raise_alert(db, who, text):
    """Tell staff that someone at a role's device may need help. What was said is not stored here."""
    kind = "crisis" if brain.CRISIS.search(text) else "emergency" if brain.EMERGENCY.search(text) else None
    if not kind or not who["role_id"]:
        return
    db.execute("DELETE FROM companion_alerts WHERE created_at<?", (now() - KEEP_DAYS * 86400,))
    # One person answering several questions is one alert, until somebody has seen it.
    if db.execute("SELECT 1 FROM companion_alerts WHERE device_id=? AND kind=? AND seen_at IS NULL AND created_at>?", (who["id"], kind, now() - REPEAT_SECONDS)).fetchone():
        return
    alert = new_id()
    db.execute("INSERT INTO companion_alerts VALUES (?,?,?,?,?,?,NULL,NULL)", (alert, who["tenant_id"], who["role_id"], who["id"], kind, now()))
    audit(db, who, "alert_raised", alert)

class Access(BaseModel):
    role_ids: list[Annotated[str, Field(max_length=64)]] = Field(max_length=50)

def build(account, manager, load_role):
    api = APIRouter()

    @api.get("/v1/org/team")
    def team(who=Depends(manager)):
        with connection() as db:
            people = db.execute("SELECT u.id,u.email,m.role FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.tenant_id=? ORDER BY u.email", (who["tenant_id"],)).fetchall()
            given = db.execute("SELECT user_id,role_id FROM companion_access WHERE tenant_id=?", (who["tenant_id"],)).fetchall()
            return {"people": [{**dict(p), "role_ids": [g["role_id"] for g in given if g["user_id"] == p["id"]]} for p in people]}

    def member(db, who, user_id):
        row = db.execute("SELECT role FROM memberships WHERE tenant_id=? AND user_id=?", (who["tenant_id"], user_id)).fetchone()
        if not row:
            raise HTTPException(404, "Person not found")
        if row["role"] != "member":
            raise HTTPException(409, "Owners and admins always see every role")

    @api.put("/v1/org/team/{user_id}/access", status_code=204)
    def give_access(user_id: str, body: Access, who=Depends(manager)):
        with connection() as db:
            member(db, who, user_id)
            wanted = sorted(set(body.role_ids))
            for role_id in wanted:
                load_role(db, who["tenant_id"], role_id)  # 404 unless it belongs to this organisation
            db.execute("DELETE FROM companion_access WHERE tenant_id=? AND user_id=?", (who["tenant_id"], user_id))
            for role_id in wanted:
                db.execute("INSERT INTO companion_access VALUES (?,?,?)", (who["tenant_id"], user_id, role_id))
            audit(db, who, "access_changed", user_id)
        return Response(status_code=204)

    @api.delete("/v1/org/team/{user_id}", status_code=204)
    def remove_person(user_id: str, who=Depends(manager)):
        """Ends someone's access at once, and deletes what they kept in this space for themselves."""
        with connection() as db:
            member(db, who, user_id)
            key = (who["tenant_id"], user_id)
            db.execute("DELETE FROM companion_turns WHERE session_id IN (SELECT id FROM companion_sessions WHERE tenant_id=? AND user_id=?)", key)
            for table in ("companion_sessions", "companion_memories", "companion_reminders", "companion_access", "companion_pairings", "companion_devices", "companion_profiles", "memberships"):
                db.execute(f"DELETE FROM {table} WHERE tenant_id=? AND user_id=?", key)
            audit(db, who, "person_removed", user_id)
        return Response(status_code=204)

    @api.get("/v1/desks")
    def desks(who=Depends(account)):
        with connection() as db:
            waiting = {r["role_id"]: r["n"] for r in db.execute("SELECT role_id,COUNT(*) AS n FROM companion_entries WHERE tenant_id=? AND status='new' GROUP BY role_id", (who["tenant_id"],))}
            return {"desks": [{"id": r["id"], "name": load_role(db, who["tenant_id"], r["id"])["name"], "waiting": waiting.get(r["id"], 0)} for r in visible(db, who)]}

    @api.get("/v1/alerts")
    def alerts(who=Depends(account)):
        with connection() as db:
            names = {r["id"]: load_role(db, who["tenant_id"], r["id"])["name"] for r in visible(db, who)}
            rows = db.execute("SELECT id,role_id,kind,created_at FROM companion_alerts WHERE tenant_id=? AND seen_at IS NULL ORDER BY created_at DESC,id", (who["tenant_id"],)).fetchall()
            return {"alerts": [{**dict(r), "desk": names[r["role_id"]]} for r in rows if r["role_id"] in names]}

    @api.post("/v1/alerts/{alert_id}/seen", status_code=204)
    def seen(alert_id: str, who=Depends(account)):
        with connection() as db:
            row = db.execute("SELECT role_id FROM companion_alerts WHERE id=? AND tenant_id=?", (alert_id, who["tenant_id"])).fetchone()
            if not row or not may_see(db, who, row["role_id"]):
                raise HTTPException(404, "Alert not found")
            if db.execute("UPDATE companion_alerts SET seen_by=?,seen_at=? WHERE id=? AND seen_at IS NULL", (who["user_id"], now(), alert_id)).rowcount:
                audit(db, who, "alert_seen", alert_id)
        return Response(status_code=204)

    return api
