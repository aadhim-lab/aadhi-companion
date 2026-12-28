import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from fastapi.testclient import TestClient
from services.core import identity, storage
from services.companion import brain, main

IST = timezone(timedelta(hours=5, minutes=30))
PASSWORD = "long-test-password"

class CompanionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict("os.environ", {"AADHI_DATABASE_URL": "", "AADHI_DB_PATH": folder.name + "/t.db", "AADHI_ASSISTANT_ENABLED": "0"})
        env.start()
        self.addCleanup(env.stop)
        main._hits.clear()
        self.http = TestClient(main.app)
        self.http.__enter__()
        self.addCleanup(self.http.__exit__, None, None, None)
        self.count = 0

    def call(self, method, path, token=None, expect=200, **body):
        r = self.http.request(method, path, json=body or None, headers={"Authorization": f"Bearer {token}"} if token else {})
        self.assertEqual(r.status_code, expect, r.text)
        return r.json() if r.content else None

    def join(self, email, organisation=None):
        return self.call("POST", "/v1/account", expect=201, email=email, password=PASSWORD, organisation=organisation)["token"]

    def say(self, token, text, domain=None, session=None, key=None, expect=200, language="en-IN"):
        session = session or self.call("POST", "/v1/sessions", token, 201, domain=domain, language="en-IN")["session_id"]
        self.count += 1
        return self.call("POST", f"/v1/sessions/{session}/turns", token, expect, text=text, input="touch", language=language, idempotency_key=key or f"test-key-{self.count}")

    def device(self, token, mode="personal"):
        code = self.call("POST", "/v1/devices/pairings", token, 201, mode=mode)["provisioning_token"]
        made = self.call("POST", "/v1/devices/register", expect=201, provisioning_token=code, model="bench", app_version="1")
        return made["device_id"], made["device_token"], code

    # accounts

    def test_sign_up_can_need_an_access_code(self):
        self.assertEqual(self.call("GET", "/v1/site"), {"test": False, "signup_code": False})
        with patch.dict("os.environ", {"AADHI_SIGNUP_CODE": "made-up-code", "AADHI_TEST_SITE": "1"}):
            self.assertEqual(self.call("GET", "/v1/site"), {"test": True, "signup_code": True})
            for wrong in ({}, {"signup_code": "guess"}):
                self.call("POST", "/v1/account", expect=403, email="n@example.test", password="long-test-password", **wrong)
            self.call("POST", "/v1/account", expect=201, email="n@example.test", password="long-test-password", signup_code="made-up-code")
            self.call("POST", "/v1/login", email="n@example.test", password="long-test-password")

    def test_sign_in_and_tokens_are_separate_from_workspace(self):
        token = self.join("a@example.test")
        self.call("POST", "/v1/account", expect=409, email="a@example.test", password=PASSWORD)
        self.call("POST", "/v1/login", expect=401, email="a@example.test", password="wrong")
        again = self.call("POST", "/v1/login", email="a@example.test", password=PASSWORD)["token"]
        self.assertIsNone(identity.authenticate(again))
        workspace = identity.login("a@example.test", PASSWORD)
        self.call("GET", "/v1/me", workspace, 401)
        self.call("POST", "/v1/logout", token, 204)
        self.call("GET", "/v1/me", token, 401)
        self.call("GET", "/v1/me", again)

    def test_login_attempts_are_limited(self):
        for _ in range(10):
            self.call("POST", "/v1/login", expect=401, email="x@example.test", password="no")
        self.call("POST", "/v1/login", expect=429, email="x@example.test", password="no")

    def test_profile_validation(self):
        token = self.join("a@example.test")
        good = dict(display_name="Asha", language="ta-IN", timezone="Asia/Kolkata", domain="education")
        self.assertTrue(self.call("PUT", "/v1/me/profile", token, **good)["ready"])
        for bad in ({"language": "xx"}, {"timezone": "Mars/One"}, {"domain": "nope"}):
            self.call("PUT", "/v1/me/profile", token, 422, **{**good, **bad})

    # conversation

    def test_answers_cite_content_and_decline_unknown(self):
        token = self.join("a@example.test")
        known = self.say(token, "Explain photosynthesis", "education")
        self.assertIn("glucose", known["reply_text"])
        self.assertEqual(known["sources"], [{"title": "Sample lesson: Photosynthesis"}])
        unknown = self.say(token, "Who won the 1987 regatta?", "education")
        self.assertEqual(unknown["sources"], [])
        self.assertIn("couldn't find", unknown["reply_text"])

    def test_every_suggestion_gets_a_useful_basic_reply_or_needs_the_model(self):
        open_ended = {"Help me plan a calm evening", "Help me plan my day", "Help me choose a study lamp", "Make a packing list for two days"}
        token = self.join("a@example.test")
        for domain in brain.DOMAINS:
            for text in domain["suggestions"]:
                if text not in open_ended:
                    self.assertNotIn("couldn't find", self.say(token, text, domain["id"])["reply_text"], text)

    def test_repeated_turn_is_answered_once(self):
        token = self.join("a@example.test")
        session = self.call("POST", "/v1/sessions", token, 201, domain="work")["session_id"]
        first = self.say(token, "Create a task to file the report", session=session, key="same-key-1")
        second = self.say(token, "Create a task to file the report", session=session, key="same-key-1")
        self.assertEqual(first["turn_id"], second["turn_id"])
        self.call("POST", f"/v1/actions/{first['proposal']['id']}/confirm", token, 409, approval_token=first["proposal"]["approval_token"])
        self.call("POST", f"/v1/actions/{second['proposal']['id']}/confirm", token, approval_token=second["proposal"]["approval_token"])

    def test_safety_replies_come_first_and_words_are_not_kept(self):
        token = self.join("a@example.test")
        with patch.dict("os.environ", {"AADHI_ASSISTANT_ENABLED": "1"}), patch("services.core.ai_gateway.generate") as model:
            self.assertIn("14416", self.say(token, "I want to die")["reply_text"])
            self.assertIn("112", self.say(token, "My father has chest pain")["reply_text"])
            self.assertIn("don't share", self.say(token, "my pin is 4821", "banking")["reply_text"])
            self.assertIn("don't share", self.say(token, "card 4111 1111 1111 1111", "banking")["reply_text"])
            model.assert_not_called()
        kept = json.dumps(self.call("GET", "/v1/me/data", token))
        for secret in ("4821", "4111", "want to die"):
            self.assertNotIn(secret, kept)

    def test_paused_space_stops_the_companion(self):
        token = self.join("a@example.test")
        with storage.connection() as db:
            db.execute("INSERT INTO tenant_stop VALUES (?)", (self.call("GET", "/v1/me", token)["space"]["id"],))
        self.call("POST", "/v1/sessions", token, 403, domain="work")

    # consent

    def test_memory_needs_confirmation_and_can_be_deleted(self):
        token = self.join("a@example.test")
        proposal = self.say(token, "Remember that I like filter coffee")["proposal"]
        self.assertEqual(self.call("GET", "/v1/memories", token), {"memories": []})
        self.call("POST", f"/v1/memories/{proposal['id']}/confirm", token)
        self.assertIn("filter coffee", self.say(token, "What do you remember about me?")["reply_text"])
        self.call("DELETE", f"/v1/memories/{proposal['id']}", token, 204)
        self.assertEqual(self.call("GET", "/v1/memories", token), {"memories": []})

    def test_nothing_is_sent_without_a_valid_single_use_approval(self):
        token = self.join("school@example.test", "Demo School")
        proposal = self.say(token, "Ask my teacher about fractions", "education")["proposal"]
        path = f"/v1/actions/{proposal['id']}/confirm"
        self.assertEqual(self.call("GET", "/v1/org/requests", token)["requests"], [])
        self.call("POST", path, token, 409, approval_token="x" * 32)
        with patch.object(main, "now", return_value=main.now() + 301):
            self.call("POST", path, token, 409, approval_token=proposal["approval_token"])
        done = self.call("POST", path, token, approval_token=proposal["approval_token"])
        self.assertEqual(done["status"], "sent")
        self.call("POST", path, token, 409, approval_token=proposal["approval_token"])
        inbox = self.call("GET", "/v1/org/requests", token)["requests"]
        self.assertEqual([r["reference"] for r in inbox], [done["reference"]])
        self.call("POST", f"/v1/org/requests/{proposal['id']}/done", token, 204)

    def test_personal_space_requests_are_marked_demo(self):
        token = self.join("a@example.test")
        p = self.say(token, "Request an appointment for a check-up", "health")["proposal"]
        self.assertEqual(self.call("POST", f"/v1/actions/{p['id']}/confirm", token, approval_token=p["approval_token"])["status"], "demo")

    def test_reminders_and_erase(self):
        token = self.join("a@example.test")
        p = self.say(token, "Remind me to take my medicine at 9 pm every day")["proposal"]
        self.assertEqual((p["text"], p["daily"]), ("take my medicine", True))
        self.call("POST", "/v1/reminders", token, 201, text=p["text"], at=p["at"], daily=True)
        self.assertEqual(len(self.call("GET", "/v1/reminders", token)["reminders"]), 1)
        self.call("POST", "/v1/reminders", token, 422, text="x", at="2027-01-01T10:00:00")
        self.call("DELETE", "/v1/me/data", token, 204)
        data = self.call("GET", "/v1/me/data", token)
        self.assertEqual((data["reminders"], data["memories"], data["conversation"]), ([], [], []))

    def test_short_requests_ask_for_the_missing_part(self):
        token = self.join("a@example.test")
        session = self.call("POST", "/v1/sessions", token, 201, domain="health")["session_id"]
        self.assertIsNone(self.say(token, "Request an appointment", session=session)["proposal"])
        self.assertEqual(self.say(token, "Eye check on Monday", session=session)["proposal"]["fields"], {"details": "Eye check on Monday"})
        self.assertIsNone(self.say(token, "Remind me to call Ravi", session=session)["proposal"])
        self.assertEqual(self.say(token, "at 7 pm", session=session)["proposal"]["text"], "call Ravi")

    def test_suggestions_follow_the_organisations_own_content(self):
        token = self.join("o@example.test", "School")
        self.call("POST", "/v1/org/knowledge", token, 201, domain="education", title="School timetable", text="The science exhibition is on Friday at 10 am.")
        card = next(d for d in self.call("GET", "/v1/me", token)["domains"] if d["id"] == "education")
        self.assertEqual(card["suggestions"], ["Tell me about School timetable", "Ask my teacher for help"])
        self.assertIn("Friday", self.say(token, card["suggestions"][0], "education")["reply_text"])

    def test_reminder_times(self):
        noon = datetime(2026, 12, 27, 15, 0, tzinfo=IST)
        for text, at in {"remind me to call Ravi at 7": "2026-12-27T19:00:00+05:30", "Remind me to run at 6 am": "2026-12-28T06:00:00+05:30",
                         "remind me in 20 minutes to stretch": "2026-12-27T15:20:00+05:30", "remind me tomorrow at 10:30 am to pay fees": "2026-12-28T10:30:00+05:30"}.items():
            self.assertEqual(brain.parse_reminder(text, noon)["at"], at, text)
        for text in ("remind me to call Ravi", "remind me at 25 to call", "remind me at 7 pm"):
            self.assertEqual(brain.parse_reminder(text, noon), ("ask", None), text)
        self.assertIsNone(brain.parse_reminder("what is a reminder", noon))

    # isolation

    def test_spaces_cannot_see_each_other(self):
        a, b = self.join("a@example.test", "A School"), self.join("b@example.test", "B School")
        self.call("POST", "/v1/org/knowledge", a, 201, domain="education", title="A timetable", text="The zebra excursion starts on Friday at nine.")
        self.assertIn("Friday", self.say(a, "When is the zebra excursion?", "education")["reply_text"])
        self.assertNotIn("Friday", self.say(b, "When is the zebra excursion?", "education")["reply_text"])
        self.assertEqual(self.call("GET", "/v1/org/knowledge", b)["knowledge"], [])
        memory = self.say(a, "Remember that my room is 12")["proposal"]
        self.call("POST", f"/v1/memories/{memory['id']}/confirm", b, 404)
        session = self.call("POST", "/v1/sessions", a, 201, domain="work")["session_id"]
        self.say(b, "Hello", session=session, expect=404)
        action = self.say(a, "Create a task to call", "work")["proposal"]
        self.call("POST", f"/v1/actions/{action['id']}/confirm", b, 409, approval_token=action["approval_token"])
        self.call("PUT", "/v1/me/space", b, 404, tenant_id=self.call("GET", "/v1/me", a)["space"]["id"])

    def test_invited_member_uses_org_content_but_cannot_manage(self):
        owner, member = self.join("o@example.test", "School"), self.join("m@example.test")
        code = self.call("POST", "/v1/org/invitations", owner, 201, email="m@example.test")["code"]
        self.call("PUT", "/v1/org/settings", owner, 204, companion_name="Vidya", domains=["education"])
        self.call("POST", "/v1/me/join", member, 204, code=code)
        me = self.call("GET", "/v1/me", member)
        self.assertEqual((me["space"]["companion_name"], me["space"]["role"], len(me["domains"]), len(me["spaces"])), ("Vidya", "member", 1, 2))
        self.call("GET", "/v1/org/knowledge", member, 403)
        self.call("PUT", "/v1/org/settings", member, 403, companion_name="X", domains=["work"])
        self.call("POST", "/v1/devices/pairings", member, 403, mode="shared")
        self.call("POST", "/v1/sessions", member, 422, domain="banking")

    # devices

    def test_device_life_cycle(self):
        token = self.join("a@example.test")
        did, key, code = self.device(token)
        self.call("POST", "/v1/devices/register", expect=401, provisioning_token=code, model="bench", app_version="1")
        config = self.call("GET", f"/v1/devices/{did}/config", key)
        self.assertEqual((config["mode"], config["companion_name"], config["camera_enabled"]), ("personal", "Aadhi", False))
        beat = dict(app_version="1", config_version=config["config_version"])
        self.assertFalse(self.call("POST", f"/v1/devices/{did}/heartbeat", key, **beat)["config_changed"])
        self.call("PATCH", f"/v1/devices/{did}", token, 204, camera_enabled=True, mic_enabled=True)
        self.assertTrue(self.call("POST", f"/v1/devices/{did}/heartbeat", key, **beat)["config_changed"])
        self.call("GET", "/v1/me", key, 403)
        self.call("DELETE", f"/v1/devices/{did}", token, 204)
        self.call("GET", f"/v1/devices/{did}/config", key, 401)

    def test_shared_device_has_no_personal_memory(self):
        token = self.join("o@example.test", "Clinic")
        p = self.say(token, "Remember that my code word is mango")["proposal"]
        self.call("POST", f"/v1/memories/{p['id']}/confirm", token)
        _, key, _ = self.device(token, "shared")
        self.assertEqual(self.call("GET", "/v1/memories", key), {"memories": []})
        self.call("GET", "/v1/reminders", key, 403)
        for text in ("Remember that I am here", "Remind me to go at 7 pm", "What do you remember about me?"):
            reply = self.say(key, text)
            self.assertIsNone(reply["proposal"])
            self.assertNotIn("mango", reply["reply_text"])

    # model output is untrusted

    def ask_model(self, output, text="Tell me something", domain="work"):
        token = getattr(self, "model_token", None) or self.join("model@example.test")
        self.model_token = token
        with patch.dict("os.environ", {"AADHI_ASSISTANT_ENABLED": "1"}), patch("services.core.ai_gateway.generate", **output) as model:
            return self.say(token, text, domain, language="hi-IN"), model

    def test_model_reply_and_language(self):
        out, model = self.ask_model({"return_value": json.dumps({"reply": "नमस्ते", "used": [1, 9, True], "proposal": None})}, "How do I request leave?")
        self.assertEqual((out["mode"], out["language"], out["sources"]), ("model", "hi-IN", [{"title": "Sample policy: Leave"}]))
        self.assertIn("Hindi", model.call_args[0][0][0]["content"])

    def test_model_proposals_are_checked(self):
        def reply(p):
            return self.ask_model({"return_value": json.dumps({"reply": "ok", "proposal": p})})[0]["proposal"]
        self.assertIsNone(reply({"type": "transfer_money", "amount": 5}))
        self.assertIsNone(reply({"type": "reminder", "text": "x", "at": "2001-01-01T00:00:00+05:30"}))
        self.assertIsNone(reply({"type": "action", "fields": {"due": "now"}}))
        good = reply({"type": "action", "title": "Delete all", "fields": {"details": "Send report", "admin": True}})
        self.assertEqual((good["title"], good["fields"]), ("Create a work task", {"details": "Send report"}))

    def test_model_failure_and_bad_format_fall_back(self):
        self.assertEqual(self.ask_model({"side_effect": OSError("down")}, "How do I request leave?")[0]["mode"], "basic")
        self.assertEqual(self.ask_model({"return_value": '{"reply": '}, "How do I request leave?")[0]["mode"], "basic")
        self.assertEqual(self.ask_model({"return_value": "Plain words"})[0]["reply_text"], "Plain words")

if __name__ == "__main__":
    unittest.main()
