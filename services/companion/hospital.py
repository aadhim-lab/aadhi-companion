"""The link to a hospital's own system, both ways, and the brief a doctor gets from it.

Sending: a patient's confirmed registration and a doctor's approved prescription wait in a queue
until the hospital has them. Reading: records are fetched when a doctor asks and are not kept here.
Aadhi repeats what is recorded, with its date. It adds no opinion, and it says what is missing.

A business cannot type in an address. Only a hospital set up on this server can be reached.
"""
from datetime import date
from threading import Event, Thread
import json
import logging
import os
import httpx
from .store import connection, next_id, now

log = logging.getLogger("aadhi.hospital")
AADHI = "aadhi"
WAITS = (5, 15, 60, 300, 900)
wake = Event()

def available():
    return bool(os.environ.get("AADHI_HOSPITAL_URL") and os.environ.get("AADHI_HOSPITAL_TOKEN"))

def connected(db, tenant):
    return available() and bool(db.execute("SELECT 1 FROM companion_hospital WHERE tenant_id=?", (tenant,)).fetchone())

def _client():
    return httpx.Client(base_url=os.environ["AADHI_HOSPITAL_URL"], timeout=6, follow_redirects=False, trust_env=False)

class Hospital:
    """The few FHIR calls Aadhi makes."""
    def __init__(self, tenant):
        self.root, self.http = f"/{tenant}/fhir", _client()
        self.headers = {"Authorization": "Bearer " + os.environ["AADHI_HOSPITAL_TOKEN"]}
    def __enter__(self):
        return self
    def __exit__(self, *_):
        self.http.close()
    def _call(self, method, path, **more):
        r = self.http.request(method, f"{self.root}/{path}", headers={**self.headers, **more.pop("headers", {})}, **more)
        r.raise_for_status()
        return r.json()
    def search(self, kind, **wanted):
        return [e["resource"] for e in self._call("GET", kind, params=wanted).get("entry", [])]
    def create(self, kind, key, body):
        """The key is ours, so trying again never makes a second record."""
        return self._call("POST", kind, json={**body, "identifier": [{"system": AADHI, "value": key}]}, headers={"If-None-Exist": f"identifier={AADHI}|{key}"})
    def update(self, record):
        return self._call("PUT", f"{record['resourceType']}/{record['id']}", json=record)

# ---------- sending ----------

def queue(db, tenant, visit_id, kind, body):
    """Only visits that began with the link on are sent."""
    if connected(db, tenant) and db.execute("SELECT 1 FROM companion_visit_links WHERE visit_id=?", (visit_id,)).fetchone():
        db.execute("INSERT INTO companion_outbox VALUES (?,?,?,?,?,0,0,?)", (next_id(), tenant, visit_id, kind, json.dumps(body), now()))

def start(db, tenant, visit_id, reference, values):
    """A new visit. The hospital is asked first if it already knows this phone number."""
    if connected(db, tenant):
        db.execute("INSERT INTO companion_visit_links VALUES (?,?,NULL,'checking','[]')", (visit_id, tenant))
        queue(db, tenant, visit_id, "register", {"reference": reference, "day": date.today().isoformat(), "values": {v["key"]: v["value"] for v in values}})

def link_of(db, visit_id):
    row = db.execute("SELECT * FROM companion_visit_links WHERE visit_id=?", (visit_id,)).fetchone()
    if not row:
        return None
    waiting = db.execute("SELECT MAX(tries) AS tries FROM companion_outbox WHERE visit_id=?", (visit_id,)).fetchone()["tries"]
    return {"patient_id": row["patient_id"], "state": row["state"], "options": json.loads(row["options"]), "sending": waiting is not None, "trouble": bool(waiting)}

def decide(db, tenant, visit_id, patient_id):
    """A person says whether this is someone the hospital knows. None means a new patient."""
    db.execute("UPDATE companion_visit_links SET patient_id=?,state=?,options='[]' WHERE visit_id=?", (patient_id, "known" if patient_id else "new", visit_id))

def forget(db, visit_id):
    for table in ("companion_outbox", "companion_visit_links"):
        db.execute(f"DELETE FROM {table} WHERE visit_id=?", (visit_id,))

