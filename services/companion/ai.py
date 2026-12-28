"""The AI model an organisation chose. The owner enters its key on the setup page.

The key is encrypted where it is stored, never sent back to a screen and never written to a log.
Only the services listed here can be reached. Free ones may learn from what they are sent, so
they work on a test site only.
"""
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, build_opener
import json
import logging
import os
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from services.core import ai_gateway, assistant
from .store import audit, connection, now

log = logging.getLogger("aadhi.ai")
SERVICES = {
    "gemini": {"name": "Google Gemini, free", "test_only": True, "base": "https://generativelanguage.googleapis.com/v1beta/openai", "models": ["gemini-3.5-flash", "gemini-3.1-flash-lite"], "extra": {"reasoning_effort": "low"}},
    "sarvam": {"name": "Sarvam", "test_only": False, "base": "https://api.sarvam.ai/v1", "models": ["sarvam-105b-conversations"], "extra": {}},
}
BUSY = "The service has reached its limit for now. Try again later."

class Key(BaseModel):
    service: str = Field(max_length=20)
    key: str = Field(min_length=10, max_length=400, pattern=r"^[\x21-\x7e]+$")

def offered():
    test = os.environ.get("AADHI_TEST_SITE") == "1"
    return {k: v for k, v in SERVICES.items() if test or not v["test_only"]}

def _box():
    """The lock for stored keys. It lives beside the database, so a copy of the database alone cannot open them."""
    path = Path(os.environ.get("AADHI_SECRET_FILE") or Path(os.environ.get("AADHI_DB_PATH", "data/aadhi.db")).with_name("aadhi.secret"))
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as f:
            f.write(Fernet.generate_key())
    except FileExistsError:
        pass
    return Fernet(path.read_bytes())

def _chosen(tenant):
    with connection() as db:
        row = db.execute("SELECT service,secret FROM companion_ai WHERE tenant_id=?", (tenant,)).fetchone()
    if not row or row["service"] not in offered():
        return None
    try:
        return offered()[row["service"]], _box().decrypt(row["secret"].encode()).decode()
    except InvalidToken:
        log.error("A stored AI key cannot be opened. The owner needs to enter it again.")
        return None

def enabled(tenant):
    return assistant.enabled() or _chosen(tenant) is not None

def _call(service, model, key, messages, timeout):
    body = json.dumps({"model": model, "messages": messages, "stream": False, **service["extra"]}).encode()
    request = Request(service["base"] + "/chat/completions", data=body, method="POST", headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
    with build_opener(ai_gateway.NoRedirect()).open(request, timeout=timeout) as r:
        raw = r.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("Model response too large")
    answer = json.loads(raw)["choices"][0]["message"]["content"]
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError("Invalid model response")
    return answer

def _ask(service, key, messages, timeout):
    """A model that is full or gone gives way to the next one of the same service."""
    # Not every service accepts more than one system message.
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    messages = [{"role": "system", "content": system}] * bool(system) + [m for m in messages if m["role"] != "system"]
    for i, model in enumerate(service["models"]):
        try:
            return _call(service, model, key, messages, timeout)
        except HTTPError as err:
            if err.code not in (404, 429, 500, 503) or i + 1 == len(service["models"]):
                raise

def generate(tenant, messages, timeout=30):
    chosen = _chosen(tenant)
    return _ask(*chosen, messages, timeout) if chosen else ai_gateway.generate(messages, timeout=timeout)

def build(account, manager):
    api = APIRouter()

    def owner(who=Depends(manager)):
        if who["role"] != "owner":
            raise HTTPException(403, "Only the owner can change the AI service")
        return who

    @api.get("/v1/org/ai")
    def read(who=Depends(manager)):
        with connection() as db:
            row = db.execute("SELECT service,set_at FROM companion_ai WHERE tenant_id=?", (who["tenant_id"],)).fetchone()
        return {"services": [{"id": k, "name": v["name"], "test_only": v["test_only"]} for k, v in offered().items()],
                "chosen": dict(row) if row and row["service"] in offered() else None, "built_in": assistant.enabled()}

    @api.put("/v1/org/ai", status_code=204)
    def save(body: Key, who=Depends(owner)):
        """Tries the key once before keeping it, so a wrong one is noticed now."""
        service = offered().get(body.service)
        if not service:
            raise HTTPException(404, "This AI service is not available here")
        try:
            assistant.reserve_usage(who["user_id"], who["tenant_id"])
        except RuntimeError:
            raise HTTPException(429, "Today's limit is reached. Try again tomorrow.")
        try:
            _ask(service, body.key, [{"role": "user", "content": "Reply with the word ready."}], 20)
        except HTTPError as err:
            raise HTTPException(422, BUSY if err.code == 429 else f"{service['name'].split(',')[0]} did not accept this key. Check that you copied all of it." if err.code in (400, 401, 403) else "The AI service could not answer. Try again in a moment.")
        except Exception as exc:
            log.warning("AI service check failed: %s", type(exc).__name__)
            raise HTTPException(422, "The AI service could not be reached. Try again in a moment.")
        with connection() as db:
            db.execute("INSERT INTO companion_ai VALUES (?,?,?,?,?) ON CONFLICT(tenant_id) DO UPDATE SET service=excluded.service,secret=excluded.secret,set_by=excluded.set_by,set_at=excluded.set_at",
                       (who["tenant_id"], body.service, _box().encrypt(body.key.encode()).decode(), who["user_id"], now()))
            audit(db, who, "ai_key_saved", body.service)
        return Response(status_code=204)

    @api.delete("/v1/org/ai", status_code=204)
    def remove(who=Depends(owner)):
        with connection() as db:
            db.execute("DELETE FROM companion_ai WHERE tenant_id=?", (who["tenant_id"],))
            audit(db, who, "ai_key_removed")
        return Response(status_code=204)

    return api
