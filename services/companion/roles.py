"""Roles: what one device does for one business.

A role is data, not code. It names the device, sets its look and language, lists its
tasks (forms, exams, practice, questions) and holds the content it may use. A device
with a role can do nothing else, and the server enforces that.
"""
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Literal, Union
import json
import random
import re
import secrets
import time
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, model_validator
from services.core import identity
from . import brain, staff, visits
from . import language as tongue
from .store import audit, connection, new_id, now

PREFIX = "role:"
DAY, APPROVAL_SECONDS, GRACE = 86400, 600, 15
TEMPLATES = json.loads((Path(__file__).parent / "templates.json").read_text(encoding="utf-8"))
Key = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")]
Short = Annotated[str, Field(min_length=1, max_length=120)]

# ---------- what a business can define ----------

class FormField(BaseModel):
    key: Key
    label: Short
    type: Literal["text", "longtext", "number", "date", "phone", "choice", "reference"] = "text"
    required: bool = True
    past: bool = False
    choices: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(default=[], max_length=20)

    @model_validator(mode="after")
    def has_choices(self):
        if self.type == "choice" and len(set(self.choices)) < 2:
            raise ValueError(f"Give at least two choices for: {self.label}")
        return self

class Task(BaseModel):
    id: Key
    title: Short
    note: str = Field(default="", max_length=160)

class FormTask(Task):
    kind: Literal["form"]
    consent: str = Field(default="", max_length=600)
    done_message: str = Field(default="", max_length=300)
    fields: list[FormField] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def distinct(self):
        if len({f.key for f in self.fields}) != len(self.fields):
            raise ValueError(f"Two questions share the same key in: {self.title}")
        return self

class PracticeTask(Task):
    kind: Literal["practice"]
    subjects: list[Annotated[str, Field(min_length=1, max_length=60)]] = Field(min_length=1, max_length=12)
    question_count: int = Field(ge=1, le=200)

class ExamTask(PracticeTask):
    kind: Literal["exam"]
    minutes: int = Field(ge=1, le=360)
    correct_marks: float = Field(gt=0, le=100)
    wrong_marks: float = Field(ge=-100, le=0)

class AskTask(Task):
    kind: Literal["ask"]

AnyTask = Annotated[Union[FormTask, ExamTask, PracticeTask, AskTask], Field(discriminator="kind")]

class Role(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=60)]
    greeting: Annotated[str, Field(min_length=1, max_length=160)]
    guidance: str = Field(default="", max_length=2000)
    accent: Literal["indigo", "ocean", "forest", "rose", "slate"] = "indigo"
    language: Literal[tuple(brain.LANGUAGES)] = "en-IN"
    languages: list[Literal[tuple(brain.LANGUAGES)]] = Field(default=[], max_length=10)  # others people may choose
    translations: dict[Literal[tuple(brain.LANGUAGES)], dict[str, Annotated[str, Field(max_length=1000)]]] = {}
    idle_seconds: int = Field(default=60, ge=20, le=900)
    retention_days: int = Field(default=30, ge=1, le=3650)
    camera: bool = False
    visit: Literal["", "reception", "doctor", "pharmacy"] = ""  # the part this desk has in a patient's visit
    tasks: list[AnyTask] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def distinct(self):
        if len({t.id for t in self.tasks}) != len(self.tasks):
            raise ValueError("Two tasks share the same id")
        return self

    @model_validator(mode="after")
    def current_translations(self):
        """Keep translations only for text that is still there, and fill in the ones Aadhi already has."""
        self.languages = [c for c in dict.fromkeys(self.languages) if c != self.language]
        needed, kept = texts(self.model_dump()), {}
        for code in self.languages:
            given, ready = self.translations.get(code, {}), tongue.READY.get(code, {}) if self.language == "en-IN" else {}
            found = {t: given.get(t, "").strip() or ready.get(t, "") for t in needed}
            kept[code] = {t: v for t, v in found.items() if v}
        self.translations = kept
        return self

def texts(role):
    """Everything of a role that people see on the device, each text once."""
    out = [role["greeting"]]
    for t in role["tasks"]:
        out += [t["title"], t["note"], t.get("consent"), t.get("done_message"), *t.get("subjects", [])]
        for f in t.get("fields", []):
            out += [f["label"], *(f["choices"] if f["type"] == "choice" else [])]
    return [t for t in dict.fromkeys(out) if t]

def offered(role):
    """The languages people can choose. One with missing text is not offered, so nobody meets a half-translated form."""
    needed = texts(role)
    codes = [role["language"], *(c for c in role["languages"] if all(t in role["translations"].get(c, {}) for t in needed))]
    return {c: tongue.NAMES[c] for c in codes}

def said(role, text, code):
    return role["translations"].get(code, {}).get(text, text) if code in offered(role) else text