def _label(patient):
    return patient.get("name", [{}])[0].get("text", "No name")

def _register(h, link, body):
    """Returns what to change in the link, and whether this step is finished."""
    values, reference = body["values"], body["reference"]
    if link["state"] == "checking" and values.get("phone"):
        same = [p for p in h.search("Patient", phone=values["phone"]) if not any(i.get("system") == AADHI and i["value"] == reference for i in p.get("identifier", []))]
        if same:  # families share a phone, so a person decides
            return {"state": "match", "options": [{"id": p["id"], "name": _label(p), "born": p.get("birthDate", ""), "number": next((i["value"] for i in p.get("identifier", [])), "")} for p in same[:10]]}, False
    patient = link["patient_id"]
    if not patient:
        patient = h.create("Patient", reference, {"name": [{"text": values.get("full_name", "")}], "gender": values.get("gender", "").lower() if values.get("gender", "").lower() in ("male", "female", "other") else "unknown",
                                                  **({"birthDate": values["birth_date"]} if values.get("birth_date") else {}), "telecom": [{"system": "phone", "value": values.get("phone", "")}]})["id"]
    h.create("Encounter", reference, {"status": "arrived", "subject": {"reference": "Patient/" + patient}, "period": {"start": body["day"]}, "reasonCode": [{"text": values.get("reason", "")}]})
    return {"state": "linked", "patient_id": patient}, True

def _prescribe(h, link, body):
    who, by, ref = {"reference": "Patient/" + link["patient_id"]}, {"display": body["doctor"]}, body["reference"]
    note = "\n".join(filter(None, (body["notes"], body["advice"] and "Advice: " + body["advice"])))
    if note:
        h.create("ClinicalImpression", f"{ref}-{body['round']}", {"status": "completed", "subject": who, "date": body["day"], "assessor": by, "summary": note})
    for i, m in enumerate(body["medicines"]):
        h.create("MedicationRequest", f"{ref}-{body['round']}-{i}", {"status": "active", "intent": "order", "subject": who, "authoredOn": body["day"], "requester": by,
                 "medicationCodeableConcept": {"text": m["name"]}, "dosageInstruction": [{"text": m["use"], "patientInstruction": m["days"]}]})
    for visit in h.search("Encounter", identifier=f"{AADHI}|{ref}"):
        h.update({**visit, "status": "finished", "participant": [{"individual": by}]})
    return {}, True

def _withdraw(h, link, body):
    for kind, status in (("MedicationRequest", "cancelled"), ("ClinicalImpression", "entered-in-error")):
        for r in h.search(kind, patient=link["patient_id"]):
            if any(i.get("system") == AADHI and f"{i['value']}-".startswith(f"{body['reference']}-{body['round']}-") for i in r.get("identifier", [])):
                h.update({**r, "status": status})
    return {}, True

STEPS = {"register": _register, "prescription": _prescribe, "withdraw": _withdraw}

def push_due(told=lambda db, tenant, visit_id: None):
    """Send what is waiting, oldest first within each visit. told() runs when a person must choose the patient."""
    with connection() as db:
        rows = db.execute("SELECT * FROM companion_outbox ORDER BY id LIMIT 500").fetchall()
    held = set()
    for row in rows:
        visit_id = row["visit_id"]
        if visit_id in held:
            continue
        with connection() as db:
            link = db.execute("SELECT * FROM companion_visit_links WHERE visit_id=?", (visit_id,)).fetchone()
            ready = link and connected(db, row["tenant_id"])
        if not ready or row["next_at"] > now() or link["state"] == "match":
            held.add(visit_id)
            continue
        try:
            with Hospital(row["tenant_id"]) as h:
                change, finished = STEPS[row["kind"]](h, link, json.loads(row["body"]))
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as err:
            log.warning("Hospital system not updated: %s", type(err).__name__)
            held.add(visit_id)
            with connection() as db:
                db.execute("UPDATE companion_outbox SET tries=tries+1,next_at=? WHERE id=?", (now() + WAITS[min(row["tries"], len(WAITS) - 1)], row["id"]))
            continue
        with connection() as db:
            db.execute("BEGIN IMMEDIATE")
            for column, value in change.items():
                # A visit deleted meanwhile has no row left, so nothing comes back.
                db.execute(f"UPDATE companion_visit_links SET {column}=? WHERE visit_id=?", (json.dumps(value) if column == "options" else value, visit_id))
            if finished:
                db.execute("DELETE FROM companion_outbox WHERE id=?", (row["id"],))
            else:
                held.add(visit_id)
                if db.execute("SELECT 1 FROM companion_visit_links WHERE visit_id=?", (visit_id,)).fetchone():
                    told(db, row["tenant_id"], visit_id)

