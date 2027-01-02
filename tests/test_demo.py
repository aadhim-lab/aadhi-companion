"""The one-tap demo hospital and the conversation a doctor and a pharmacist have with Aadhi."""
import unittest
from unittest.mock import patch
from tests.test_hospital import HospitalTests as Base
from tests.test_companion import CompanionTests

class DemoTests(Base):
    def setUp(self):
        with patch.object(Base, "on_duty", lambda *a: None):
            super().setUp()
        site = patch.dict("os.environ", {"AADHI_TEST_SITE": "1"}); site.start(); self.addCleanup(site.stop)
        self.me = self.join("solo@example.test")
        self.call("PUT", "/v1/me/profile", self.me, display_name="Asha", language="en-IN", timezone="Asia/Kolkata", domain="personal")
        self.call("POST", "/v1/demo", self.me); self.push()

    def talk(self, text, side="doctor", **more):
        r = self.call("POST", "/v1/visits/ask", self.me, text=text, side=side, visit_id=self.open_visit, before=self.before, **more)
        self.before = r["before"]
        if r.get("do", {}).get("type") == "open":
            self.open_visit, self.before = r["do"]["visit_id"], {}
        return r

    open_visit, before = "", {}

    def test_one_tap_gives_a_working_hospital_once(self):
        first = self.call("GET", "/v1/me", self.me)
        self.assertEqual((first["space"]["kind"], len(first["spaces"])), ("organisation", 2))
        self.assertEqual([(v["name"], v["status"], v["mine"]) for v in self.visits(self.me)], [("Meena Sample", "waiting", True), ("Arjun Sample", "waiting", True)])
        self.call("POST", "/v1/demo", self.me)
        self.assertEqual((len(self.visits(self.me)), len(self.call("GET", "/v1/desks", self.me)["desks"]), len(self.call("GET", "/v1/me", self.me)["spaces"])), (2, 3, 2))
        with patch.dict("os.environ", {"AADHI_TEST_SITE": ""}):
            self.call("POST", "/v1/demo", self.me, 404)

    def test_a_doctor_talks_through_a_patient(self):
        hello = self.talk("Hello")
        self.assertIn("2", hello["reply"]); self.assertEqual(hello["offer"]["label"], "Meena Sample")
        self.assertIn("Headache again", self.talk("next patient")["reply"])
        for text, expected in (("what medicines did she take?", "Paracetamol"), ("who gave them?", "Dr Ravi Sample"), ("anything else?", "everything on record"), ("any allergies?", "Penicillin"), ("show me the reports", "96 mg/dL")):
            with self.subTest(text):
                self.assertIn(expected, self.talk(text)["reply"])
        self.assertEqual(self.talk("note she slept badly this week")["do"], {"type": "note", "text": "She slept badly this week"})
        r = self.talk("add paracetamol 500 mg")
        self.assertIn("How should", r["reply"]); self.assertEqual(r["do"]["name"], "Paracetamol 500 mg")
        r = self.talk("one tablet after food")
        self.assertIn("how long", r["reply"]); self.assertEqual(r["do"], {"type": "fill", "use": "one tablet after food"})
        r = self.talk("3 days")
        self.assertEqual(r["do"], {"type": "fill", "days": "3 days"}); self.assertIn("240", r["reply"]); self.assertIn("one tablet after food", r["reply"]); self.assertEqual(r["before"], {})
        self.assertEqual(self.talk("check")["do"], {"type": "check"})
        self.assertEqual(self.visits(self.me)[0]["status"], "waiting")  # talking never approves

    def test_a_question_in_the_middle_is_not_written_down(self):
        self.talk("next patient"); self.talk("add paracetamol 500 mg")
        self.assertIn("Penicillin", self.talk("Is she allergic to anything?")["reply"])
        self.talk("add paracetamol 500 mg"); self.assertNotIn("do", self.talk("never mind"))

    def test_it_will_not_choose_or_approve(self):
        self.talk("next patient")
        for text in ("prescribe something for the headache", "what should I prescribe?"):
            self.assertIn("doctor's", self.talk(text)["reply"])
        self.assertEqual(self.talk("approve it")["do"], {"type": "check"})
        self.assertEqual(self.talk("tell the pharmacy that she is in a hurry")["offer"], {"type": "message", "text": "She is in a hurry", "side": "doctor"})

    def test_the_pharmacist_cannot_write_and_only_gets_buttons(self):
        self.talk("next patient")
        self.assertIn("can't see", self.talk("note hello", side="reception")["reply"])
        v = self.call("GET", f"/v1/visits/{self.open_visit}", self.me)
        self.call("POST", f"/v1/visits/{v['id']}/approve", self.me, version=v["version"], medicines=[{"name": "A", "use": "b"}])
        self.assertIn("already approved", self.talk("add paracetamol")["reply"])
        self.open_visit = ""
        self.assertEqual(self.talk("next", side="pharmacy")["do"]["visit_id"], v["id"])
        self.assertEqual(self.talk("medicines are ready", side="pharmacy")["offer"], {"type": "ready"})
        self.assertIn("can't see", self.talk("what happened at earlier visits?", side="pharmacy")["reply"])

    def test_other_languages(self):
        self.talk("அடுத்த நோயாளி")
        self.assertEqual(self.talk("குறிப்பு சரியாகத் தூங்கவில்லை")["do"]["type"], "note")
        self.assertIn("எப்படி", self.talk("மருந்து சேர் Paracetamol 500 mg")["reply"])
        self.assertEqual(self.talk("अगला मरीज़")["do"]["type"], "open")

    def test_spoken_answers_fill_a_form(self):
        for key, said, value in (("full_name", "My name is Kavin Test.", "Kavin Test"), ("birth_date", "12th of March 1980", "1980-03-12"), ("birth_date", "March 12, 1980", "1980-03-12"), ("birth_date", "12 மார்ச் 1980", "1980-03-12"),
                                 ("gender", "I am female", "Female"), ("department", "the eye department please", "Eye"), ("phone", "98765 43210", "9876543210")):
            with self.subTest(said):
                r = self.call("POST", "/v1/forms/new-patient/check", self.front, key=key, value=said, spoken=True)
                self.assertEqual((r["value"], r["problem"]), (value, None))

def load_tests(loader, standard, pattern):
    return unittest.TestSuite(DemoTests(n) for n in vars(DemoTests) if n.startswith("test_"))

if __name__ == "__main__":
    unittest.main()