class Question(BaseModel):
    subject: Annotated[str, Field(min_length=1, max_length=60)]
    text: Annotated[str, Field(min_length=1, max_length=2000)]
    options: list[Annotated[str, Field(min_length=1, max_length=400)]] = Field(min_length=2, max_length=6)
    answer: int = Field(ge=0, le=5)
    explanation: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def answer_exists(self):
        if self.answer >= len(self.options):
            raise ValueError("The answer is not one of the options")
        return self

class NewRole(BaseModel):
    template: str = Field(max_length=40)

class Questions(BaseModel):
    questions: list[Question] = Field(max_length=2000)

class Content(BaseModel):
    title: Short
    text: str = Field(min_length=20, max_length=50000)

class DeviceRole(BaseModel):
    role_id: str | None = Field(max_length=64)

# ---------- used by the conversation and device routes ----------

def _load(row):
    body = json.loads(row["body"])
    if "visit" not in body:  # saved before visits existed
        body["visit"] = next((part for form, part in {"new-patient": "reception", "history": "doctor", "collect": "pharmacy"}.items() if any(t["id"] == form for t in body["tasks"])), "")
    return {"languages": [], "translations": {}, **body, "id": row["id"], "version": row["version"]}

def role_of(db, tenant, role_id):
    row = db.execute("SELECT * FROM companion_roles WHERE id=? AND tenant_id=?", (role_id, tenant)).fetchone()
    if not row:
        raise HTTPException(404, "Role not found")
    return _load(row)

def device_role(db, who):
    return role_of(db, who["tenant_id"], who["role_id"]) if who["role_id"] else None

def for_device(role):
    if not role:
        return None
    keep = ("id", "name", "greeting", "accent", "idle_seconds", "tasks")
    talk = any(t["kind"] == "ask" for t in role["tasks"])
    names = offered(role)
    return {**{k: role[k] for k in keep}, "language": role["language"], "languages": names,
            "translations": {c: role["translations"][c] for c in names if c != role["language"]}, "allow": {"conversation": talk, "memory": False, "reminders": False, "camera": role["camera"]}}

def as_domain(role):
    return {"id": PREFIX + role["id"], "name": role["name"], "guidance": role["guidance"] + " Stay within this role and decline unrelated requests.", "action": None,
            "forms": [{"id": t["id"], "titles": [t["title"], *(role["translations"][c][t["title"]] for c in offered(role) if c != role["language"])]} for t in role["tasks"] if t["kind"] == "form"]}

def may_talk(db, who, role):
    if not any(t["kind"] == "ask" for t in role["tasks"]):
        raise HTTPException(403, "This device is not set up for conversation")
    if open_attempt(db, who, "exam"):
        raise HTTPException(403, "Finish the exam first")

# ---------- forms ----------

def clean(field, value, known=lambda reference: True):
    """Return (stored value, problem)."""
    value = re.sub(r"\s+", " ", str(value if value is not None else "")).strip()
    if not value:
        return "", "Please fill this in" if field["required"] else None
    kind = field["type"]
    if kind in ("phone", "date", "number", "reference"):
        value = tongue.plain_digits(value)
    if kind == "phone":
        digits = re.sub(r"\D", "", value)
        digits = digits[2:] if len(digits) == 12 and digits.startswith("91") else digits[1:] if len(digits) == 11 and digits[0] == "0" else digits
        return (digits, None) if re.fullmatch(r"[6-9]\d{9}", digits) else ("", "Enter a 10-digit mobile number")
    if kind == "date":
        for pattern in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %B %Y"):
            try:
                day = datetime.strptime(value, pattern).date()
                break
            except ValueError:
                day = None
        if not day or day.year < 1900:
            return "", "Enter a valid date"
        # One day of slack, because the server and the device can be in different time zones.
        if field["past"] and (day - date.today()).days > 1:
            return "", "This date can't be in the future"
        return day.isoformat(), None
    if kind == "number":
        value = value.replace(",", "")
        return (value, None) if re.fullmatch(r"-?\d{1,12}(\.\d{1,6})?", value) else ("", "Enter a number")
    if kind == "reference":
        # Accept "ad 4f3 ef2" as spoken or typed. Only say whether it exists, never whose it is.
        code = re.sub(r"[^0-9A-Z]", "", value.upper())
        code = "AD-" + (code[2:] if len(code) == 8 and code.startswith("AD") else code)
        return (code, None) if re.fullmatch(r"AD-[0-9A-F]{6}", code) and known(code) else ("", "I can't find that number. Please check it, or ask at reception.")
    if kind == "choice":
        match = next((c for c in field["choices"] if c.lower() == value.lower().rstrip(".")), None)
        return (match, None) if match else ("", "Choose one of the options")
    longest = 1000 if kind == "longtext" else 200
    return (value, None) if len(value) <= longest else ("", f"Keep this under {longest} characters")

