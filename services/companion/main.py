"""Aadhi Companion API and web app.

Phones, browsers and the Aadhi device all hold a companion-only token. It cannot
open the AADHI workspace, and a workspace token cannot open the companion.
"""
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal
from zoneinfo import ZoneInfo
import json
import os
import secrets
import sqlite3
import time
from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import AfterValidator, BaseModel, Field, field_validator
from services.core import assistant, identity, storage
from . import ai, brain, compounder, demo, hospital, roles, speech, staff, updates, visits, voice
from . import language as tongue
from .store import audit, connection, initialize, load, new_id, now

ROOT = Path(__file__).resolve().parents[2]
DAY = 86400
WEB_TOKEN_DAYS, DEVICE_TOKEN_DAYS, HISTORY_DAYS = 30, 365, 30
APPROVAL_SECONDS, PAIRING_SECONDS = 300, 900
SETTINGS = {"companion_name": "Aadhi", "kind": "personal", "domains": [d["id"] for d in brain.DOMAINS]}
PROFILE = {"display_name": "", "language": "en-IN", "timezone": "Asia/Kolkata", "domain": "personal", "ready": False}

@asynccontextmanager
async def lifespan(app):
    storage.initialize()
    initialize()
    stop = hospital.run(compounder.needs_choice)
    yield
    stop()

app = FastAPI(title="Aadhi Companion", version="0.1.0", lifespan=lifespan)
bearer = HTTPBearer(auto_error=False)

@app.middleware("http")
async def headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Robots-Tag"] = "noindex"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(self), geolocation=()"
    if not request.url.path.startswith("/docs"):
        response.headers["Content-Security-Policy"] = "default-src 'self'; object-src 'none'; frame-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    response.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/v1/") else "no-cache"
    return response

@app.exception_handler(sqlite3.IntegrityError)
async def conflict(request, exc):
    return JSONResponse({"detail": "That conflicts with something already saved"}, 409)

# ---------- limits and identity ----------

_hits, _hits_lock = defaultdict(deque), Lock()

def limit(key, count, seconds):
    """Per-process limit. The public gateway must add its own per-address limit."""
    current = time.monotonic()
    with _hits_lock:
        if len(_hits) > 10000:
            _hits.clear()
        hits = _hits[key]
        while hits and hits[0] < current - seconds:
            hits.popleft()
        if len(hits) >= count:
            raise HTTPException(429, "Too many attempts. Please wait a little and try again.")
        hits.append(current)

def find_client(db, token):
    row = db.execute("""SELECT d.*,m.role FROM companion_devices d JOIN memberships m ON m.tenant_id=d.tenant_id AND m.user_id=d.user_id
                        WHERE d.token_hash=? AND d.expires_at>?""", (identity.digest(token), now())).fetchone()
    return dict(row) if row else None

def client(auth: HTTPAuthorizationCredentials = Depends(bearer)):
    with connection() as db:
        who = find_client(db, auth.credentials) if auth else None
        if not who:
            raise HTTPException(401, "Please sign in again", headers={"WWW-Authenticate": "Bearer"})
        return who

def account(who=Depends(client)):
    if who["kind"] != "web":
        raise HTTPException(403, "Use the companion app for this")
    return who

def personal(who=Depends(client)):
    if who["mode"] != "personal":
        raise HTTPException(403, "Not available on a shared device")
    return who

def manager(who=Depends(account)):
    if who["role"] not in ("owner", "admin"):
        raise HTTPException(403, "Only an owner or admin can do this")
    return who

def issue(db, tenant, user, kind, mode="personal", model="browser", version="", role_id=None):
    token, device = secrets.token_urlsafe(32), new_id()
    days = WEB_TOKEN_DAYS if kind == "web" else DEVICE_TOKEN_DAYS
    db.execute("INSERT INTO companion_devices VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (device, tenant, user, identity.digest(token), kind, mode, model, version, 0, 1, role_id, 1, now(), now() + days * DAY))
    return device, token

def settings_of(db, tenant):
    row = db.execute("SELECT body,version FROM companion_settings WHERE tenant_id=?", (tenant,)).fetchone()
    return load(row, SETTINGS), row["version"] if row else 0

def profile_of(db, who):
    return load(db.execute("SELECT body FROM companion_profiles WHERE tenant_id=? AND user_id=?", (who["tenant_id"], who["user_id"])).fetchone(), PROFILE)

def save_settings(db, tenant, body):
    db.execute("""INSERT INTO companion_settings VALUES (?,?,1) ON CONFLICT(tenant_id)
                  DO UPDATE SET body=excluded.body,version=companion_settings.version+1""", (tenant, json.dumps(body)))

def domain_cards(db, tenant, settings):
    cards = []
    for d in (d for d in brain.DOMAINS if d["id"] in settings["domains"]):
        sources, tries = sources_for(db, tenant, d["id"]), d["suggestions"]
        if sources is not d["sources"]:
            # Own content replaced the samples, so drop questions only the samples answer.
            tries = [f"Tell me about {sources[0]['title']}"] + [t for t in tries if brain.retrieve(t, sources) or not brain.retrieve(t, d["sources"])]
        cards.append({**{k: d[k] for k in ("id", "name", "summary", "hello")}, "suggestions": tries})
    return cards

def known_language(value):
    if value not in brain.LANGUAGES:
        raise ValueError("Unsupported language")
    return value

Language = Annotated[str, AfterValidator(known_language)]

# ---------- account ----------

class SignIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=1024)

