"""One patient's visit, passed from reception to the doctor on duty to the pharmacy and back.

Aadhi carries the visit. It never suggests a medicine, a dose or a diagnosis, and nothing
reaches the pharmacy until a doctor has approved it. Each desk sees only what it needs.
"""
from datetime import date
from typing import Annotated
import json
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from . import hospital, language, staff
from .store import audit, connection, new_id, next_id, now

DAY = 86400
WAITING, SEEN, SENT, READY, DONE = "waiting", "seen", "sent", "ready", "done"
EMPTY = {"notes": "", "advice": "", "medicines": [], "approved": None, "withdrawn": []}

class Medicine(BaseModel):
    name: str = Field(default="", max_length=120)  # both are required once the doctor approves
    use: str = Field(default="", max_length=160)
    days: str = Field(default="", max_length=40)

class Plan(BaseModel):
    version: int
    notes: str = Field(default="", max_length=5000)
    advice: str = Field(default="", max_length=2000)
    medicines: list[Medicine] = Field(default=[], max_length=30)

class Words(BaseModel):
    text: Annotated[str, Field(min_length=1, max_length=500)]

class Doctor(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=80)]
    registration: Annotated[str, Field(min_length=2, max_length=60)]
    department: str = Field(default="", max_length=80)

class Duty(BaseModel):
    on: bool

class Handover(BaseModel):
    user_id: str = Field(max_length=64)

# ---------- moving a visit ----------

def _doctors(db, tenant):
    waiting = {r["doctor_id"]: r["n"] for r in db.execute("SELECT doctor_id,COUNT(*) AS n FROM companion_visits WHERE tenant_id=? AND status IN ('waiting','seen') GROUP BY doctor_id", (tenant,))}
    rows = db.execute("SELECT user_id,name,registration,department,on_duty FROM companion_doctors WHERE tenant_id=? ORDER BY name,user_id", (tenant,))
    return [{**dict(r), "on_duty": bool(r["on_duty"]), "waiting": waiting.get(r["user_id"], 0)} for r in rows]

def _choose(db, tenant, values):
    """The doctor on duty for what was asked, then one who sees everyone, then anyone. The shortest queue wins."""
    duty = [d for d in _doctors(db, tenant) if d["on_duty"]]
    asked = " ".join(v["value"].lower() for v in values if v["key"] in ("department", "doctor"))
    match = [d for d in duty if asked and (d["department"] and d["department"].lower() in asked or d["name"].lower().removeprefix("dr").strip(". ") in asked)]
    fits = match or [d for d in duty if not d["department"]] or duty
    return min(fits, key=lambda d: d["waiting"], default=None)

def tell(db, tenant, visit_id, audience, kind):
    """One open notice of a kind is enough for each audience."""
    if not db.execute("SELECT 1 FROM companion_notices WHERE visit_id=? AND audience=? AND kind=? AND seen_at IS NULL", (visit_id, audience, kind)).fetchone():
        db.execute("INSERT INTO companion_notices VALUES (?,?,?,?,?,?,NULL,NULL)", (next_id(), tenant, visit_id, audience, kind, now()))

def settle(db, visit_id, *kinds):
    """Drop notices that no longer ask anyone to do anything."""
    for kind in kinds:
        db.execute("DELETE FROM companion_notices WHERE visit_id=? AND kind=? AND seen_at IS NULL", (visit_id, kind))

def _give(db, tenant, visit_id, doctor):
    settle(db, visit_id, "patient", "nobody")
    if doctor:
        db.execute("UPDATE companion_visits SET doctor_id=?,version=version+1 WHERE id=?", (doctor["user_id"], visit_id))
        tell(db, tenant, visit_id, "doctor:" + doctor["user_id"], "patient")
    else:
        tell(db, tenant, visit_id, "reception", "nobody")

def begin(db, who, role, entry, reference):
    """Called when a patient confirms their details at a reception device. Returns the doctor's name, if one is on duty."""
    values = json.loads(entry["body"])["values"]
    doctor, visit_id = _choose(db, who["tenant_id"], values), next_id()
    db.execute("INSERT INTO companion_visits VALUES (?,?,?,?,NULL,?,1,?,?,?)", (visit_id, who["tenant_id"], entry["id"], reference, WAITING, json.dumps(EMPTY), now(), now() + role["retention_days"] * DAY))
    _give(db, who["tenant_id"], visit_id, doctor)
    hospital.start(db, who["tenant_id"], visit_id, reference, values)
    audit(db, who, "visit_started", visit_id)
    return doctor and doctor["name"]

