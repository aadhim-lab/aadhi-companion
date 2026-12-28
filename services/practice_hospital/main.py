"""A made-up hospital's own records system, for trying the connection without a real hospital.

It runs apart from Aadhi, keeps its own data, and speaks a small part of FHIR R4, the common
standard for hospital systems. Every organisation gets its own copy. All patients are invented.
"""
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
import json
import os
import re
import secrets
import sqlite3
from fastapi import Body, Depends, FastAPI, Header, HTTPException, Path, Request, Response

TYPES = {"Patient", "Encounter", "AllergyIntolerance", "MedicationRequest", "DiagnosticReport", "ClinicalImpression", "Medication"}
STOCK = "https://aadhi.io/fhir/stock"  # FHIR R4 has no field for how much is left

def _text(value):
    return {"text": value}

def _sample():
    """Two patients: one with a full history, one whose allergies nobody recorded."""
    def visit(n, patient, day, reason, doctor, note):
        ref = {"reference": f"Patient/{patient}"}
        return [("Encounter", f"visit-{n}", {"status": "finished", "subject": ref, "period": {"start": day}, "reasonCode": [_text(reason)], "participant": [{"individual": {"display": doctor}}]}),
                ("ClinicalImpression", f"note-{n}", {"status": "completed", "subject": ref, "encounter": {"reference": f"Encounter/visit-{n}"}, "date": day, "assessor": {"display": doctor}, "summary": note})]
    def medicine(n, patient, day, name, use, days, status="completed"):
        return [("MedicationRequest", f"medicine-{n}", {"status": status, "intent": "order", "subject": {"reference": f"Patient/{patient}"}, "authoredOn": day, "requester": {"display": "Dr Ravi Sample"},
                 "medicationCodeableConcept": _text(name), "dosageInstruction": [{"text": use, "patientInstruction": days}]})]
    def person(n, name, gender, born, phone):
        return [("Patient", n, {"identifier": [{"system": "practice-hospital", "value": f"PH-{n[-1]}00{n[-1]}"}], "name": [_text(name)], "gender": gender, "birthDate": born, "telecom": [{"system": "phone", "value": phone}]})]
    out = person("sample-1", "Meena Sample", "female", "1980-03-12", "9876500001") + person("sample-2", "Arjun Sample", "male", "1965-11-02", "9876500002")
    out += visit(1, "sample-1", "2026-03-14", "Blurred vision when reading", "Dr Ravi Sample", "Sample note. Reading test done. Asked to come back after three months.")
    out += visit(2, "sample-1", "2026-08-02", "Headache for one week", "Dr Ravi Sample", "Sample note. Blood pressure was normal. Blood sugar test ordered.")
    out += medicine(1, "sample-1", "2026-03-14", "Sample lubricant eye drops", "1 drop in both eyes, twice a day", "30 days")
    out += medicine(2, "sample-1", "2026-08-02", "Paracetamol 500 mg", "1 tablet after food, only when needed", "3 days")
    out += [("AllergyIntolerance", "allergy-1", {"patient": {"reference": "Patient/sample-1"}, "code": _text("Penicillin"), "reaction": [{"description": "Skin rash"}], "recordedDate": "2026-03-14"}),
            ("DiagnosticReport", "report-1", {"status": "final", "subject": {"reference": "Patient/sample-1"}, "code": _text("Fasting blood sugar"), "effectiveDateTime": "2026-08-03", "conclusion": "Sample result: 96 mg/dL"})]
    out += visit(3, "sample-2", "2026-05-20", "Knee pain when climbing stairs", "Dr Ravi Sample", "Sample note. Advised rest. X-ray not done yet.")
    out += [("Medication", f"stock-{i}", {"code": _text(name), "extension": [{"url": STOCK, "valueInteger": left}]}) for i, (name, left) in enumerate(
        [("Paracetamol 500 mg", 240), ("Sample lubricant eye drops", 0), ("Cetirizine 10 mg", 35), ("ORS sachet", 60), ("Vitamin C 500 mg", 12)], 1)]
    return out