class SignUp(SignIn):
    organisation: str | None = Field(default=None, max_length=120)
    signup_code: str = Field(default="", max_length=80)

@app.get("/v1/site")
def site():
    """What the sign-in page and the device page need to know before anyone signs in."""
    return {"test": os.environ.get("AADHI_TEST_SITE") == "1", "signup_code": bool(os.environ.get("AADHI_SIGNUP_CODE"))}

@app.get("/v1/health")
def health():
    with connection() as db:
        db.execute("SELECT id FROM companion_devices WHERE 1=0")
        own = db.execute("SELECT COUNT(*) AS n FROM companion_ai").fetchone()["n"] if os.environ.get("AADHI_TEST_SITE") == "1" else 0
    return {"status": "ok", "model_enabled": assistant.enabled(), **({"own_models": own} if own else {})}

@app.post("/v1/account", status_code=201)
def sign_up(body: SignUp):
    limit(("signup", body.email.lower()), 5, 300)
    code = os.environ.get("AADHI_SIGNUP_CODE")
    if code:
        limit("signup-code", 30, 600)  # for everyone together, so the code can't be guessed
        if not secrets.compare_digest(body.signup_code.strip().encode(), code.encode()):
            raise HTTPException(403, "That access code is not right")
    organisation = (body.organisation or "").strip()
    try:
        made = identity.register(body.email, body.password, organisation or "Personal")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Could not create this account. If you already have one, sign in.")
    with connection() as db:
        save_settings(db, made["tenant_id"], {**SETTINGS, "kind": "organisation" if organisation else "personal"})
        _, token = issue(db, made["tenant_id"], made["user_id"], "web")
    return {"token": token}

@app.post("/v1/login")
def sign_in(body: SignIn):
    limit(("login", body.email.strip().lower()), 10, 300)
    core = identity.login(body.email, body.password)
    if not core:
        raise HTTPException(401, "Email or password is incorrect")
    user = identity.authenticate(core)
    identity.logout(core)
    with connection() as db:
        db.execute("DELETE FROM companion_devices WHERE user_id=? AND expires_at<=?", (user, now()))
        space = db.execute("""SELECT m.tenant_id FROM memberships m LEFT JOIN companion_devices d ON d.tenant_id=m.tenant_id AND d.user_id=m.user_id
                              WHERE m.user_id=? GROUP BY m.tenant_id ORDER BY COALESCE(MAX(d.last_seen),0) DESC,m.tenant_id LIMIT 1""", (user,)).fetchone()
        if not space:
            raise HTTPException(403, "This account has no space")
        _, token = issue(db, space["tenant_id"], user, "web")
    return {"token": token}

@app.post("/v1/logout", status_code=204)
def sign_out(who=Depends(account)):
    with connection() as db:
        db.execute("DELETE FROM companion_devices WHERE id=?", (who["id"],))
    return Response(status_code=204)

@app.get("/v1/me")
def me(who=Depends(account)):
    with connection() as db:
        db.execute("UPDATE companion_devices SET last_seen=? WHERE id=?", (now(), who["id"]))
        settings, _ = settings_of(db, who["tenant_id"])
        spaces = [dict(r) for r in db.execute("SELECT t.id,t.name,m.role FROM tenants t JOIN memberships m ON m.tenant_id=t.id WHERE m.user_id=? ORDER BY t.name,t.id", (who["user_id"],))]
        return {"profile": profile_of(db, who), "space": {"id": who["tenant_id"], "role": who["role"], **settings}, "spaces": spaces,
                "domains": domain_cards(db, who["tenant_id"], settings), "all_domains": [{"id": d["id"], "name": d["name"]} for d in brain.DOMAINS],
                "languages": brain.LANGUAGES, "model_enabled": ai.enabled(who["tenant_id"])}

class Profile(BaseModel):
    display_name: str = Field(min_length=1, max_length=60)
    language: Language
    timezone: str = Field(max_length=60)
    domain: str = Field(max_length=40)

    @field_validator("timezone")
    @classmethod
    def known_zone(cls, value):
        try:
            ZoneInfo(value)
        except Exception:
            raise ValueError("Unknown time zone")
        return value

@app.put("/v1/me/profile")
def save_profile(body: Profile, who=Depends(account)):
    with connection() as db:
        settings, _ = settings_of(db, who["tenant_id"])
        if body.domain not in settings["domains"]:
            raise HTTPException(422, "That area is not available")
        value = {**body.model_dump(), "display_name": body.display_name.strip(), "ready": True}
        db.execute("INSERT INTO companion_profiles VALUES (?,?,?) ON CONFLICT(tenant_id,user_id) DO UPDATE SET body=excluded.body",
                   (who["tenant_id"], who["user_id"], json.dumps(value)))
        db.execute("UPDATE companion_devices SET config_version=config_version+1 WHERE tenant_id=? AND user_id=?", (who["tenant_id"], who["user_id"]))
        return value

class Space(BaseModel):
    tenant_id: str = Field(max_length=64)