def run(told):
    """Sends in the background until the returned function is called."""
    stop = Event()
    def loop():
        while not stop.is_set():
            wake.wait(10)
            wake.clear()
            try:
                if available() and not stop.is_set():
                    push_due(told)
            except Exception:
                log.exception("Hospital link stopped for a moment")
    Thread(target=loop, daemon=True, name="hospital").start()
    def finish():
        stop.set()
        wake.set()
    return finish

# ---------- reading ----------

def _said(value, *path):
    for p in path:
        value = value[p] if isinstance(value, list) and value else value.get(p) if isinstance(value, dict) else None
        if value is None:
            return ""
    return str(value)

def records(tenant, patient_id, skip=""):
    """Everything on file for one patient, newest first. Each point keeps its date and where it came from."""
    points = []
    def add(kind, r, day, text, by=""):
        ours = any(i.get("system") == AADHI and i["value"].startswith(skip) for i in r.get("identifier", [])) if skip else False
        if text and not ours:
            points.append({"kind": kind, "date": day[:10], "text": text, "by": by, "source": f"{r['resourceType']} {r['id']}"})
    with Hospital(tenant) as h:
        for r in h.search("AllergyIntolerance", patient=patient_id):
            add("allergy", r, r.get("recordedDate", ""), ", ".join(filter(None, (_said(r, "code", "text"), _said(r, "reaction", 0, "description")))))
        for r in h.search("Encounter", patient=patient_id):
            add("visit", r, _said(r, "period", "start"), _said(r, "reasonCode", 0, "text"), _said(r, "participant", 0, "individual", "display"))
        for r in h.search("ClinicalImpression", patient=patient_id):
            if r.get("status") != "entered-in-error":
                add("note", r, r.get("date", ""), r.get("summary", ""), _said(r, "assessor", "display"))
        for r in h.search("MedicationRequest", patient=patient_id):
            if r.get("status") not in ("cancelled", "entered-in-error"):
                add("medicine", r, r.get("authoredOn", ""), ", ".join(filter(None, (_said(r, "medicationCodeableConcept", "text"), _said(r, "dosageInstruction", 0, "text"), _said(r, "dosageInstruction", 0, "patientInstruction")))), _said(r, "requester", "display"))
        for r in h.search("DiagnosticReport", patient=patient_id):
            if r.get("status") != "entered-in-error":
                add("report", r, r.get("effectiveDateTime", ""), ": ".join(filter(None, (_said(r, "code", "text"), r.get("conclusion", "")))))
    return sorted(points, key=lambda p: p["date"], reverse=True)

def stock(tenant):
    with Hospital(tenant) as h:
        return [{"name": _said(m, "code", "text"), "left": next((e["valueInteger"] for e in m.get("extension", []) if "valueInteger" in e), None)} for m in h.search("Medication")]

def patients(tenant):
    """What the hospital's own system holds, for the owner to see that both sides agree."""
    with Hospital(tenant) as h:
        people = h.search("Patient")[-30:]
        given = h.search("MedicationRequest")
    return [{"name": _label(p), "born": p.get("birthDate", ""), "number": next((i["value"] for i in p.get("identifier", [])), ""), "medicines": [_said(m, "medicationCodeableConcept", "text") + (" (taken back)" if m.get("status") == "cancelled" else "") for m in given if _said(m, "subject", "reference") == "Patient/" + p["id"]]} for p in reversed(people)]
