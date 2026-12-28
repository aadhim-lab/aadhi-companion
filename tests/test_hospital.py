"""The link to a hospital's own system, and the brief and answers a doctor gets from it."""
import json
import tempfile
import unittest
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from services.companion import compounder, hospital, language
from services.practice_hospital.main import app as practice
from tests.test_roles import PATIENT
from tests.test_visits import MEDICINES, VisitTests as Base

KNOWN = {"full_name": "Meena Sample", "birth_date": "12/03/1980", "phone": "9876500001", "reason": "Headache again"}

class HospitalTests(Base):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        env = patch.dict("os.environ", {"HOSPITAL_DB_PATH": folder.name + "/h.db", "HOSPITAL_TOKEN": "t", "AADHI_HOSPITAL_URL": "http://testserver", "AADHI_HOSPITAL_TOKEN": "t"}); env.start(); self.addCleanup(env.stop)
        run = patch.object(hospital, "run"); run.start(); self.addCleanup(run.stop)  # the tests send by themselves
        self.system = TestClient(practice); self.system.__enter__(); self.addCleanup(self.system.__exit__, None, None, None)
        link = patch.object(hospital, "_client", lambda: TestClient(practice)); link.start(); self.addCleanup(link.stop)
        super().setUp()
        self.call("PUT", "/v1/org/hospital", self.owner, 204)
        self.doctor("asha", "Dr Asha Test", ""); self.on_duty(self.asha)

    def push(self):
        hospital.push_due(compounder.needs_choice)

    def on_file(self, kind, **search):
        tenant = self.call("GET", "/v1/me", self.owner)["space"]["id"]
        r = self.system.get(f"/{tenant}/fhir/{kind}", params=search, headers={"Authorization": "Bearer t"}); self.assertEqual(r.status_code, 200, r.text)
        return [e["resource"] for e in r.json()["entry"]]

    def known_patient(self, **change):
        """A patient the hospital has seen before, matched by reception."""
        reference = self.arrive(**{**KNOWN, **change})["reference"]; self.push()
        vid = next(v["id"] for v in self.visits(self.asha) if v["reference"] == reference)
        option = self.call("GET", f"/v1/visits/{vid}", self.clerk)["hospital"]["options"][0]
        self.call("PUT", f"/v1/visits/{vid}/patient", self.clerk, 204, patient_id=option["id"]); self.push()
        return vid

    def ask(self, text, visit="", token=None, **more):
        return self.call("POST", "/v1/visits/ask", token or self.asha, text=text, visit_id=visit, **more)["reply"]

    def test_a_new_patient_and_the_prescription_reach_the_hospital(self):
        reference = self.arrive()["reference"]; self.push()
        patient = self.on_file("Patient", identifier=f"aadhi|{reference}")[0]
        self.assertEqual((patient["name"][0]["text"], patient["birthDate"]), ("Test Patient", "1980-03-12"))
        self.assertEqual(self.on_file("MedicationRequest", patient=patient["id"]), [])  # a draft is never sent
        _, vid = self.approve(); self.push(); self.push()
        given = self.on_file("MedicationRequest", patient=patient["id"])
        self.assertEqual([(m["status"], m["medicationCodeableConcept"]["text"]) for m in given], [("active", MEDICINES[0]["name"])])
        self.assertEqual(self.on_file("ClinicalImpression", patient=patient["id"])[0]["assessor"]["display"], "Dr Asha Test")
        self.call("POST", f"/v1/visits/{vid}/takeback", self.asha, 204); self.push()
        self.approve(medicines=[{**MEDICINES[0], "days": "3 days"}]); self.push()
        self.assertEqual([m["status"] for m in self.on_file("MedicationRequest", patient=patient["id"])], ["cancelled", "active"])

    def test_a_person_decides_when_the_phone_number_is_known(self):
        self.arrive(**KNOWN); self.push()
        self.assertEqual(self.news(self.clerk), ["match"])
        self.assertEqual(len(self.on_file("Patient")), 2)
        vid = self.visits(self.asha)[0]["id"]
        self.assertEqual(self.call("GET", f"/v1/visits/{vid}/brief", self.asha)["points"], [])
        self.call("PUT", f"/v1/visits/{vid}/patient", self.clerk, 404, patient_id="sample-2")
        self.call("PUT", f"/v1/visits/{vid}/patient", self.pharmacist, 404, patient_id="sample-1")
        self.call("PUT", f"/v1/visits/{vid}/patient", self.clerk, 204, patient_id=None); self.push()
        self.assertEqual((len(self.on_file("Patient")), self.news(self.clerk)), (3, []))

    def test_the_brief_has_dates_and_sources_and_says_what_is_missing(self):
        brief = self.call("GET", f"/v1/visits/{self.known_patient()}/brief", self.asha)
        self.assertEqual(brief["missing"], [])
        for part in ("Headache again", "Penicillin", "14 March 2026", "Paracetamol 500 mg", "96 mg/dL"):
            self.assertIn(part, brief["text"])
        self.assertTrue(all(p["date"] and p["source"] for p in brief["points"]))
        self.assertNotIn("Headache again", json.dumps(brief["points"]))  # today is not history
        second = self.call("GET", f"/v1/visits/{self.known_patient(phone='9876500002', full_name='Arjun Sample')}/brief", self.asha)
        self.assertEqual(second["missing"], ["allergy", "medicine", "report"]); self.assertIn("Please ask the patient", second["text"])

    def test_questions_are_answered_from_the_records(self):
        vid = self.known_patient()
        for text, expected in (("What medicines did she get?", "Paracetamol 500 mg"), ("Is she allergic to anything?", "Penicillin"), ("Did she ever have blurred vision before?", "Blurred vision when reading"),
                               ("Show me the test reports", "96 mg/dL"), ("Why did she come today?", "Headache again"), ("Any history of asthma?", "Earlier visits"), ("Did she have a fracture?", "can't find"),
                               ("அவருக்கு என்ன ஒவ்வாமை?", "பதிவான ஒவ்வாமைகள்: Penicillin"), ("पिछली बार क्या हुआ?", "पिछली मुलाकातें"), ("ఏ మందులు వాడారు?", "నమోదైన మందులు"), ("ಯಾವ ವರದಿ ಇದೆ?", "ವರದಿಗಳು")):
            with self.subTest(text):
                self.assertIn(expected, self.ask(text, vid))
        self.assertIn("Open the patient", self.ask("What medicines did she get?"))

    def test_it_never_says_what_to_give(self):
        vid = self.known_patient()
        for text in ("What dose should I give?", "Which medicine is best for her?", "Can you diagnose this?", "Should I prescribe antibiotics?", "என்ன மருந்து கொடுக்கலாம்?", "कौन सी दवा दें?", "ఏ మందు ఇవ్వాలి?", "ಯಾವ ಔಷಧಿ ಕೊಡಬೇಕು?"):
            with self.subTest(text):
                self.assertEqual(self.ask(text, vid), compounder._say("decide", language.written_in(text)))

    def test_each_desk_gets_only_its_own_answers(self):
        vid = self.known_patient()
        self.assertIn("240", self.ask("Is paracetamol in stock?", token=self.pharmacist))
        self.assertIn("Out of stock", self.ask("Do we have lubricant or sample eye drops in stock?", token=self.pharmacist))
        self.assertIn("can't see", self.ask("Is paracetamol in stock?", token=self.clerk))
        self.assertIn("1", self.ask("How many patients are waiting?", token=self.clerk))
        self.assertIn("can't see", self.ask("What medicines did she get?", vid, token=self.clerk))
        self.call("GET", f"/v1/visits/{vid}/brief", self.clerk, 403); self.call("GET", f"/v1/visits/{vid}/brief", self.ravi, 404)
        self.approve()
        seen = self.call("GET", f"/v1/visits/{vid}/brief", self.pharmacist)
        self.assertEqual({p["kind"] for p in seen["points"]}, {"allergy"}); self.assertNotIn("Headache", json.dumps(seen))
        self.assertIn("can't see", self.ask("What did the reports say?", vid, token=self.pharmacist))

    def test_the_model_sees_the_question_but_no_name_or_record(self):
        vid = self.known_patient()
        with patch.dict("os.environ", {"AADHI_ASSISTANT_ENABLED": "1"}), patch("services.core.ai_gateway.generate", return_value='{"about":"search","words":["headache"],"medicines":[]}') as model:
            self.assertIn("Headache for one week", self.ask("Meena Sample ku thalai vali irundhadha?", vid))
            sent = json.dumps(model.call_args[0][0])
            for private in ("Meena", "Penicillin", "Headache"):
                self.assertNotIn(private, sent)
            model.return_value = '{"about":"decide"}'
            self.assertIn("doctor's", self.ask("Meena Sample ku enna kudukalam?", vid))
            model.return_value = "Give 500 mg twice a day"
            self.assertIn("can't find", self.ask("Meena Sample ku enna kudukalam?", vid))

    def test_nothing_is_lost_while_the_hospital_is_away(self):
        reference = self.arrive()["reference"]
        with patch.object(hospital, "_client", side_effect=httpx.ConnectError("away")):
            self.push(); vid = self.visits(self.asha)[0]["id"]
            self.assertTrue(self.call("GET", f"/v1/visits/{vid}", self.asha)["hospital"]["trouble"])
        self.approve()  # the doctor can carry on
        with patch.object(hospital, "now", return_value=hospital.now() + 60):
            self.push()
            with patch.object(hospital, "_client", side_effect=httpx.ConnectError("away")):
                self.assertIn("can't reach", self.ask("Any allergies?", vid))
        self.assertEqual(self.on_file("Encounter", identifier=f"aadhi|{reference}")[0]["status"], "finished")

    def test_only_the_owner_connects_and_hospitals_do_not_mix(self):
        self.call("PUT", "/v1/org/hospital", self.asha, 403)
        other = self.join("x@example.test", "Other Hospital"); self.assertFalse(self.call("GET", "/v1/org/hospital", other)["connected"])
        self.arrive(); self.push()
        self.assertEqual(len(self.call("GET", "/v1/org/hospital", self.owner)["patients"]), 3)
        self.call("PUT", "/v1/org/hospital", other, 204); self.assertEqual(len(self.call("GET", "/v1/org/hospital", other)["patients"]), 2)
        self.assertEqual(self.system.get("/someone-else/fhir/Patient").status_code, 401)

def load_tests(loader, standard, pattern):
    return unittest.TestSuite(HospitalTests(n) for n in vars(HospitalTests) if n.startswith("test_"))

if __name__ == "__main__":
    unittest.main()