def _drop(db, rows):
    for r in rows:
        hospital.forget(db, r["id"])
        for table, column in (("companion_notices", "visit_id"), ("companion_visit_messages", "visit_id"), ("companion_visits", "id")):
            db.execute(f"DELETE FROM {table} WHERE {column}=?", (r["id"],))

def forget(db, entry_id):
    """A deleted registration takes its visit with it."""
    _drop(db, db.execute("SELECT id FROM companion_visits WHERE entry_id=?", (entry_id,)).fetchall())

def leave(db, tenant, user_id):
    """Someone stopped being a doctor here, so their open visits need another one."""
    db.execute("DELETE FROM companion_doctors WHERE tenant_id=? AND user_id=?", (tenant, user_id))
    for r in db.execute("SELECT v.id,e.body FROM companion_visits v JOIN companion_entries e ON e.id=v.entry_id WHERE v.tenant_id=? AND v.doctor_id=? AND v.status IN ('waiting','seen')", (tenant, user_id)).fetchall():
        db.execute("UPDATE companion_visits SET doctor_id=NULL WHERE id=?", (r["id"],))
        _give(db, tenant, r["id"], _choose(db, tenant, json.loads(r["body"])["values"]))

# ---------- what is known about the patient ----------

def _answer(values, *keys):
    return next((v["value"] for k in keys for v in values if v["key"] == k and v["value"]), "")

def _person(values, linked):
    born, everything = _answer(values, "birth_date"), values + [v for form in linked for v in form["values"]]
    age = None
    if born:
        day, today = date.fromisoformat(born), date.today()
        age = today.year - day.year - ((today.month, today.day) < (day.month, day.day))
    # Every answer about allergies is shown, because two desks may have been told different things.
    told = list(dict.fromkeys(v["value"] for v in everything if v["key"] == "allergies" and v["value"]))
    return {"name": _answer(values, "full_name") or next((v["value"] for v in values if v["value"]), ""), "age": age, "gender": _answer(values, "gender"), "phone": _answer(values, "phone"), "allergies": "; ".join(told)}

def _linked(db, visit):
    """Forms the patient filled in at other desks with the same number."""
    rows = db.execute("SELECT title,body FROM companion_entries WHERE tenant_id=? AND id<>? AND status<>'pending' AND created_at>=? AND body LIKE ? ORDER BY created_at,id", (visit["tenant_id"], visit["entry_id"], visit["created_at"], f"%{visit['reference']}%")).fetchall()
    forms = [{"title": r["title"], "values": json.loads(r["body"])["values"]} for r in rows]
    return [f for f in forms if any(v["value"] == visit["reference"] for v in f["values"])]