def from_speech(field, value, role, code):
    """What someone said, as they would have typed it. "My name is Meena" is Meena, and "the eye department" is Eye."""
    if field["type"] == "date":
        return tongue.spoken_date(value)
    if field["type"] == "choice":
        said, own, best = brain.words(value), role["translations"].get(code, {}), (0, None)
        for choice in field["choices"]:
            for name in (choice, own.get(choice, "")):
                wanted = brain.words(name)
                if wanted and all(any(tongue.alike(w, s) for s in said) for w in wanted):
                    best = max(best, (len(wanted), choice), key=lambda b: b[0])
        return best[1] or value
    if field["type"] == "text":
        name = tongue.LEAD.sub("", value.strip())
        return (re.sub(r"\s+(है|हूँ)$", "", name) if name != value.strip() else name).rstrip(".")
    return value

def finder(db, who):
    return lambda code: bool(db.execute("SELECT 1 FROM companion_entries WHERE tenant_id=? AND reference=? AND status<>'pending'", (who["tenant_id"], code)).fetchone())

def alert_for(values, code="en-IN"):
    """Return (warning, its language), or (None, None)."""
    for text in map(str, values):
        kind = tongue.danger(text)
        if kind:
            return tongue.fixed("form " + kind, text, code)
    return None, None

class FieldCheck(BaseModel):
    key: str = Field(max_length=40)
    spoken: bool = False
    value: str = Field(max_length=2000)
    language: str | None = Field(default=None, max_length=10)

def heard(field, value, text):
    """Numbers must really have been said, because a model can make them up."""
    digits, letters = re.sub(r"\D", "", tongue.plain_digits(text)), re.sub(r"[^0-9A-Z]", "", tongue.plain_digits(text).upper())
    if field["type"] in ("phone", "number"):
        return re.sub(r"\D", "", value) in digits
    if field["type"] == "date":
        return value[:4] in digits
    return field["type"] != "reference" or value[3:] in letters