def move(db, who, tenant):
    identity.require_membership(db, who["user_id"], tenant)
    db.execute("UPDATE companion_devices SET tenant_id=?,last_seen=? WHERE id=?", (tenant, now(), who["id"]))

@app.put("/v1/me/space", status_code=204)
def switch_space(body: Space, who=Depends(account)):
    with connection() as db:
        try:
            move(db, who, body.tenant_id)
        except PermissionError:
            raise HTTPException(404, "Space not found")
    return Response(status_code=204)

class Code(BaseModel):
    code: str = Field(min_length=20, max_length=80)

@app.post("/v1/me/join", status_code=204)
def join(body: Code, who=Depends(account)):
    limit(("join", who["user_id"]), 10, 300)
    try:
        tenant = identity.accept_invitation(who["user_id"], body.code)["tenant_id"]
    except LookupError:
        raise HTTPException(404, "This invitation is invalid, expired, or for another email")
    with connection() as db:
        move(db, who, tenant)
    return Response(status_code=204)

@app.get("/v1/me/data")
def export(who=Depends(account)):
    mine = (who["tenant_id"], who["user_id"])
    with connection() as db:
        def rows(sql):
            return [dict(r) for r in db.execute(sql, mine)]
        return {"profile": profile_of(db, who),
                "memories": rows("SELECT text,created_at FROM companion_memories WHERE tenant_id=? AND user_id=? AND confirmed=1"),
                "reminders": rows("SELECT text,due_at,daily FROM companion_reminders WHERE tenant_id=? AND user_id=?"),
                "requests": rows("SELECT title,fields,status,reference FROM companion_actions WHERE tenant_id=? AND user_id=? AND status<>'pending'"),
                "conversation": rows("SELECT t.user_text,t.response,t.created_at FROM companion_turns t JOIN companion_sessions s ON s.id=t.session_id WHERE s.tenant_id=? AND s.user_id=? ORDER BY t.created_at")}

@app.delete("/v1/me/data", status_code=204)
def erase(who=Depends(account)):
    mine = (who["tenant_id"], who["user_id"])
    with connection() as db:
        db.execute("DELETE FROM companion_turns WHERE session_id IN (SELECT id FROM companion_sessions WHERE tenant_id=? AND user_id=?)", mine)
        for table in ("companion_sessions", "companion_memories", "companion_reminders"):
            db.execute(f"DELETE FROM {table} WHERE tenant_id=? AND user_id=?", mine)
        db.execute("DELETE FROM companion_actions WHERE tenant_id=? AND user_id=? AND status='pending'", mine)
        audit(db, who, "data_erased")
    return Response(status_code=204)

# ---------- Aadhi devices ----------

class Pairing(BaseModel):
    mode: Literal["personal", "shared"] = "personal"
    role_id: str | None = Field(default=None, max_length=64)

class Register(BaseModel):
    provisioning_token: str = Field(min_length=20, max_length=80)
    model: str = Field(min_length=1, max_length=80)
    app_version: str = Field(min_length=1, max_length=40)

class Heartbeat(BaseModel):
    app_version: str = Field(min_length=1, max_length=40)
    config_version: int = Field(ge=0)
    version_code: int | None = Field(default=None, ge=0, le=2_100_000_000)
    battery_percent: int | None = Field(default=None, ge=0, le=100)
    charging: bool | None = None

class DeviceSwitches(BaseModel):
    camera_enabled: bool
    mic_enabled: bool

@app.post("/v1/devices/pairings", status_code=201)
def pair(body: Pairing, who=Depends(account)):
    if (body.mode == "shared" or body.role_id) and who["role"] not in ("owner", "admin"):
        raise HTTPException(403, "Only an owner or admin can add a shared device")
    mode = "shared" if body.role_id else body.mode
    token = secrets.token_urlsafe(24)
    with connection() as db:
        db.execute("DELETE FROM companion_pairings WHERE expires_at<=?", (now(),))
        if body.role_id:
            roles.role_of(db, who["tenant_id"], body.role_id)
        db.execute("INSERT INTO companion_pairings VALUES (?,?,?,?,?,?)", (identity.digest(token), who["tenant_id"], who["user_id"], mode, body.role_id, now() + PAIRING_SECONDS))
    return {"provisioning_token": token, "expires_in": PAIRING_SECONDS}

@app.post("/v1/devices/register", status_code=201)
def register_device(body: Register):
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        key = identity.digest(body.provisioning_token)
        row = db.execute("""SELECT p.* FROM companion_pairings p JOIN memberships m ON m.tenant_id=p.tenant_id AND m.user_id=p.user_id
                            WHERE p.token_hash=? AND p.expires_at>?""", (key, now())).fetchone()
        if not row:
            raise HTTPException(401, "This setup code is invalid or expired")
        db.execute("DELETE FROM companion_pairings WHERE token_hash=?", (key,))
        device, token = issue(db, row["tenant_id"], row["user_id"], "device", row["mode"], body.model, body.app_version, row["role_id"])
        audit(db, {"tenant_id": row["tenant_id"], "user_id": row["user_id"], "id": device}, "device_registered", body.model)
    return {"device_id": device, "device_token": token}

