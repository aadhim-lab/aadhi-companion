"""Tables owned by the companion. Accounts and tenants stay in services.core."""
import json
import time
import uuid
from services.core.storage import connection

TABLES = """
CREATE TABLE IF NOT EXISTS tenant_stop(tenant_id TEXT PRIMARY KEY REFERENCES tenants(id));
CREATE TABLE IF NOT EXISTS companion_roles(id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id), body TEXT NOT NULL, version INTEGER NOT NULL, created_at BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS companion_questions(id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, role_id TEXT NOT NULL, position INTEGER NOT NULL, subject TEXT NOT NULL, text TEXT NOT NULL, options TEXT NOT NULL, answer INTEGER NOT NULL, explanation TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS companion_entries(id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, role_id TEXT NOT NULL, task_id TEXT NOT NULL, title TEXT NOT NULL, device_id TEXT NOT NULL, body TEXT NOT NULL,
  status TEXT NOT NULL, token_hash TEXT NOT NULL, expires_at INTEGER NOT NULL, reference TEXT, created_at BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS companion_attempts(id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, role_id TEXT NOT NULL, task_id TEXT NOT NULL, title TEXT NOT NULL, device_id TEXT NOT NULL, kind TEXT NOT NULL, candidate TEXT NOT NULL, roll_number TEXT NOT NULL,
  questions TEXT NOT NULL, marks TEXT NOT NULL, answers TEXT NOT NULL, ends_at BIGINT, submitted_at BIGINT, result TEXT, created_at BIGINT NOT NULL);
CREATE INDEX IF NOT EXISTS companion_entries_role ON companion_entries(tenant_id,role_id,created_at);
CREATE INDEX IF NOT EXISTS companion_attempts_role ON companion_attempts(tenant_id,role_id,created_at);
CREATE INDEX IF NOT EXISTS companion_questions_role ON companion_questions(tenant_id,role_id,position);
CREATE TABLE IF NOT EXISTS companion_settings(tenant_id TEXT PRIMARY KEY REFERENCES tenants(id), body TEXT NOT NULL, version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS companion_profiles(tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, body TEXT NOT NULL,
  PRIMARY KEY(tenant_id,user_id), FOREIGN KEY(tenant_id,user_id) REFERENCES memberships(tenant_id,user_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS companion_pairings(token_hash TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, mode TEXT NOT NULL, role_id TEXT, expires_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS companion_devices(id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL, mode TEXT NOT NULL, model TEXT NOT NULL, app_version TEXT NOT NULL, camera_enabled INTEGER NOT NULL, mic_enabled INTEGER NOT NULL,
  role_id TEXT, config_version INTEGER NOT NULL, last_seen BIGINT NOT NULL, expires_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS companion_sessions(id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, device_id TEXT NOT NULL, domain TEXT NOT NULL, language TEXT NOT NULL, created_at BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS companion_turns(id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES companion_sessions(id) ON DELETE CASCADE,
  idempotency_key TEXT NOT NULL, user_text TEXT NOT NULL, response TEXT, created_at BIGINT NOT NULL, UNIQUE(session_id,idempotency_key));
CREATE TABLE IF NOT EXISTS companion_memories(id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, text TEXT NOT NULL, confirmed INTEGER NOT NULL, created_at BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS companion_reminders(id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, text TEXT NOT NULL, due_at TEXT NOT NULL, daily INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS companion_actions(id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, device_id TEXT NOT NULL, domain TEXT NOT NULL, action TEXT NOT NULL,
  title TEXT NOT NULL, fields TEXT NOT NULL, token_hash TEXT NOT NULL, expires_at INTEGER NOT NULL, status TEXT NOT NULL, reference TEXT, created_at BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS companion_knowledge(id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, domain TEXT NOT NULL, title TEXT NOT NULL, text TEXT NOT NULL, created_at BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS companion_audit(id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, device_id TEXT NOT NULL, event TEXT NOT NULL, target TEXT NOT NULL, occurred_at BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS companion_access(tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, role_id TEXT NOT NULL, PRIMARY KEY(tenant_id,user_id,role_id));
CREATE TABLE IF NOT EXISTS companion_alerts(id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, role_id TEXT NOT NULL, device_id TEXT NOT NULL, kind TEXT NOT NULL, created_at BIGINT NOT NULL, seen_by TEXT, seen_at BIGINT);
CREATE INDEX IF NOT EXISTS companion_alerts_open ON companion_alerts(tenant_id,seen_at,created_at);
CREATE TABLE IF NOT EXISTS companion_claims(claim_hash TEXT PRIMARY KEY, code_hash TEXT NOT NULL UNIQUE, model TEXT NOT NULL, app_version TEXT NOT NULL, tenant_id TEXT, user_id TEXT, mode TEXT, role_id TEXT, expires_at BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS companion_ai(tenant_id TEXT PRIMARY KEY, service TEXT NOT NULL, secret TEXT NOT NULL, set_by TEXT NOT NULL, set_at BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS companion_hospital(tenant_id TEXT PRIMARY KEY, set_by TEXT NOT NULL, set_at BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS companion_visit_links(visit_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, patient_id TEXT, state TEXT NOT NULL, options TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS companion_outbox(id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, visit_id TEXT NOT NULL, kind TEXT NOT NULL, body TEXT NOT NULL, tries INTEGER NOT NULL, next_at BIGINT NOT NULL, created_at BIGINT NOT NULL);
CREATE INDEX IF NOT EXISTS companion_outbox_visit ON companion_outbox(visit_id,id);
CREATE TABLE IF NOT EXISTS companion_doctors(tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, name TEXT NOT NULL, registration TEXT NOT NULL, department TEXT NOT NULL, on_duty INTEGER NOT NULL, PRIMARY KEY(tenant_id,user_id));
CREATE TABLE IF NOT EXISTS companion_visits(id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, entry_id TEXT NOT NULL UNIQUE, reference TEXT NOT NULL, doctor_id TEXT, status TEXT NOT NULL, version INTEGER NOT NULL, body TEXT NOT NULL, created_at BIGINT NOT NULL, expires_at BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS companion_visit_messages(id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, visit_id TEXT NOT NULL, side TEXT NOT NULL, name TEXT NOT NULL, text TEXT NOT NULL, created_at BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS companion_notices(id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, visit_id TEXT NOT NULL, audience TEXT NOT NULL, kind TEXT NOT NULL, created_at BIGINT NOT NULL, seen_by TEXT, seen_at BIGINT);
CREATE INDEX IF NOT EXISTS companion_visits_open ON companion_visits(tenant_id,created_at);
CREATE INDEX IF NOT EXISTS companion_visit_messages_visit ON companion_visit_messages(visit_id,created_at);
CREATE INDEX IF NOT EXISTS companion_notices_open ON companion_notices(tenant_id,seen_at,created_at);
CREATE TABLE IF NOT EXISTS companion_health(device_id TEXT PRIMARY KEY, version_code INTEGER, battery INTEGER, charging INTEGER, reported_at BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS companion_voice_usage(tenant_id TEXT NOT NULL, day INTEGER NOT NULL, seconds INTEGER NOT NULL, letters INTEGER NOT NULL, PRIMARY KEY(tenant_id,day));
CREATE INDEX IF NOT EXISTS companion_memories_owner ON companion_memories(tenant_id,user_id);
CREATE INDEX IF NOT EXISTS companion_sessions_owner ON companion_sessions(tenant_id,user_id,created_at);
CREATE INDEX IF NOT EXISTS companion_knowledge_domain ON companion_knowledge(tenant_id,domain)
"""

def initialize():
    with connection() as db:
        db.executescript(TABLES)

def new_id():
    return str(uuid.uuid4())

def now():
    return int(time.time())

def next_id():
    """Sorts in the order things were written, even within one second."""
    return f"{time.time_ns():020d}-{new_id()}"

def audit(db, who, event, target=""):
    db.execute("INSERT INTO companion_audit VALUES (?,?,?,?,?,?,?)",
               (new_id(), who["tenant_id"], who["user_id"], who["id"], event, target, now()))

def load(row, default):
    return {**default, **json.loads(row["body"])} if row else dict(default)
