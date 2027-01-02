"""One tap to a working made-up hospital, on a test site only. It gets a space of its own, so nothing else changes."""
import json
import uuid
from datetime import date
from fastapi import APIRouter, Depends, HTTPException
from . import hospital, roles, visits
from .store import audit, connection, new_id, now

NAME = "Demo Hospital"
DESKS = ("reception", "cabin", "pharmacy")
# Both are in the practice hospital too: one with a history, one whose allergies nobody recorded.
PATIENTS = [("sample-1", {"full_name": "Meena Sample", "birth_date": "1980-03-12", "gender": "Female", "phone": "9876500001", "department": "General medicine", "reason": "Headache again since yesterday"}),
            ("sample-2", {"full_name": "Arjun Sample", "birth_date": "1965-11-02", "gender": "Male", "phone": "9876500002", "department": "General medicine", "reason": "Knee pain is back"})]

def _space(db, who, save_settings, settings):
    row = db.execute("SELECT t.id FROM tenants t JOIN memberships m ON m.tenant_id=t.id WHERE m.user_id=? AND m.role='owner' AND t.id=?", (who["user_id"], _id(who["user_id"]))).fetchone()
    if not row:
        db.execute("INSERT INTO tenants(id,name) VALUES (?,?)", (_id(who["user_id"]), NAME))
        db.execute("INSERT INTO memberships VALUES (?,?,'owner')", (_id(who["user_id"]), who["user_id"]))
        save_settings(db, _id(who["user_id"]), {**settings, "kind": "organisation"})
    return _id(who["user_id"])

def _id(user_id):
    """Each person has one demo hospital, so tapping twice opens the same one."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "aadhi-demo:" + user_id))

def _arrive(db, who, role, patient_id, values):
    task = next(t for t in role["tasks"] if t["id"] == "new-patient")
    reference, entry = roles.new_reference(), new_id()
    rows = [{"key": f["key"], "label": f["label"], "value": values.get(f["key"], "")} for f in task["fields"]]
    db.execute("INSERT INTO companion_entries VALUES (?,?,?,?,?,?,?,'new',?,?,?,?)",
               (entry, who["tenant_id"], role["id"], task["id"], task["title"], who["id"], json.dumps({"values": rows, "language": "en-IN", "consent": "Made-up patient", "consent_at": now()}), "", 0, reference, now()))
    visits.begin(db, who, role, db.execute("SELECT * FROM companion_entries WHERE id=?", (entry,)).fetchone(), reference)
    visit = db.execute("SELECT id FROM companion_visits WHERE entry_id=?", (entry,)).fetchone()["id"]
    if hospital.connected(db, who["tenant_id"]):
        hospital.decide(db, who["tenant_id"], visit, patient_id)

def build(account, allowed, move, profile_of, save_settings, settings):
    api = APIRouter()

    @api.post("/v1/demo")
    def start(who=Depends(account)):
        """Make or reopen the demo hospital, with this person as its doctor, and bring in two patients if nobody waits."""
        if not allowed():
            raise HTTPException(404, "The demo hospital is only on the test site")
        with connection() as db:
            db.execute("BEGIN IMMEDIATE")
            profile = profile_of(db, who)
            tenant = _space(db, who, save_settings, settings)
            move(db, who, tenant)
            who = {**who, "tenant_id": tenant, "role": "owner"}
            if not profile_of(db, who)["ready"]:
                ready = {**profile, "display_name": profile.get("display_name") or "Doctor", "ready": True}
                db.execute("INSERT INTO companion_profiles VALUES (?,?,?) ON CONFLICT(tenant_id,user_id) DO UPDATE SET body=excluded.body", (tenant, who["user_id"], json.dumps(ready)))
            have = {roles.role_of(db, tenant, r["id"])["visit"] for r in db.execute("SELECT id FROM companion_roles WHERE tenant_id=?", (tenant,)).fetchall()}
            for desk in DESKS:
                if roles.TEMPLATES[desk]["role"]["visit"] not in have:
                    roles.add(db, who, desk)
            name = profile_of(db, who)["display_name"]
            name = "Demo" if name == "Doctor" else name
            db.execute("INSERT INTO companion_doctors VALUES (?,?,?,?,'',1) ON CONFLICT(tenant_id,user_id) DO UPDATE SET on_duty=1", (tenant, who["user_id"], name if name.lower().startswith("dr") else f"Dr {name}", "DEMO-0001"))
            if hospital.available():
                db.execute("INSERT INTO companion_hospital VALUES (?,?,?) ON CONFLICT(tenant_id) DO NOTHING", (tenant, who["user_id"], now()))
            if not db.execute("SELECT 1 FROM companion_visits WHERE tenant_id=? AND status IN ('waiting','seen')", (tenant,)).fetchone():
                desk = next(r for r in (roles.role_of(db, tenant, x["id"]) for x in db.execute("SELECT id FROM companion_roles WHERE tenant_id=?", (tenant,)).fetchall()) if r["visit"] == "reception" and any(t["id"] == "new-patient" for t in r["tasks"]))
                for patient_id, values in PATIENTS:
                    _arrive(db, who, desk, patient_id, values)
            audit(db, who, "demo_opened")
        hospital.wake.set()
        return {"space": tenant}

    return api