# A new device shows six digits, like a television. Someone signed in types them here. The digits only
# point at the device: its token goes to whoever holds the long secret, which never leaves the device.
CLAIM_SECONDS = 600

class NewClaim(BaseModel):
    model: str = Field(min_length=1, max_length=80)
    app_version: str = Field(min_length=1, max_length=40)

class Claim(BaseModel):
    claim: str = Field(min_length=20, max_length=100)

class ClaimCode(BaseModel):
    code: str = Field(pattern=r"^\d{6}$")

class Approve(ClaimCode):
    role_id: str | None = Field(default=None, max_length=64)

def claimed(db, who, code):
    """The waiting device that shows this code. Guessing is limited for each person and for everyone together."""
    limit(("claim", who["user_id"]), 10, 600)
    limit("claim-codes", 200, 600)
    row = db.execute("SELECT * FROM companion_claims WHERE code_hash=? AND expires_at>? AND user_id IS NULL", (identity.digest(code), now())).fetchone()
    if not row:
        raise HTTPException(404, "No device shows that code now. Check the digits, or get a new code on the device.")
    return row

@app.post("/v1/devices/claims", status_code=201)
def new_claim(body: NewClaim):
    limit("new-claims", 60, 600)
    claim = secrets.token_urlsafe(32)
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM companion_claims WHERE expires_at<=?", (now(),))
        while True:
            code = f"{secrets.randbelow(1_000_000):06d}"
            if not db.execute("SELECT 1 FROM companion_claims WHERE code_hash=?", (identity.digest(code),)).fetchone():
                break
        db.execute("INSERT INTO companion_claims VALUES (?,?,?,?,NULL,NULL,NULL,NULL,?)", (identity.digest(claim), identity.digest(code), body.model, body.app_version, now() + CLAIM_SECONDS))
    return {"claim": claim, "code": code, "expires_in": CLAIM_SECONDS}

@app.post("/v1/devices/claims/collect")
def collect_claim(body: Claim):
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM companion_claims WHERE claim_hash=? AND expires_at>?", (identity.digest(body.claim), now())).fetchone()
        if not row:
            raise HTTPException(404, "This code expired. Get a new one.")
        if not row["user_id"]:
            return {"status": "waiting"}
        db.execute("DELETE FROM companion_claims WHERE claim_hash=?", (row["claim_hash"],))
        # They may have left, lost the role or removed it since they agreed.
        member = db.execute("SELECT role FROM memberships WHERE tenant_id=? AND user_id=?", (row["tenant_id"], row["user_id"])).fetchone()
        if not member or row["role_id"] and (member["role"] == "member" or not db.execute("SELECT 1 FROM companion_roles WHERE id=? AND tenant_id=?", (row["role_id"], row["tenant_id"])).fetchone()):
            return gone()
        device, token = issue(db, row["tenant_id"], row["user_id"], "device", row["mode"], row["model"], row["app_version"], row["role_id"])
        audit(db, {"tenant_id": row["tenant_id"], "user_id": row["user_id"], "id": device}, "device_registered", row["model"])
    return {"status": "ready", "device_id": device, "device_token": token}

def gone():
    return Response('{"detail":"This code expired. Get a new one."}', status_code=404, media_type="application/json")

@app.post("/v1/devices/claims/look")
def look_claim(body: ClaimCode, who=Depends(account)):
    """Which device it is, so that the person can check before they agree."""
    with connection() as db:
        row = claimed(db, who, body.code)
        return {"model": row["model"], "app_version": row["app_version"]}

@app.post("/v1/devices/claims/approve", status_code=204)
def approve_claim(body: Approve, who=Depends(account)):
    if body.role_id and who["role"] not in ("owner", "admin"):
        raise HTTPException(403, "Only an owner or admin can add a shared device")
    with connection() as db:
        row = claimed(db, who, body.code)
        if body.role_id:
            roles.role_of(db, who["tenant_id"], body.role_id)
        db.execute("UPDATE companion_claims SET tenant_id=?,user_id=?,mode=?,role_id=? WHERE claim_hash=? AND user_id IS NULL", (who["tenant_id"], who["user_id"], "shared" if body.role_id else "personal", body.role_id, row["claim_hash"]))
        audit(db, who, "device_claimed", row["model"])
    return Response(status_code=204)

def own_device(who, device_id):
    """A device may call itself "me", so the role page needs only its token."""
    if device_id not in ("me", who["id"]) or who["kind"] != "device":
        raise HTTPException(404, "Device not found")

def config_version(db, who):
    role = roles.device_role(db, who)
    return settings_of(db, who["tenant_id"])[1] + who["config_version"] + (role["version"] if role else 0)

@app.post("/v1/devices/{device_id}/heartbeat")
def heartbeat(device_id: str, body: Heartbeat, who=Depends(client)):
    own_device(who, device_id)
    with connection() as db:
        db.execute("UPDATE companion_devices SET last_seen=?,app_version=? WHERE id=?", (now(), body.app_version, who["id"]))
        if body.version_code is not None or body.battery_percent is not None:
            db.execute("""INSERT INTO companion_health VALUES (?,?,?,?,?) ON CONFLICT(device_id) DO UPDATE SET version_code=excluded.version_code,
                          battery=excluded.battery,charging=excluded.charging,reported_at=excluded.reported_at""", (who["id"], body.version_code, body.battery_percent, None if body.charging is None else int(body.charging), now()))
        return {"config_changed": body.config_version != config_version(db, who)}

