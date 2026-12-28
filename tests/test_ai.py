"""The owner's own AI key: kept locked, never shown, and used only by that organisation."""
import json
import unittest
from email.message import Message
from unittest.mock import patch
from urllib.error import HTTPError
from services.companion import ai
from services.companion.store import connection
from tests.test_companion import CompanionTests as Base

KEY = "made-up-key-123456"

def refuse(code):
    return HTTPError("https://example.test", code, "no", Message(), None)

class AiTests(Base):
    def setUp(self):
        super().setUp()
        env = patch.dict("os.environ", {"AADHI_TEST_SITE": "1"}); env.start(); self.addCleanup(env.stop)
        self.owner = self.join("o@example.test", "Demo Hospital")

    def connect(self, expect=204, service="gemini", **model):
        with patch.object(ai, "_call", **(model or {"return_value": "ready"})) as call:
            self.call("PUT", "/v1/org/ai", self.owner, expect, service=service, key=KEY)
        return call

    def test_the_key_is_locked_and_never_shown(self):
        self.connect()
        with connection() as db:
            self.assertNotIn(KEY, json.dumps([dict(r) for r in db.execute("SELECT * FROM companion_ai")]))
        shown = self.call("GET", "/v1/org/ai", self.owner)
        self.assertEqual(shown["chosen"]["service"], "gemini"); self.assertNotIn(KEY, json.dumps(shown))

    def test_replies_come_from_the_organisations_own_model(self):
        self.connect()
        with patch.object(ai, "_call", return_value='{"reply":"Hello from the model"}') as call:
            self.assertEqual(self.say(self.owner, "Tell me something kind")["reply_text"], "Hello from the model")
            self.assertEqual(call.call_args[0][2], KEY)
            self.assertEqual([m["role"] for m in call.call_args[0][3]].count("system"), 1)
            other = self.join("x@example.test", "Other"); call.reset_mock()
            self.say(other, "Tell me something kind"); call.assert_not_called()
        self.call("DELETE", "/v1/org/ai", self.owner, 204)
        self.assertFalse(self.call("GET", "/v1/me", self.owner)["model_enabled"])

    def test_a_wrong_key_is_not_kept(self):
        self.connect(422, side_effect=refuse(400))
        self.assertIsNone(self.call("GET", "/v1/org/ai", self.owner)["chosen"])

    def test_a_full_model_gives_way_to_the_next(self):
        call = self.connect(side_effect=[refuse(429), "ready"])
        self.assertEqual([c[0][1] for c in call.call_args_list], ai.SERVICES["gemini"]["models"])

    def test_the_free_service_works_on_a_test_site_only(self):
        self.connect()
        with patch.dict("os.environ", {"AADHI_TEST_SITE": ""}):
            self.assertFalse(ai.enabled("anything")); self.connect(404)
            self.assertIsNone(self.call("GET", "/v1/org/ai", self.owner)["chosen"])

    def test_only_the_owner_sets_it(self):
        staff = self.join("s@example.test")
        self.call("POST", "/v1/me/join", staff, 204, code=self.call("POST", "/v1/org/invitations", self.owner, 201, email="s@example.test")["code"])
        self.call("GET", "/v1/org/ai", staff, 403); self.call("PUT", "/v1/org/ai", staff, 403, service="gemini", key=KEY)

def load_tests(loader, standard, pattern):
    return unittest.TestSuite(AiTests(n) for n in vars(AiTests) if n.startswith("test_"))

if __name__ == "__main__":
    unittest.main()