class FormWords(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    consent: bool = False
    language: str | None = Field(default=None, max_length=10)

class FormPreview(BaseModel):
    values: dict[str, str | None] = Field(max_length=30)
    consent: bool = False
    language: str | None = Field(default=None, max_length=10)  # the one the permission text was shown in

class Approval(BaseModel):
    approval_token: str = Field(min_length=20, max_length=80)

# ---------- exams ----------

class Start(BaseModel):
    name: str = Field(default="", max_length=80)
    roll_number: str = Field(default="", max_length=40)
    subject: str | None = Field(default=None, max_length=60)

class Answers(BaseModel):
    answers: dict[str, int | None] = Field(max_length=200)

class Check(BaseModel):
    question_id: str = Field(max_length=64)
    choice: int = Field(ge=0, le=5)

def choose(questions, subjects, count):
    """Take questions evenly from each subject, in random order within a subject."""
    piles = [[q for q in questions if q["subject"] == s] for s in subjects]
    for pile in piles:
        random.shuffle(pile)
    chosen = []
    while len(chosen) < count and any(piles):
        for pile in piles:
            if pile and len(chosen) < count:
                chosen.append(pile.pop())
    return sorted(chosen, key=lambda q: subjects.index(q["subject"]))

def mark(attempt):
    questions, answers, marks = json.loads(attempt["questions"]), json.loads(attempt["answers"]), json.loads(attempt["marks"])
    result = {"correct": 0, "wrong": 0, "skipped": 0, "score": 0, "max": round(len(questions) * marks["correct"], 2), "subjects": {}}
    for q in questions:
        chosen = answers.get(q["id"])
        outcome = "skipped" if chosen is None else "correct" if chosen == q["answer"] else "wrong"
        gained = {"skipped": 0, "correct": marks["correct"], "wrong": marks["wrong"]}[outcome]
        part = result["subjects"].setdefault(q["subject"], {"correct": 0, "wrong": 0, "skipped": 0, "score": 0})
        for box in (result, part):
            box[outcome] += 1
            box["score"] = round(box["score"] + gained, 2)
    return result

def finish(db, attempt, at):
    result = mark(attempt)
    done = db.execute("UPDATE companion_attempts SET submitted_at=?,result=? WHERE id=? AND submitted_at IS NULL", (at, json.dumps(result), attempt["id"]))
    if not done.rowcount:
        return dict(db.execute("SELECT * FROM companion_attempts WHERE id=?", (attempt["id"],)).fetchone())
    return {**attempt, "submitted_at": at, "result": json.dumps(result)}

def settle(db, tenant):
    """Mark exams whose time ran out while the device was away."""
    for row in db.execute("SELECT * FROM companion_attempts WHERE tenant_id=? AND submitted_at IS NULL AND ends_at IS NOT NULL AND ends_at<?", (tenant, now() - GRACE)).fetchall():
        finish(db, dict(row), row["ends_at"])

def open_attempt(db, who, kind=None):
    settle(db, who["tenant_id"])
    row = db.execute("SELECT * FROM companion_attempts WHERE tenant_id=? AND device_id=? AND submitted_at IS NULL ORDER BY created_at DESC,id LIMIT 1", (who["tenant_id"], who["id"])).fetchone()
    return dict(row) if row and (kind is None or row["kind"] == kind) else None

def show(attempt):
    """What the device sees. The answer key leaves the server only after an exam ends."""
    done, answers = attempt["submitted_at"] is not None, json.loads(attempt["answers"])
    out = {"attempt_id": attempt["id"], "task_id": attempt["task_id"], "kind": attempt["kind"], "title": attempt["title"], "candidate": attempt["candidate"], "submitted": done, "answers": answers,
           "seconds_left": max(0, attempt["ends_at"] - now()) if attempt["ends_at"] and not done else None, "result": json.loads(attempt["result"]) if done else None}
    hidden = () if done else ("answer", "explanation")
    out["questions"] = [{k: v for k, v in q.items() if k not in hidden} for q in json.loads(attempt["questions"])]
    return out

def purge(db, role):
    cutoff, key = now() - role["retention_days"] * DAY, role["id"]
    db.execute("DELETE FROM companion_entries WHERE role_id=? AND (created_at<? OR (status='pending' AND created_at<?))", (key, cutoff, now() - DAY))
    db.execute("DELETE FROM companion_attempts WHERE role_id=? AND created_at<?", (key, cutoff))
    db.execute("DELETE FROM companion_attempts WHERE role_id=? AND kind='practice' AND created_at<?", (key, now() - DAY))

# ---------- routes ----------

def new_reference():
    return "AD-" + secrets.token_hex(3).upper()

def fill_questions(db, who, role_id, questions):
    db.execute("DELETE FROM companion_questions WHERE role_id=? AND tenant_id=?", (role_id, who["tenant_id"]))
    for i, q in enumerate(questions):
        db.execute("INSERT INTO companion_questions VALUES (?,?,?,?,?,?,?,?,?)", (new_id(), who["tenant_id"], role_id, i, q.subject.strip(), q.text.strip(), json.dumps(q.options), q.answer, q.explanation.strip()))

def add(db, who, template):
    """A new role from one of the starting points."""
    start_from = TEMPLATES[template]["role"]
    role, role_id = Role(**{k: v for k, v in start_from.items() if k not in ("content", "questions")}, languages=tongue.ORDER if template in tongue.SAMPLES else []), new_id()
    if db.execute("SELECT COUNT(*) AS n FROM companion_roles WHERE tenant_id=?", (who["tenant_id"],)).fetchone()["n"] >= 50:
        raise HTTPException(409, "You have 50 roles. Remove one first.")
    db.execute("INSERT INTO companion_roles VALUES (?,?,?,1,?)", (role_id, who["tenant_id"], json.dumps(role.model_dump()), time.time_ns() // 1_000_000))
    for item in start_from["content"] + tongue.SAMPLES.get(template, []):
        db.execute("INSERT INTO companion_knowledge VALUES (?,?,?,?,?,?)", (new_id(), who["tenant_id"], PREFIX + role_id, item["title"], item["text"], now()))
    fill_questions(db, who, role_id, [Question(**q) for q in start_from["questions"]])
    audit(db, who, "role_added", role_id)
    return role_id

def build(client, manager, running, limit):
    api = APIRouter()

    def reader(role_id: str, who=Depends(client)):
        """Someone allowed to see the records of this role."""
        with connection() as db:
            if who["kind"] != "web" or not staff.may_see(db, who, role_id):
                raise HTTPException(403, "Ask an owner or admin for access to these records")
        return who

    def on_role(who=Depends(client)):
        if who["kind"] != "device" or not who["role_id"]:
            raise HTTPException(403, "This device has no role")
        running(who)
        limit(("role", who["id"]), 240, 60)
        return who

    def task_of(db, who, task_id, *kinds):
        role = device_role(db, who)
        task = next((t for t in role["tasks"] if t["id"] == task_id and t["kind"] in kinds), None)
        if not task:
            raise HTTPException(404, "This device does not have that task")
        return role, task

    # The device doing its job

    @api.post("/v1/forms/{task_id}/check")
    def check_field(task_id: str, body: FieldCheck, who=Depends(on_role)):
        with connection() as db:
            role, task = task_of(db, who, task_id, "form")
            field = next((f for f in task["fields"] if f["key"] == body.key), None)
            if not field:
                raise HTTPException(404, "Question not found")
            if field["type"] == "reference":
                limit(("reference", who["id"]), 10, 60)  # stops someone guessing numbers
            value = from_speech(field, body.value, role, body.language or role["language"]) if body.spoken else body.value
            value, problem = clean(field, value, finder(db, who))
            staff.raise_alert(db, who, body.value)  # now, because they may never finish the form
        alert, spoken = alert_for([body.value], body.language or role["language"])
        return {"value": value, "problem": problem, "alert": alert, "alert_language": spoken}

    @api.post("/v1/forms/{task_id}/fill")
    def fill(task_id: str, body: FormWords, who=Depends(on_role)):
        """Fill in what one free answer covers. The device asks for the rest, and the person checks all of it."""
        limit(("fill", who["id"]), 6, 60)
        with connection() as db:
            role, task = task_of(db, who, task_id, "form")
            if open_attempt(db, who, "exam"):
                raise HTTPException(403, "Finish the exam first")
            if task["consent"] and not body.consent:
                raise HTTPException(422, "Consent is needed before these details can be used")
            staff.raise_alert(db, who, body.text)
        alert, spoken = alert_for([body.text], body.language or role["language"])
        found = brain.read_details(who, body.text, task["fields"], datetime.now())
        values = {}
        with connection() as db:
            for field in task["fields"]:
                value, problem = clean({**field, "required": False}, found.get(field["key"]), finder(db, who))
                if value and not problem and heard(field, value, body.text):
                    values[field["key"]] = value
        return {"values": values, "alert": alert, "alert_language": spoken}

    @api.post("/v1/forms/{task_id}/preview", status_code=201)
    def preview(task_id: str, body: FormPreview, who=Depends(on_role)):
        with connection() as db:
            role, task = task_of(db, who, task_id, "form")
            if open_attempt(db, who, "exam"):
                raise HTTPException(403, "Finish the exam first")
            if task["consent"] and not body.consent:
                raise HTTPException(422, "Consent is needed before these details can be used")
            if set(body.values) - {f["key"] for f in task["fields"]}:
                raise HTTPException(422, "This form changed. Please start again.")
            rows, problems = [], {}
            for field in task["fields"]:
                value, problem = clean(field, body.values.get(field["key"]), finder(db, who))
                if problem:
                    problems[field["key"]] = problem
                rows.append({"key": field["key"], "label": field["label"], "value": value})
            if problems:
                first = next(f["label"] for f in task["fields"] if f["key"] in problems)
                raise HTTPException(422, f"{first}: {next(iter(problems.values()))}")
            purge(db, role)
            entry, token = new_id(), secrets.token_urlsafe(24)
            code = body.language if body.language in offered(role) else role["language"]
            saved = {"values": rows, "language": code, "consent": said(role, task["consent"], code), "consent_at": now() if task["consent"] else None}
            db.execute("INSERT INTO companion_entries VALUES (?,?,?,?,?,?,?,'pending',?,?,NULL,?)",
                       (entry, who["tenant_id"], role["id"], task["id"], task["title"], who["id"], json.dumps(saved), identity.digest(token), now() + APPROVAL_SECONDS, now()))
        alert, spoken = alert_for((r["value"] for r in rows), code)
        return {"entry_id": entry, "values": rows, "approval_token": token, "alert": alert, "alert_language": spoken}

    @api.post("/v1/entries/{entry_id}/confirm")
    def confirm(entry_id: str, body: Approval, who=Depends(on_role)):
        reference = new_reference()
        with connection() as db:
            done = db.execute("UPDATE companion_entries SET status='new',reference=? WHERE id=? AND device_id=? AND role_id=? AND token_hash=? AND expires_at>? AND status='pending'",
                              (reference, entry_id, who["id"], who["role_id"], identity.digest(body.approval_token), now()))
            row = db.execute("SELECT * FROM companion_entries WHERE id=? AND device_id=? AND token_hash=? AND status<>'pending'", (entry_id, who["id"], identity.digest(body.approval_token))).fetchone()
            if not row:
                raise HTTPException(409, "This took too long. Please start again.")
            role, doctor = device_role(db, who), None
            if done.rowcount:
                audit(db, who, "entry_confirmed", entry_id)
                if role["visit"] == "reception":
                    doctor = visits.begin(db, who, role, row, reference)
            task = next((t for t in role["tasks"] if t["id"] == row["task_id"]), {})
        visits.hospital.wake.set()
        # A repeated confirmation, for example after a lost reply, returns the same reference.
        return {"reference": row["reference"], "message": said(role, task.get("done_message", ""), json.loads(row["body"]).get("language")), "doctor": doctor}

    @api.delete("/v1/entries/{entry_id}", status_code=204)
    def abandon(entry_id: str, who=Depends(on_role)):
        with connection() as db:
            db.execute("DELETE FROM companion_entries WHERE id=? AND device_id=? AND status='pending'", (entry_id, who["id"]))
        return Response(status_code=204)

    @api.post("/v1/exams/{task_id}/start", status_code=201)
    def start(task_id: str, body: Start, who=Depends(on_role)):
        with connection() as db:
            db.execute("BEGIN IMMEDIATE")
            role, task = task_of(db, who, task_id, "exam", "practice")
            current, exam = open_attempt(db, who), task["kind"] == "exam"
            if current and current["kind"] == "exam":
                raise HTTPException(409, "An exam is already running on this device")
            if current:
                db.execute("DELETE FROM companion_attempts WHERE id=?", (current["id"],))
            name, roll = body.name.strip(), body.roll_number.strip()
            if exam and not (name and roll):
                raise HTTPException(422, "Enter your name and roll number")
            if body.subject and body.subject not in task["subjects"]:
                raise HTTPException(422, "Choose a subject from the list")
            purge(db, role)
            bank = [{**dict(r), "options": json.loads(r["options"])} for r in db.execute("SELECT id,subject,text,options,answer,explanation FROM companion_questions WHERE tenant_id=? AND role_id=? ORDER BY position", (who["tenant_id"], role["id"]))]
            questions = choose(bank, [body.subject] if body.subject and not exam else task["subjects"], task["question_count"])
            if not questions:
                raise HTTPException(409, "There are no questions for this yet. Please tell your teacher.")
            marks = {"correct": task["correct_marks"], "wrong": task["wrong_marks"]} if exam else {"correct": 1, "wrong": 0}
            aid = new_id()
            db.execute("INSERT INTO companion_attempts VALUES (?,?,?,?,?,?,?,?,?,?,?,'{}',?,NULL,NULL,?)",
                       (aid, who["tenant_id"], role["id"], task["id"], task["title"], who["id"], task["kind"], name if exam else "", roll if exam else "", json.dumps(questions), json.dumps(marks), now() + task["minutes"] * 60 if exam else None, now()))
            return show(dict(db.execute("SELECT * FROM companion_attempts WHERE id=?", (aid,)).fetchone()))

    @api.get("/v1/attempts/current")
    def current(who=Depends(on_role)):
        with connection() as db:
            attempt = open_attempt(db, who, "exam")
            return {"attempt": show(attempt) if attempt else None}

    def own_attempt(db, who, attempt_id):
        db.execute("BEGIN IMMEDIATE")
        settle(db, who["tenant_id"])
        row = db.execute("SELECT * FROM companion_attempts WHERE id=? AND tenant_id=? AND device_id=?", (attempt_id, who["tenant_id"], who["id"])).fetchone()
        if not row:
            raise HTTPException(404, "Exam not found")
        return dict(row)

    def record(db, attempt, answers):
        sizes = {q["id"]: len(q["options"]) for q in json.loads(attempt["questions"])}
        if any(k not in sizes or (v is not None and not 0 <= v < sizes[k]) for k, v in answers.items()):
            raise HTTPException(422, "That answer is not one of the options")
        merged = {k: v for k, v in {**json.loads(attempt["answers"]), **answers}.items() if v is not None}
        attempt["answers"] = json.dumps(merged)
        db.execute("UPDATE companion_attempts SET answers=? WHERE id=?", (attempt["answers"], attempt["id"]))

    @api.put("/v1/attempts/{attempt_id}/answers")
    def answer(attempt_id: str, body: Answers, who=Depends(on_role)):
        with connection() as db:
            attempt = own_attempt(db, who, attempt_id)
            if attempt["submitted_at"] is None:
                if attempt["kind"] != "exam":
                    raise HTTPException(409, "Use check for practice")
                record(db, attempt, body.answers)
            return {"submitted": attempt["submitted_at"] is not None, "seconds_left": max(0, attempt["ends_at"] - now()) if attempt["ends_at"] else None}

    @api.post("/v1/attempts/{attempt_id}/check")
    def check(attempt_id: str, body: Check, who=Depends(on_role)):
        with connection() as db:
            attempt = own_attempt(db, who, attempt_id)
            if attempt["kind"] != "practice":
                raise HTTPException(403, "Answers are shown after the exam")
            question = next((q for q in json.loads(attempt["questions"]) if q["id"] == body.question_id), None)
            if not question:
                raise HTTPException(404, "Question not found")
            if body.question_id not in json.loads(attempt["answers"]):
                record(db, attempt, {body.question_id: body.choice})
            return {"correct": body.choice == question["answer"], "answer": question["answer"], "explanation": question["explanation"]}

    @api.post("/v1/attempts/{attempt_id}/submit")
    def submit(attempt_id: str, body: Answers, who=Depends(on_role)):
        with connection() as db:
            attempt = own_attempt(db, who, attempt_id)
            if attempt["submitted_at"] is None:
                if attempt["kind"] == "exam":
                    record(db, attempt, body.answers)
                attempt = finish(db, attempt, now())
                audit(db, who, "exam_submitted", attempt_id)
            return show(attempt)

    # The business setting it up

    def save(db, who, role_id, role):
        body = role.model_dump()
        done = db.execute("UPDATE companion_roles SET body=?,version=version+1 WHERE id=? AND tenant_id=?", (json.dumps(body), role_id, who["tenant_id"]))
        if not done.rowcount:
            raise HTTPException(404, "Role not found")

    @api.get("/v1/roles")
    def list_roles(who=Depends(manager)):
        with connection() as db:
            roles = [_load(r) for r in db.execute("SELECT * FROM companion_roles WHERE tenant_id=? ORDER BY created_at,id", (who["tenant_id"],))]
            counts = {r["role_id"]: r["n"] for r in db.execute("SELECT role_id,COUNT(*) AS n FROM companion_devices WHERE tenant_id=? AND role_id IS NOT NULL GROUP BY role_id", (who["tenant_id"],))}
        return {"roles": [{"id": r["id"], "name": r["name"], "tasks": [t["title"] for t in r["tasks"]], "devices": counts.get(r["id"], 0)} for r in roles],
                "templates": [{"id": k, "label": t["label"], "summary": t["summary"]} for k, t in TEMPLATES.items()]}

    @api.post("/v1/roles", status_code=201)
    def add_role(body: NewRole, who=Depends(manager)):
        if body.template not in TEMPLATES:
            raise HTTPException(422, "Choose a starting point from the list")
        with connection() as db:
            role_id = add(db, who, body.template)
        return {"id": role_id}

    @api.get("/v1/roles/{role_id}")
    def get_role(role_id: str, who=Depends(manager)):
        with connection() as db:
            role = role_of(db, who["tenant_id"], role_id)
            content = [dict(r) for r in db.execute("SELECT id,title FROM companion_knowledge WHERE tenant_id=? AND domain=? ORDER BY title,id", (who["tenant_id"], PREFIX + role_id))]
            subjects = {r["subject"]: r["n"] for r in db.execute("SELECT subject,COUNT(*) AS n FROM companion_questions WHERE tenant_id=? AND role_id=? GROUP BY subject ORDER BY subject", (who["tenant_id"], role_id))}
            devices = [dict(r) for r in db.execute("SELECT d.id,d.model,d.app_version,d.last_seen,h.battery,h.charging FROM companion_devices d LEFT JOIN companion_health h ON h.device_id=d.id WHERE d.tenant_id=? AND d.role_id=? AND d.kind='device' ORDER BY d.last_seen DESC", (who["tenant_id"], role_id))]
        return {"role": role, "texts": texts(role), "content": content, "questions": subjects, "devices": [{**d, "charging": None if d["charging"] is None else bool(d["charging"]), "online": d["last_seen"] > now() - 120} for d in devices]}

    @api.put("/v1/roles/{role_id}", status_code=204)
    def save_role(role_id: str, body: Role, who=Depends(manager)):
        with connection() as db:
            save(db, who, role_id, body)
            audit(db, who, "role_changed", role_id)
        return Response(status_code=204)

    @api.delete("/v1/roles/{role_id}", status_code=204)
    def delete_role(role_id: str, who=Depends(manager)):
        with connection() as db:
            role_of(db, who["tenant_id"], role_id)
            if db.execute("SELECT 1 FROM companion_devices WHERE tenant_id=? AND role_id=?", (who["tenant_id"], role_id)).fetchone():
                raise HTTPException(409, "Disconnect the devices using this role first")
            if db.execute("SELECT 1 FROM companion_entries WHERE role_id=? AND status<>'pending'", (role_id,)).fetchone() or db.execute("SELECT 1 FROM companion_attempts WHERE role_id=? AND kind='exam'", (role_id,)).fetchone():
                raise HTTPException(409, "This role still has records. Download and delete them first.")
            for table in ("companion_questions", "companion_entries", "companion_attempts", "companion_pairings"):
                db.execute(f"DELETE FROM {table} WHERE role_id=?", (role_id,))
            db.execute("DELETE FROM companion_knowledge WHERE tenant_id=? AND domain=?", (who["tenant_id"], PREFIX + role_id))
            for table in ("companion_access", "companion_alerts"):
                db.execute(f"DELETE FROM {table} WHERE role_id=?", (role_id,))
            db.execute("DELETE FROM companion_roles WHERE id=?", (role_id,))
            audit(db, who, "role_deleted", role_id)
        return Response(status_code=204)

    @api.post("/v1/roles/{role_id}/content", status_code=201)
    def add_content(role_id: str, body: Content, who=Depends(manager)):
        kid = new_id()
        with connection() as db:
            role_of(db, who["tenant_id"], role_id)
            if db.execute("SELECT COUNT(*) AS n FROM companion_knowledge WHERE tenant_id=? AND domain=?", (who["tenant_id"], PREFIX + role_id)).fetchone()["n"] >= 200:
                raise HTTPException(409, "This role has 200 texts. Remove one first.")
            db.execute("INSERT INTO companion_knowledge VALUES (?,?,?,?,?,?)", (kid, who["tenant_id"], PREFIX + role_id, body.title, body.text.replace("\r\n", "\n"), now()))
            audit(db, who, "knowledge_added", kid)
        return {"id": kid}

    @api.put("/v1/roles/{role_id}/questions")
    def set_questions(role_id: str, body: Questions, who=Depends(manager)):
        with connection() as db:
            role_of(db, who["tenant_id"], role_id)
            fill_questions(db, who, role_id, body.questions)
            audit(db, who, "questions_replaced", role_id)
        return {"count": len(body.questions)}

    @api.put("/v1/devices/{device_id}/role", status_code=204)
    def assign(device_id: str, body: DeviceRole, who=Depends(manager)):
        with connection() as db:
            if body.role_id:
                role_of(db, who["tenant_id"], body.role_id)
            # The jump of 1000 keeps config_version rising when the new role has a lower version.
            # Leaving a role keeps the device shared, so it never opens someone's personal memory.
            done = db.execute("UPDATE companion_devices SET role_id=?,mode='shared',config_version=config_version+1000 WHERE id=? AND tenant_id=? AND kind='device'", (body.role_id, device_id, who["tenant_id"]))
            if not done.rowcount:
                raise HTTPException(404, "Device not found")
            audit(db, who, "device_role_changed", device_id)
        return Response(status_code=204)

    @api.delete("/v1/roles/{role_id}/devices/{device_id}", status_code=204)
    def disconnect(role_id: str, device_id: str, who=Depends(manager)):
        with connection() as db:
            done = db.execute("DELETE FROM companion_devices WHERE id=? AND role_id=? AND tenant_id=? AND kind='device'", (device_id, role_id, who["tenant_id"]))
            if not done.rowcount:
                raise HTTPException(404, "Device not found")
            audit(db, who, "device_revoked", device_id)
        return Response(status_code=204)

    # Records the role collected

    @api.get("/v1/roles/{role_id}/entries")
    def entries(role_id: str, who=Depends(reader)):
        with connection() as db:
            role = role_of(db, who["tenant_id"], role_id)
            purge(db, role)
            rows = db.execute("SELECT id,task_id,title,body,status,reference,created_at FROM companion_entries WHERE role_id=? AND tenant_id=? AND status<>'pending' ORDER BY created_at DESC,id LIMIT 500", (role_id, who["tenant_id"])).fetchall()
            links = {f["key"] for t in role["tasks"] if t["kind"] == "form" for f in t["fields"] if f["type"] == "reference"}
            out = []
            for r in rows:
                entry = {**{k: r[k] for k in ("id", "task_id", "title", "status", "reference", "created_at")}, "values": json.loads(r["body"])["values"], "linked": None}
                entry["urgent"] = r["status"] == "new" and alert_for(v["value"] for v in entry["values"])[0] is not None
                code = next((v["value"] for v in entry["values"] if v["key"] in links and v["value"]), None)
                source = code and db.execute("SELECT title,body FROM companion_entries WHERE tenant_id=? AND reference=?", (who["tenant_id"], code)).fetchone()
                if source:
                    entry["linked"] = {"title": source["title"], "reference": code, "values": json.loads(source["body"])["values"]}
                out.append(entry)
            audit(db, who, "entries_read", role_id)
        return {"entries": sorted(out, key=lambda e: not e["urgent"]), "retention_days": role["retention_days"], "name": role["name"]}

    @api.post("/v1/roles/{role_id}/entries/{entry_id}/done", status_code=204)
    def entry_done(role_id: str, entry_id: str, who=Depends(reader)):
        with connection() as db:
            if not db.execute("UPDATE companion_entries SET status='done' WHERE id=? AND role_id=? AND tenant_id=? AND status='new'", (entry_id, role_id, who["tenant_id"])).rowcount:
                raise HTTPException(404, "Entry not found")
            audit(db, who, "entry_done", entry_id)
        return Response(status_code=204)

    @api.delete("/v1/roles/{role_id}/entries/{entry_id}", status_code=204)
    def entry_delete(role_id: str, entry_id: str, who=Depends(manager)):
        with connection() as db:
            if not db.execute("DELETE FROM companion_entries WHERE id=? AND role_id=? AND tenant_id=?", (entry_id, role_id, who["tenant_id"])).rowcount:
                raise HTTPException(404, "Entry not found")
            visits.forget(db, entry_id)
            audit(db, who, "entry_deleted", entry_id)
        return Response(status_code=204)

    @api.get("/v1/roles/{role_id}/results")
    def results(role_id: str, who=Depends(reader)):
        with connection() as db:
            role = role_of(db, who["tenant_id"], role_id)
            settle(db, who["tenant_id"])
            purge(db, role)
            rows = db.execute("SELECT id,title,candidate,roll_number,result,submitted_at FROM companion_attempts WHERE role_id=? AND tenant_id=? AND kind='exam' AND submitted_at IS NOT NULL ORDER BY submitted_at DESC,id LIMIT 500", (role_id, who["tenant_id"])).fetchall()
            audit(db, who, "results_read", role_id)
        return {"results": [{**dict(r), "result": json.loads(r["result"])} for r in rows]}

    @api.delete("/v1/roles/{role_id}/results/{attempt_id}", status_code=204)
    def result_delete(role_id: str, attempt_id: str, who=Depends(manager)):
        with connection() as db:
            if not db.execute("DELETE FROM companion_attempts WHERE id=? AND role_id=? AND tenant_id=?", (attempt_id, role_id, who["tenant_id"])).rowcount:
                raise HTTPException(404, "Result not found")
            audit(db, who, "result_deleted", attempt_id)
        return Response(status_code=204)

    return api