def language_of(db, who, role=None, wanted=None):
    """The language of this device, or the one the person in front of it chose, if it is offered."""
    role = role or roles.device_role(db, who)
    return wanted if wanted and wanted in languages_of(role) else role["language"] if role else profile_of(db, who)["language"]

def languages_of(role):
    return roles.offered(role) if role else tongue.NAMES

class DeviceLanguage(BaseModel):
    language: Language

@app.put("/v1/devices/{device_id}/language", status_code=204)
def set_language(device_id: str, body: DeviceLanguage, who=Depends(client)):
    """Chosen on someone's own device, so it follows them to their phone. A shared device must not change it."""
    own_device(who, device_id)
    if who["role_id"] or who["mode"] != "personal":
        raise HTTPException(409, "The language of this device is set in the Aadhi app")
    with connection() as db:
        value = {**profile_of(db, who), "language": body.language}
        db.execute("INSERT INTO companion_profiles VALUES (?,?,?) ON CONFLICT(tenant_id,user_id) DO UPDATE SET body=excluded.body", (who["tenant_id"], who["user_id"], json.dumps(value)))
        db.execute("UPDATE companion_devices SET config_version=config_version+1 WHERE tenant_id=? AND user_id=?", (who["tenant_id"], who["user_id"]))
    return Response(status_code=204)

def suggestions(card, language):
    """An area's examples exist in English only. Other languages get the questions that work in all of them."""
    return card["suggestions"][:3] if language == "en-IN" else list(tongue.CLOCK.get(language, ())[:2])

@app.get("/v1/devices/{device_id}/config")
def device_config(device_id: str, who=Depends(client)):
    own_device(who, device_id)
    with connection() as db:
        settings, _ = settings_of(db, who["tenant_id"])
        role = roles.device_role(db, who)
        cards = [] if role else domain_cards(db, who["tenant_id"], settings)
        chosen = profile_of(db, who).get("domain")
        card = next((c for c in cards if c["id"] == chosen), cards[0] if cards else None)
        return {"config_version": config_version(db, who), "companion_name": settings["companion_name"], "language": language_of(db, who, role), "languages": languages_of(role), "voice": speech.enabled(), "assistant": ai.enabled(who["tenant_id"]),
                "role": roles.for_device(role), "mode": who["mode"], "camera_enabled": bool(who["camera_enabled"]) and (not role or role["camera"]), "mic_enabled": bool(who["mic_enabled"]), "domains": cards,
                "suggestions": suggestions(card, language_of(db, who, role)) if card else []}

@app.get("/v1/devices")
def devices(who=Depends(account)):
    with connection() as db:
        rows = db.execute("""SELECT id,model,app_version,mode,role_id,camera_enabled,mic_enabled,last_seen FROM companion_devices
                             WHERE tenant_id=? AND user_id=? AND kind='device' AND expires_at>? ORDER BY last_seen DESC""", (who["tenant_id"], who["user_id"], now()))
        return {"devices": [{**dict(r), "online": r["last_seen"] > now() - 120} for r in rows]}

@app.patch("/v1/devices/{device_id}", status_code=204)
def switch_device(device_id: str, body: DeviceSwitches, who=Depends(account)):
    with connection() as db:
        done = db.execute("""UPDATE companion_devices SET camera_enabled=?,mic_enabled=?,config_version=config_version+1
                             WHERE id=? AND tenant_id=? AND user_id=? AND kind='device'""", (int(body.camera_enabled), int(body.mic_enabled), device_id, who["tenant_id"], who["user_id"]))
        if not done.rowcount:
            raise HTTPException(404, "Device not found")
        audit(db, who, "device_changed", device_id)
    return Response(status_code=204)

@app.delete("/v1/devices/{device_id}", status_code=204)
def revoke_device(device_id: str, who=Depends(account)):
    with connection() as db:
        done = db.execute("DELETE FROM companion_devices WHERE id=? AND tenant_id=? AND user_id=? AND kind='device'", (device_id, who["tenant_id"], who["user_id"]))
        if not done.rowcount:
            raise HTTPException(404, "Device not found")
        audit(db, who, "device_revoked", device_id)
    return Response(status_code=204)

# ---------- conversation ----------

class NewSession(BaseModel):
    device_id: str | None = Field(default=None, max_length=64)
    language: Language = "en-IN"
    domain: str | None = Field(default=None, max_length=40)

class Turn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    input: Literal["voice", "touch"] = "touch"
    language: Language = "en-IN"
    idempotency_key: str = Field(min_length=8, max_length=80)

    @field_validator("text")
    @classmethod
    def not_blank(cls, value):
        if not value.strip():
            raise ValueError("Say something first")
        return value.strip()

def running(who):
    try:
        assistant.authorize(who["user_id"], who["tenant_id"])
    except PermissionError:
        raise HTTPException(403, "This space has been paused by its administrator")