def build(account, manager, load_role):
    api = APIRouter()

    def me(db, who):
        """What this person does in a visit."""
        desks = {load_role(db, who["tenant_id"], r["id"])["visit"]: r["id"] for r in staff.visible(db, who)}
        doctor = db.execute("SELECT * FROM companion_doctors WHERE tenant_id=? AND user_id=?", (who["tenant_id"], who["user_id"])).fetchone()
        return {"doctor": dict(doctor) if doctor else None, "reception": "reception" in desks, "pharmacy": "pharmacy" in desks, "manager": who["role"] in ("owner", "admin"), "front_desk": desks.get("reception")}

    def parts(mine, who, visit):
        """The parts this person has in one visit. No part means it does not exist for them."""
        body, out = json.loads(visit["body"]), set()
        if mine["doctor"] and visit["doctor_id"] in (None, who["user_id"]):
            out.add("doctor")
        if mine["pharmacy"] and (body["withdrawn"] or body["approved"] and body["medicines"]):
            out.add("pharmacy")
        return out | {p for p in ("reception", "manager") if mine[p]}

    def find(db, who, visit_id, *needed):
        db.execute("BEGIN IMMEDIATE")
        visit = db.execute("SELECT * FROM companion_visits WHERE id=? AND tenant_id=?", (visit_id, who["tenant_id"])).fetchone()
        mine = me(db, who)
        have = parts(mine, who, visit) if visit else set()
        if not have:
            raise HTTPException(404, "Visit not found")
        if needed and not have & set(needed):
            raise HTTPException(403, "That is for someone else in this visit")
        return dict(visit), mine, have

    def move(db, visit, status, body=None):
        db.execute("UPDATE companion_visits SET status=?,body=?,version=version+1 WHERE id=?", (status, json.dumps(body or json.loads(visit["body"])), visit["id"]))

    @api.get("/v1/visits")
    def list_visits(who=Depends(account)):
        with connection() as db:
            tenant, mine = who["tenant_id"], me(db, who)
            if not (mine["doctor"] or mine["reception"] or mine["pharmacy"]):
                return {"me": mine, "doctors": [], "visits": []}
            _drop(db, db.execute("SELECT v.id FROM companion_visits v LEFT JOIN companion_entries e ON e.id=v.entry_id WHERE v.tenant_id=? AND (v.expires_at<? OR e.id IS NULL)", (tenant, now())).fetchall())
            doctors = _doctors(db, tenant)
            names, out = {d["user_id"]: d["name"] for d in doctors}, []
            for v in db.execute("SELECT v.*,e.body AS entry FROM companion_visits v JOIN companion_entries e ON e.id=v.entry_id WHERE v.tenant_id=? ORDER BY v.created_at DESC,v.id LIMIT 300", (tenant,)).fetchall():
                have = parts(mine, who, v)
                if have:
                    values = json.loads(v["entry"])["values"]
                    out.append({"id": v["id"], "reference": v["reference"], "status": v["status"], "created_at": v["created_at"], "name": _person(values, [])["name"], "doctor": names.get(v["doctor_id"]), "parts": sorted(have),
                                "mine": v["doctor_id"] == who["user_id"], "urgent": v["status"] == WAITING and any(language.danger(x["value"]) for x in values)})
        # Urgent first, then in the order people came.
        return {"me": mine, "doctors": doctors, "visits": sorted(out, key=lambda v: (not v["urgent"], v["created_at"]))}

    @api.get("/v1/visits/{visit_id}")
    def read(visit_id: str, who=Depends(account)):
        with connection() as db:
            visit, _, have = find(db, who, visit_id)
            entry = db.execute("SELECT title,body FROM companion_entries WHERE id=?", (visit["entry_id"],)).fetchone()
            if not entry:
                raise HTTPException(404, "Visit not found")
            values, linked, body = json.loads(entry["body"])["values"], _linked(db, visit), json.loads(visit["body"])
            doctor = db.execute("SELECT name FROM companion_doctors WHERE tenant_id=? AND user_id=?", (who["tenant_id"], visit["doctor_id"])).fetchone()
            place = db.execute("SELECT name FROM tenants WHERE id=?", (who["tenant_id"],)).fetchone()["name"]
            out = {"id": visit_id, "reference": visit["reference"], "status": visit["status"], "version": visit["version"], "created_at": visit["created_at"], "parts": sorted(have), "place": place,
                   "doctor_id": visit["doctor_id"], "doctor": doctor["name"] if doctor else None, "person": _person(values, linked)}
            medical = have & {"doctor", "manager"}
            if medical:
                out |= {"forms": [{"title": entry["title"], "values": values}, *linked], "notes": body["notes"]}
            elif "pharmacy" not in have:
                out["person"].pop("allergies")
            if have - {"pharmacy"}:
                out["hospital"] = hospital.link_of(db, visit_id)
            if medical or "pharmacy" in have:
                # A draft is the doctor's own until it is approved.
                if medical or body["approved"]:
                    out |= {"advice": body["advice"], "medicines": body["medicines"], "approved": body["approved"]}
                out["messages"] = [dict(r) for r in db.execute("SELECT side,name,text,created_at FROM companion_visit_messages WHERE visit_id=? ORDER BY created_at,id", (visit_id,))]
            audit(db, who, "visit_read", visit_id)
        return out

    # The doctor

    def writing(db, who, visit_id, plan):
        visit, mine, _ = find(db, who, visit_id, "doctor")
        if visit["status"] not in (WAITING, SEEN):
            raise HTTPException(409, "This was already approved. Take it back to change it.")
        if visit["version"] != plan.version:
            raise HTTPException(409, "This visit changed on another screen. Open it again.")
        db.execute("UPDATE companion_visits SET doctor_id=? WHERE id=?", (who["user_id"], visit_id))
        settle(db, visit_id, "patient", "nobody")
        body = {**json.loads(visit["body"]), "notes": plan.notes.strip(), "advice": plan.advice.strip(), "medicines": [m.model_dump() for m in plan.medicines]}
        return visit, mine["doctor"], body

    @api.put("/v1/visits/{visit_id}/draft")
    def draft(visit_id: str, body: Plan, who=Depends(account)):
        with connection() as db:
            visit, _, content = writing(db, who, visit_id, body)
            move(db, visit, SEEN, content)
            audit(db, who, "visit_draft_saved", visit_id)
        return {"version": body.version + 1}

    @api.post("/v1/visits/{visit_id}/approve")
    def approve(visit_id: str, body: Plan, who=Depends(account)):
        """The doctor approves exactly what is sent here. Without medicines the visit simply ends."""
        with connection() as db:
            visit, doctor, content = writing(db, who, visit_id, body)
            if any(not m["name"].strip() or not m["use"].strip() for m in content["medicines"]):
                raise HTTPException(422, "Write the name and how to take it for every medicine.")
            content["approved"] = {"name": doctor["name"], "registration": doctor["registration"], "department": doctor["department"], "at": now()}
            status = SENT if content["medicines"] else DONE
            move(db, visit, status, content)
            if status == SENT:
                tell(db, who["tenant_id"], visit_id, "pharmacy", "prescription")
            hospital.queue(db, who["tenant_id"], visit_id, "prescription", {"reference": visit["reference"], "round": len(content["withdrawn"]) + 1, "day": date.today().isoformat(), "doctor": doctor["name"], "notes": content["notes"], "advice": content["advice"], "medicines": content["medicines"]})
            audit(db, who, "visit_approved", visit_id)
        hospital.wake.set()
        return {"status": status}

    @api.post("/v1/visits/{visit_id}/takeback", status_code=204)
    def take_back(visit_id: str, who=Depends(account)):
        with connection() as db:
            visit, _, _ = find(db, who, visit_id, "doctor")
            body = json.loads(visit["body"])
            if visit["status"] != SENT:
                raise HTTPException(409, "The pharmacy already prepared this. Send them a message instead." if visit["status"] == READY else "There is nothing to take back")
            hospital.queue(db, who["tenant_id"], visit_id, "withdraw", {"reference": visit["reference"], "round": len(body["withdrawn"]) + 1})
            body["withdrawn"] = [*body["withdrawn"], {"approved": body["approved"], "medicines": body["medicines"], "advice": body["advice"]}]
            move(db, visit, SEEN, {**body, "approved": None})
            settle(db, visit_id, "prescription")
            tell(db, who["tenant_id"], visit_id, "pharmacy", "withdrawn")
            audit(db, who, "visit_taken_back", visit_id)
        hospital.wake.set()
        return Response(status_code=204)

    # The pharmacy

    def pharmacy_step(who, visit_id, before, after, event):
        with connection() as db:
            visit, _, _ = find(db, who, visit_id, "pharmacy")
            if visit["status"] != before:
                raise HTTPException(409, "This visit changed on another screen. Open it again.")
            move(db, visit, after)
            settle(db, visit_id, "prescription", "withdrawn")
            audit(db, who, event, visit_id)
        return Response(status_code=204)

    @api.post("/v1/visits/{visit_id}/ready", status_code=204)
    def ready(visit_id: str, who=Depends(account)):
        return pharmacy_step(who, visit_id, SENT, READY, "medicines_ready")

    @api.post("/v1/visits/{visit_id}/collected", status_code=204)
    def collected(visit_id: str, who=Depends(account)):
        return pharmacy_step(who, visit_id, READY, DONE, "medicines_collected")

    # Between the doctor and the pharmacy

    @api.post("/v1/visits/{visit_id}/messages", status_code=201)
    def message(visit_id: str, body: Words, side: str = "", who=Depends(account)):
        with connection() as db:
            visit, mine, have = find(db, who, visit_id, "doctor", "pharmacy")
            sides = [s for s in ("doctor", "pharmacy") if s in have]
            side = side if side in sides else sides[0]
            approved = json.loads(visit["body"])
            if not (approved["approved"] and approved["medicines"] or approved["withdrawn"]):
                raise HTTPException(409, "Approve the prescription first. Then you can write to the pharmacy.")
            profile = db.execute("SELECT body FROM companion_profiles WHERE tenant_id=? AND user_id=?", (who["tenant_id"], who["user_id"])).fetchone()
            name = mine["doctor"]["name"] if side == "doctor" else (json.loads(profile["body"])["display_name"] if profile else "") or "Pharmacy"
            db.execute("INSERT INTO companion_visit_messages VALUES (?,?,?,?,?,?,?)", (next_id(), who["tenant_id"], visit_id, side, name, body.text.strip(), now()))
            tell(db, who["tenant_id"], visit_id, "pharmacy" if side == "doctor" else f"doctor:{visit['doctor_id']}", "message")
            audit(db, who, "visit_message", visit_id)
        return {"side": side}

    # Who is on duty

    @api.put("/v1/visits/{visit_id}/doctor", status_code=204)
    def hand_over(visit_id: str, body: Handover, who=Depends(account)):
        with connection() as db:
            visit, _, _ = find(db, who, visit_id, "doctor", "reception", "manager")
            doctor = next((d for d in _doctors(db, who["tenant_id"]) if d["user_id"] == body.user_id), None)
            if not doctor:
                raise HTTPException(404, "Doctor not found")
            if visit["status"] not in (WAITING, SEEN):
                raise HTTPException(409, "This visit was already approved")
            _give(db, who["tenant_id"], visit_id, doctor)
            audit(db, who, "visit_handed_over", visit_id)
        return Response(status_code=204)

    @api.put("/v1/duty/{user_id}", status_code=204)
    def duty(user_id: str, body: Duty, who=Depends(account)):
        tenant = who["tenant_id"]
        user_id = who["user_id"] if user_id == "me" else user_id
        if user_id != who["user_id"] and who["role"] not in ("owner", "admin"):
            raise HTTPException(403, "Only the doctor, an owner or an admin can change this")
        with connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("UPDATE companion_doctors SET on_duty=? WHERE tenant_id=? AND user_id=?", (int(body.on), tenant, user_id)).rowcount:
                raise HTTPException(404, "Doctor not found")
            if body.on:  # patients who came while nobody was on duty
                for r in db.execute("SELECT v.id,e.body FROM companion_visits v JOIN companion_entries e ON e.id=v.entry_id WHERE v.tenant_id=? AND v.doctor_id IS NULL AND v.status=? ORDER BY v.created_at,v.id", (tenant, WAITING)).fetchall():
                    _give(db, tenant, r["id"], _choose(db, tenant, json.loads(r["body"])["values"]))
            audit(db, who, "duty_on" if body.on else "duty_off", user_id)
        return Response(status_code=204)

    @api.get("/v1/org/doctors")
    def doctors(who=Depends(manager)):
        with connection() as db:
            return {"doctors": _doctors(db, who["tenant_id"])}

    @api.put("/v1/org/doctors/{user_id}", status_code=204)
    def save_doctor(user_id: str, body: Doctor, who=Depends(manager)):
        with connection() as db:
            if not db.execute("SELECT 1 FROM memberships WHERE tenant_id=? AND user_id=?", (who["tenant_id"], user_id)).fetchone():
                raise HTTPException(404, "Person not found")
            db.execute("""INSERT INTO companion_doctors VALUES (?,?,?,?,?,0) ON CONFLICT(tenant_id,user_id) DO UPDATE SET name=excluded.name,registration=excluded.registration,department=excluded.department""",
                       (who["tenant_id"], user_id, body.name.strip(), body.registration.strip(), body.department.strip()))
            audit(db, who, "doctor_saved", user_id)
        return Response(status_code=204)

    @api.delete("/v1/org/doctors/{user_id}", status_code=204)
    def remove_doctor(user_id: str, who=Depends(manager)):
        with connection() as db:
            leave(db, who["tenant_id"], user_id)
            audit(db, who, "doctor_removed", user_id)
        return Response(status_code=204)

    # Notices

    def heard_by(db, who):
        mine = me(db, who)
        return [f"doctor:{who['user_id']}"] * bool(mine["doctor"]) + [p for p in ("pharmacy", "reception") if mine[p]]

    @api.get("/v1/notices")
    def notices(who=Depends(account)):
        with connection() as db:
            audiences = heard_by(db, who)
            total = db.execute("SELECT COUNT(*) AS n,COALESCE(SUM(version),0) AS v FROM companion_visits WHERE tenant_id=?", (who["tenant_id"],)).fetchone()
            rows = db.execute("SELECT n.id,n.visit_id,n.audience,n.kind,n.created_at,v.reference FROM companion_notices n JOIN companion_visits v ON v.id=n.visit_id WHERE n.tenant_id=? AND n.seen_at IS NULL ORDER BY n.created_at,n.id", (who["tenant_id"],)).fetchall()
            # The stamp changes with any visit, so an open list knows when to load again.
            return {"part": bool(audiences), "stamp": f"{total['n']}.{total['v']}", "notices": [{**{k: r[k] for k in ("id", "visit_id", "kind", "created_at", "reference")}, "side": r["audience"].split(":")[0]} for r in rows if r["audience"] in audiences]}

    @api.post("/v1/notices/{notice_id}/seen", status_code=204)
    def seen(notice_id: str, who=Depends(account)):
        with connection() as db:
            row = db.execute("SELECT audience FROM companion_notices WHERE id=? AND tenant_id=?", (notice_id, who["tenant_id"])).fetchone()
            if not row or row["audience"] not in heard_by(db, who):
                raise HTTPException(404, "Notice not found")
            db.execute("UPDATE companion_notices SET seen_by=?,seen_at=? WHERE id=? AND seen_at IS NULL", (who["user_id"], now(), notice_id))
        return Response(status_code=204)

    return api, me, find