@contextmanager
def store():
    db = sqlite3.connect(os.environ.get("HOSPITAL_DB_PATH", "data/practice-hospital.db"), timeout=15)
    try:
        with db:
            yield db
    finally:
        db.close()

@asynccontextmanager
async def lifespan(app):
    with store() as db:
        db.execute("CREATE TABLE IF NOT EXISTS resources(space TEXT, type TEXT, id TEXT, body TEXT, PRIMARY KEY(space,type,id))")
    yield

app = FastAPI(title="Practice hospital", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

def space(space: str = Path(pattern=r"^[A-Za-z0-9-]{8,64}$"), authorization: str = Header("")):
    token = os.environ.get("HOSPITAL_TOKEN", "")
    if not token or not secrets.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
        raise HTTPException(401, "Not signed in")
    with store() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM resources WHERE space=? LIMIT 1", (space,)).fetchone():
            for kind, rid, body in _sample():
                _put(db, space, kind, rid, body)
    return space

def _kind(kind):
    if kind not in TYPES:
        raise HTTPException(404, "Unknown record type")
    return kind

def _put(db, space, kind, rid, body):
    body = {**body, "resourceType": kind, "id": rid, "meta": {"lastUpdated": datetime.now(timezone.utc).isoformat(timespec="seconds")}}
    db.execute("INSERT INTO resources VALUES (?,?,?,?) ON CONFLICT(space,type,id) DO UPDATE SET body=excluded.body", (space, kind, rid, json.dumps(body)))
    return body

def _find(db, space, kind, wanted):
    def fits(r):
        owner = (r.get("subject") or r.get("patient") or {}).get("reference", "")
        numbers = [re.sub(r"\D", "", t["value"])[-10:] for t in r.get("telecom", [])]
        names = [f"{i.get('system', '')}|{i['value']}" for i in r.get("identifier", [])]
        return ("patient" not in wanted or owner == "Patient/" + wanted["patient"].removeprefix("Patient/")) \
            and ("phone" not in wanted or re.sub(r"\D", "", wanted["phone"])[-10:] in numbers) and ("identifier" not in wanted or wanted["identifier"] in names)
    rows = [json.loads(b) for b, in db.execute("SELECT body FROM resources WHERE space=? AND type=? ORDER BY rowid", (space, kind))]
    return [r for r in rows if fits(r)]

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/{space}/fhir/{kind}")
def search(kind: str, request: Request, space: str = Depends(space)):
    wanted = dict(request.query_params)
    if set(wanted) - {"patient", "phone", "identifier"}:
        raise HTTPException(400, "Unknown search")
    with store() as db:
        found = _find(db, space, _kind(kind), wanted)
    return {"resourceType": "Bundle", "type": "searchset", "total": len(found), "entry": [{"resource": r} for r in found]}

@app.get("/{space}/fhir/{kind}/{rid}")
def read(kind: str, rid: str, space: str = Depends(space)):
    with store() as db:
        row = db.execute("SELECT body FROM resources WHERE space=? AND type=? AND id=?", (space, _kind(kind), rid)).fetchone()
    if not row:
        raise HTTPException(404, "Record not found")
    return json.loads(row[0])

@app.post("/{space}/fhir/{kind}", status_code=201)
def create(kind: str, response: Response, body: dict = Body(), space: str = Depends(space), if_none_exist: str = Header("")):
    """If-None-Exist makes a repeated request return the first record instead of making a second one."""
    with store() as db:
        db.execute("BEGIN IMMEDIATE")
        if if_none_exist.startswith("identifier="):
            same = _find(db, space, _kind(kind), {"identifier": if_none_exist.removeprefix("identifier=")})
            if same:
                response.status_code = 200
                return same[0]
        return _put(db, space, _kind(kind), secrets.token_hex(8), body)

@app.put("/{space}/fhir/{kind}/{rid}")
def update(kind: str, rid: str, body: dict = Body(), space: str = Depends(space)):
    with store() as db:
        if not db.execute("SELECT 1 FROM resources WHERE space=? AND type=? AND id=?", (space, _kind(kind), rid)).fetchone():
            raise HTTPException(404, "Record not found")
        return _put(db, space, kind, rid, body)