@app.post("/v1/sessions", status_code=201)
def new_session(body: NewSession, who=Depends(client)):
    running(who)
    if body.device_id and who["kind"] == "device":
        own_device(who, body.device_id)
    with connection() as db:
        settings, _ = settings_of(db, who["tenant_id"])
        role = roles.device_role(db, who)
        if role:
            # A device with a role talks only about that role, whatever it asks for.
            roles.may_talk(db, who, role)
            domain = roles.PREFIX + role["id"]
        else:
            preferred = body.domain or profile_of(db, who)["domain"]
            if body.domain and body.domain not in settings["domains"]:
                raise HTTPException(422, "That area is not available")
            domain = preferred if preferred in settings["domains"] else settings["domains"][0]
        old = now() - HISTORY_DAYS * DAY
        db.execute("DELETE FROM companion_turns WHERE session_id IN (SELECT id FROM companion_sessions WHERE tenant_id=? AND created_at<?)", (who["tenant_id"], old))
        db.execute("DELETE FROM companion_sessions WHERE tenant_id=? AND created_at<?", (who["tenant_id"], old))
        sid = new_id()
        db.execute("INSERT INTO companion_sessions VALUES (?,?,?,?,?,?,?)", (sid, who["tenant_id"], who["user_id"], who["id"], domain, body.language, now()))
    return {"session_id": sid, "domain": domain}

def sources_for(db, tenant, domain):
    """An organisation's own content replaces the sample content for that area."""
    own = [dict(r) for r in db.execute("SELECT title,text FROM companion_knowledge WHERE tenant_id=? AND domain=? ORDER BY created_at", (tenant, domain))]
    return own or brain.BY_ID.get(domain, {"sources": []})["sources"]

def fresh_token(db, action_id):
    token = secrets.token_urlsafe(24)
    done = db.execute("UPDATE companion_actions SET token_hash=?,expires_at=? WHERE id=? AND status='pending'", (identity.digest(token), now() + APPROVAL_SECONDS, action_id))
    return token if done.rowcount else None

def with_token(db, response):
    """Approval tokens are never stored, so a repeated turn gets a new one."""
    proposal = response["proposal"]
    if proposal and proposal["type"] == "action":
        token = fresh_token(db, proposal["id"])
        proposal = {**proposal, "approval_token": token} if token else None
    return {**response, "proposal": proposal}

@app.post("/v1/sessions/{session_id}/turns")
def turn(session_id: str, body: Turn, who=Depends(client)):
    running(who)
    limit(("turn", who["id"]), 30, 60)
    tid = new_id()
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        session = db.execute("SELECT * FROM companion_sessions WHERE id=? AND tenant_id=? AND user_id=? AND device_id=?",
                             (session_id, who["tenant_id"], who["user_id"], who["id"])).fetchone()
        if not session:
            raise HTTPException(404, "Conversation not found")
        earlier = db.execute("SELECT response FROM companion_turns WHERE session_id=? AND idempotency_key=?", (session_id, body.idempotency_key)).fetchone()
        if earlier:
            if not earlier["response"]:
                raise HTTPException(409, "Still answering")
            return with_token(db, json.loads(earlier["response"]))
        settings, _ = settings_of(db, who["tenant_id"])
        role = roles.device_role(db, who)
        if role:
            roles.may_talk(db, who, role)
        if session["domain"] != roles.PREFIX + role["id"] if role else session["domain"] not in settings["domains"]:
            raise HTTPException(409, "This area was turned off. Start a new conversation.")
        area = roles.as_domain(role) if role else brain.BY_ID[session["domain"]]
        profile = profile_of(db, who)
        sources = sources_for(db, who["tenant_id"], session["domain"])
        memories = [r["text"] for r in db.execute("SELECT text FROM companion_memories WHERE tenant_id=? AND user_id=? AND confirmed=1 ORDER BY created_at DESC LIMIT 30",
                                                  (who["tenant_id"], who["user_id"]))] if who["mode"] == "personal" else []
        recent = db.execute("SELECT user_text,response FROM companion_turns WHERE session_id=? AND response IS NOT NULL AND user_text<>'' ORDER BY created_at DESC,id LIMIT 6", (session_id,)).fetchall()
        history = [{"user_text": r["user_text"], "reply": json.loads(r["response"])["reply_text"]} for r in reversed(recent)]
        db.execute("INSERT INTO companion_turns VALUES (?,?,?,?,NULL,?)", (tid, session_id, body.idempotency_key, "", time.time_ns() // 1_000_000))  # milliseconds keep turns in order
    try:
        clock = datetime.now(ZoneInfo(profile["timezone"]))
        answer = brain.respond(who, body.text, area, body.language, sources, memories, history, profile, clock, settings["companion_name"])
        with connection() as db:
            proposal = answer["proposal"]
            if proposal and proposal["type"] == "memory":
                proposal = {**proposal, "id": new_id()}
                db.execute("DELETE FROM companion_memories WHERE tenant_id=? AND user_id=? AND confirmed=0 AND created_at<?", (who["tenant_id"], who["user_id"], now() - DAY))
                db.execute("INSERT INTO companion_memories VALUES (?,?,?,?,0,?)", (proposal["id"], who["tenant_id"], who["user_id"], proposal["text"], now()))
            elif proposal and proposal["type"] == "action":
                aid = new_id()
                db.execute("INSERT INTO companion_actions VALUES (?,?,?,?,?,?,?,?,?,?,'pending',NULL,?)",
                           (aid, who["tenant_id"], who["user_id"], who["id"], session["domain"], proposal["action"], proposal["title"], json.dumps(proposal["fields"]), "", 0, now()))
                proposal = {"type": "action", "id": aid, "title": proposal["title"], "fields": proposal["fields"]}
            # Reminder and memory questions come from fixed English wording; say so honestly.
            spoken = tongue.answer_in(body.text, body.language) if answer["mode"] == "model" else tongue.written_in(answer["reply_text"], body.language)
            response = {"turn_id": tid, "language": spoken, "domain": session["domain"], **answer, "proposal": proposal}
            # Crisis, emergency and secret messages are answered but their words are not kept.
            kept = "" if answer["mode"] == "safety" else body.text
            if answer["mode"] == "safety" and role:
                staff.raise_alert(db, who, body.text)
            db.execute("UPDATE companion_turns SET user_text=?,response=? WHERE id=?", (kept, json.dumps(response), tid))
            return with_token(db, response)
    except Exception:
        with connection() as db:
            db.execute("DELETE FROM companion_turns WHERE id=?", (tid,))
        raise

# ---------- memory, reminders, requests ----------

@app.get("/v1/memories")
def list_memories(who=Depends(client)):
    if who["mode"] != "personal":
        return {"memories": []}
    with connection() as db:
        return {"memories": [dict(r) for r in db.execute("SELECT id,text FROM companion_memories WHERE tenant_id=? AND user_id=? AND confirmed=1 ORDER BY created_at DESC,id", (who["tenant_id"], who["user_id"]))]}

@app.post("/v1/memories/{memory_id}/confirm")
def confirm_memory(memory_id: str, who=Depends(personal)):
    with connection() as db:
        done = db.execute("UPDATE companion_memories SET confirmed=1 WHERE id=? AND tenant_id=? AND user_id=?", (memory_id, who["tenant_id"], who["user_id"]))
        if not done.rowcount:
            raise HTTPException(404, "Nothing to remember")
        audit(db, who, "memory_confirmed", memory_id)
    return {"status": "remembered"}

@app.delete("/v1/memories/{memory_id}", status_code=204)
def forget(memory_id: str, who=Depends(personal)):
    with connection() as db:
        db.execute("DELETE FROM companion_memories WHERE id=? AND tenant_id=? AND user_id=?", (memory_id, who["tenant_id"], who["user_id"]))
        audit(db, who, "memory_deleted", memory_id)
    return Response(status_code=204)

class Reminder(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    at: datetime
    daily: bool = False

@app.get("/v1/reminders")
def list_reminders(who=Depends(personal)):
    with connection() as db:
        rows = db.execute("SELECT id,text,due_at AS at,daily FROM companion_reminders WHERE tenant_id=? AND user_id=? ORDER BY due_at,id", (who["tenant_id"], who["user_id"]))
        return {"reminders": [{**dict(r), "daily": bool(r["daily"])} for r in rows]}

@app.post("/v1/reminders", status_code=201)
def add_reminder(body: Reminder, who=Depends(personal)):
    if body.at.tzinfo is None:
        raise HTTPException(422, "The time needs a time zone offset")
    rid = new_id()
    with connection() as db:
        if db.execute("SELECT COUNT(*) AS n FROM companion_reminders WHERE tenant_id=? AND user_id=?", (who["tenant_id"], who["user_id"])).fetchone()["n"] >= 100:
            raise HTTPException(409, "You have 100 reminders. Remove one first.")
        db.execute("INSERT INTO companion_reminders VALUES (?,?,?,?,?,?)", (rid, who["tenant_id"], who["user_id"], body.text, body.at.isoformat(timespec="seconds"), int(body.daily)))
    return {"id": rid}

@app.delete("/v1/reminders/{reminder_id}", status_code=204)
def remove_reminder(reminder_id: str, who=Depends(personal)):
    with connection() as db:
        db.execute("DELETE FROM companion_reminders WHERE id=? AND tenant_id=? AND user_id=?", (reminder_id, who["tenant_id"], who["user_id"]))
    return Response(status_code=204)

class Approval(BaseModel):
    approval_token: str = Field(min_length=20, max_length=80)

@app.post("/v1/actions/{action_id}/confirm")
def confirm_action(action_id: str, body: Approval, who=Depends(client)):
    running(who)
    reference = "AD-" + secrets.token_hex(4).upper()
    with connection() as db:
        settings, _ = settings_of(db, who["tenant_id"])
        # In a personal space nobody receives requests, so it is recorded as a demo.
        status = "sent" if settings["kind"] == "organisation" else "demo"
        done = db.execute("""UPDATE companion_actions SET status=?,reference=? WHERE id=? AND tenant_id=? AND user_id=? AND device_id=?
                             AND token_hash=? AND expires_at>? AND status='pending'""",
                          (status, reference, action_id, who["tenant_id"], who["user_id"], who["id"], identity.digest(body.approval_token), now()))
        if not done.rowcount:
            raise HTTPException(409, "This request has expired or was already sent. Please ask again.")
        audit(db, who, "action_confirmed", action_id)
    return {"status": status, "reference": reference}

@app.get("/v1/requests")
def my_requests(who=Depends(account)):
    with connection() as db:
        rows = db.execute("SELECT id,title,fields,status,reference,created_at FROM companion_actions WHERE tenant_id=? AND user_id=? AND status<>'pending' ORDER BY created_at DESC,id LIMIT 50", (who["tenant_id"], who["user_id"]))
        return {"requests": [{**dict(r), "fields": json.loads(r["fields"])} for r in rows]}

# ---------- organisation ----------

class Settings(BaseModel):
    companion_name: str = Field(min_length=1, max_length=40)
    domains: list[str] = Field(min_length=1, max_length=20)

class Knowledge(BaseModel):
    domain: str = Field(max_length=40)
    title: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=20, max_length=50000)

class Invite(BaseModel):
    email: str = Field(min_length=3, max_length=254)

@app.put("/v1/org/settings", status_code=204)
def org_settings(body: Settings, who=Depends(manager)):
    chosen = [d["id"] for d in brain.DOMAINS if d["id"] in body.domains]
    if not chosen or len(chosen) != len(set(body.domains)):
        raise HTTPException(422, "Choose areas from the list")
    with connection() as db:
        current, _ = settings_of(db, who["tenant_id"])
        save_settings(db, who["tenant_id"], {**current, "companion_name": body.companion_name.strip() or "Aadhi", "domains": chosen})
        audit(db, who, "settings_changed")
    return Response(status_code=204)

@app.get("/v1/org/knowledge")
def list_knowledge(who=Depends(manager)):
    with connection() as db:
        return {"knowledge": [dict(r) for r in db.execute("SELECT id,domain,title FROM companion_knowledge WHERE tenant_id=? AND domain NOT LIKE 'role:%' ORDER BY domain,title,id", (who["tenant_id"],))]}

@app.post("/v1/org/knowledge", status_code=201)
def add_knowledge(body: Knowledge, who=Depends(manager)):
    if body.domain not in brain.BY_ID:
        raise HTTPException(422, "Choose an area from the list")
    kid = new_id()
    with connection() as db:
        if db.execute("SELECT COUNT(*) AS n FROM companion_knowledge WHERE tenant_id=? AND domain NOT LIKE 'role:%'", (who["tenant_id"],)).fetchone()["n"] >= 200:
            raise HTTPException(409, "You have 200 documents. Remove one first.")
        db.execute("INSERT INTO companion_knowledge VALUES (?,?,?,?,?,?)", (kid, who["tenant_id"], body.domain, body.title.strip(), body.text.replace("\r\n", "\n"), now()))
        audit(db, who, "knowledge_added", kid)
    return {"id": kid}

@app.delete("/v1/org/knowledge/{knowledge_id}", status_code=204)
def remove_knowledge(knowledge_id: str, who=Depends(manager)):
    with connection() as db:
        db.execute("DELETE FROM companion_knowledge WHERE id=? AND tenant_id=?", (knowledge_id, who["tenant_id"]))
        audit(db, who, "knowledge_removed", knowledge_id)
    return Response(status_code=204)

@app.post("/v1/org/invitations", status_code=201)
def invite(body: Invite, who=Depends(manager)):
    try:
        return identity.create_invitation(who["user_id"], who["tenant_id"], body.email)
    except PermissionError:
        raise HTTPException(403, "Only the owner can invite people")
    except ValueError as exc:
        raise HTTPException(409, str(exc))

@app.get("/v1/org/requests")
def org_requests(who=Depends(manager)):
    with connection() as db:
        rows = db.execute("""SELECT a.id,a.title,a.fields,a.status,a.reference,a.created_at,u.email FROM companion_actions a JOIN users u ON u.id=a.user_id
                             WHERE a.tenant_id=? AND a.status IN ('sent','done') ORDER BY CASE a.status WHEN 'sent' THEN 0 ELSE 1 END,a.created_at DESC,a.id LIMIT 100""", (who["tenant_id"],))
        return {"requests": [{**dict(r), "fields": json.loads(r["fields"])} for r in rows]}

@app.post("/v1/org/requests/{request_id}/done", status_code=204)
def finish_request(request_id: str, who=Depends(manager)):
    with connection() as db:
        done = db.execute("UPDATE companion_actions SET status='done' WHERE id=? AND tenant_id=? AND status='sent'", (request_id, who["tenant_id"]))
        if not done.rowcount:
            raise HTTPException(404, "Request not found")
        audit(db, who, "request_done", request_id)
    return Response(status_code=204)

app.include_router(updates.build(client))
app.include_router(staff.build(account, manager, roles.role_of, visits.leave))
app.include_router(ai.build(account, manager))
app.include_router(demo.build(account, lambda: os.environ.get("AADHI_TEST_SITE") == "1", move, profile_of, save_settings, SETTINGS))
_visits, _part, _find = visits.build(account, manager, roles.role_of)
app.include_router(_visits)
app.include_router(compounder.build(account, manager, _part, _find))
app.include_router(roles.build(client, manager, running, limit))
voice.build(app, find_client, running, limit, language_of,
            lambda language, who: new_session(NewSession(language=language), who),
            lambda session, text, language, key, who: turn(session, Turn(text=text, input="voice", language=language, idempotency_key=key), who))
app.mount("/", StaticFiles(directory=ROOT / "apps/companion", html=True), name="companion")
