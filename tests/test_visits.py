"""One made-up patient's visit, from reception to the doctor to the pharmacy and back."""
import unittest
from tests.test_companion import CompanionTests as Base
from tests.test_roles import PATIENT

MEDICINES = [{"name": "Eye drops (sample)", "use": "1 drop, morning and night", "days": "5 days"}]

class VisitTests(Base):
    def setUp(self):
        super().setUp()
        self.owner = self.join("o@example.test", "Demo Hospital")
        self.desk = {t: self.call("POST", "/v1/roles", self.owner, 201, template=t)["id"] for t in ("reception", "cabin", "pharmacy")}
        self.people = {}
        self.asha, self.ravi, self.pharmacist, self.clerk = (self.person(n) for n in ("asha", "ravi", "pharma", "clerk"))
        self.allow("pharma", "pharmacy"); self.allow("clerk", "reception")
        self.doctor("asha", "Dr Asha Test", "Eye"); self.doctor("ravi", "Dr Ravi Test", "")
        self.front, self.cabin = self.device("reception"), self.device("cabin")

    def person(self, name):
        token = self.join(f"{name}@example.test")
        self.call("POST", "/v1/me/join", token, 204, code=self.call("POST", "/v1/org/invitations", self.owner, 201, email=f"{name}@example.test")["code"])
        self.people[name] = next(p["id"] for p in self.call("GET", "/v1/org/team", self.owner)["people"] if p["email"] == f"{name}@example.test")
        return token

    def allow(self, name, *desks):
        self.call("PUT", f"/v1/org/team/{self.people[name]}/access", self.owner, 204, role_ids=[self.desk[d] for d in desks])

    def doctor(self, name, title, department):
        self.call("PUT", f"/v1/org/doctors/{self.people[name]}", self.owner, 204, name=title, registration="TEST-1", department=department)

    def device(self, desk):
        code = self.call("POST", "/v1/devices/pairings", self.owner, 201, role_id=self.desk[desk])["provisioning_token"]
        return self.call("POST", "/v1/devices/register", expect=201, provisioning_token=code, model="bench", app_version="1")["device_token"]

    def on_duty(self, token, on=True):
        self.call("PUT", "/v1/duty/me", token, 204, on=on)

    def form(self, key, task, values):
        draft = self.call("POST", f"/v1/forms/{task}/preview", key, 201, values=values, consent=True)
        return self.call("POST", f"/v1/entries/{draft['entry_id']}/confirm", key, approval_token=draft["approval_token"])

    def arrive(self, **change):
        return self.form(self.front, "new-patient", {**PATIENT, **change})

    def visits(self, token):
        return self.call("GET", "/v1/visits", token)["visits"]

    def news(self, token):
        return [n["kind"] for n in self.call("GET", "/v1/notices", token)["notices"]]

    def open(self, token):
        return self.call("GET", f"/v1/visits/{self.visits(token)[0]['id']}", token)

    def approve(self, token=None, medicines=MEDICINES, expect=200, **change):
        v = self.open(token or self.asha)
        return self.call("POST", f"/v1/visits/{v['id']}/approve", token or self.asha, expect, **{"version": v["version"], "notes": "Private note", "advice": "Rest your eyes", "medicines": medicines, **change}), v["id"]

    def test_a_visit_goes_round_the_hospital(self):
        self.on_duty(self.asha); self.on_duty(self.ravi)
        done = self.arrive()
        self.assertEqual(done["doctor"], "Dr Asha Test")  # the eye doctor, because the patient chose Eye
        self.assertEqual((self.news(self.asha), self.news(self.ravi), self.news(self.pharmacist)), (["patient"], [], []))
        self.form(self.cabin, "history", {"reference": done["reference"], "problem": "Blurred vision", "since": "This week", "allergies": "Penicillin"})
        seen = self.open(self.asha)
        self.assertEqual((seen["person"]["name"], seen["person"]["allergies"], len(seen["forms"])), ("Test Patient", "Penicillin", 2))
        self.assertEqual(self.visits(self.ravi), []); self.assertEqual(self.visits(self.pharmacist), [])
        _, vid = self.approve()
        self.assertEqual((self.news(self.asha), self.news(self.pharmacist)), ([], ["prescription"]))
        got = self.open(self.pharmacist)
        self.assertEqual((got["medicines"], got["approved"]["name"], got["person"]["allergies"]), (MEDICINES, "Dr Asha Test", "Penicillin"))
        self.assertNotIn("notes", got); self.assertNotIn("forms", got)
        # two ways
        self.call("POST", f"/v1/visits/{vid}/messages", self.pharmacist, 201, text="Out of stock. Is another brand fine?")
        self.assertEqual(self.news(self.asha), ["message"])
        self.call("POST", f"/v1/visits/{vid}/messages", self.asha, 201, text="Yes, please.")
        self.assertEqual([m["side"] for m in self.open(self.pharmacist)["messages"]], ["pharmacy", "doctor"])
        self.call("POST", f"/v1/visits/{vid}/collected", self.pharmacist, 409)
        self.call("POST", f"/v1/visits/{vid}/ready", self.pharmacist, 204)
        self.call("POST", f"/v1/visits/{vid}/takeback", self.asha, 409)
        self.call("POST", f"/v1/visits/{vid}/collected", self.pharmacist, 204)
        self.assertEqual(self.visits(self.clerk)[0]["status"], "done")

    def test_only_the_visits_own_doctor_can_approve(self):
        self.on_duty(self.asha); self.arrive()
        v = self.open(self.asha)
        for token, expect in ((self.ravi, 404), (self.pharmacist, 404), (self.clerk, 403), (self.owner, 403), (self.front, 403), (self.join("x@example.test", "Other"), 404)):
            for path in ("approve", "draft"):
                self.call("POST" if path == "approve" else "PUT", f"/v1/visits/{v['id']}/{path}", token, expect, version=v["version"], medicines=MEDICINES)
        reception = self.open(self.clerk)
        self.assertTrue({"notes", "medicines", "forms", "messages"}.isdisjoint(reception)); self.assertNotIn("allergies", reception["person"])

    def test_a_draft_stays_with_the_doctor_and_old_screens_cannot_overwrite(self):
        self.on_duty(self.asha); self.arrive()
        v = self.open(self.asha)
        saved = self.call("PUT", f"/v1/visits/{v['id']}/draft", self.asha, version=v["version"], notes="x", medicines=MEDICINES)
        self.assertEqual(saved["version"], self.open(self.asha)["version"])
        self.assertEqual(self.visits(self.pharmacist), [])
        self.approve(expect=409, version=v["version"])
        self.approve(medicines=[{"name": "A", "use": ""}], expect=422)
        self.approve()
        self.approve(expect=409)

    def test_taking_back_hides_it_until_approved_again(self):
        self.on_duty(self.asha); self.arrive(); _, vid = self.approve()
        self.call("POST", f"/v1/visits/{vid}/takeback", self.asha, 204)
        self.assertEqual(self.news(self.pharmacist), ["withdrawn"])
        self.assertNotIn("medicines", self.open(self.pharmacist))
        self.call("POST", f"/v1/visits/{vid}/ready", self.pharmacist, 409)
        self.approve(medicines=[{**MEDICINES[0], "days": "3 days"}])
        self.assertEqual(self.open(self.pharmacist)["medicines"][0]["days"], "3 days")

    def test_without_medicines_the_pharmacy_is_not_told(self):
        self.on_duty(self.asha); self.arrive()
        self.assertEqual(self.approve(medicines=[])[0], {"status": "done"})
        self.assertEqual((self.news(self.pharmacist), self.visits(self.pharmacist)), ([], []))

    def test_nobody_on_duty_then_someone_comes(self):
        self.assertIsNone(self.arrive()["doctor"])
        self.assertEqual(self.news(self.clerk), ["nobody"])
        self.on_duty(self.ravi)
        self.assertEqual((self.news(self.clerk), self.news(self.ravi)), ([], ["patient"]))
        self.assertEqual(self.visits(self.clerk)[0]["doctor"], "Dr Ravi Test")

    def test_queues_are_shared_and_visits_can_be_handed_over(self):
        self.doctor("asha", "Dr Asha Test", ""); self.on_duty(self.asha); self.on_duty(self.ravi)
        self.assertEqual({self.arrive()["doctor"], self.arrive()["doctor"]}, {"Dr Asha Test", "Dr Ravi Test"})
        vid = self.visits(self.asha)[0]["id"]
        self.call("PUT", f"/v1/visits/{vid}/doctor", self.clerk, 204, user_id=self.people["ravi"])
        self.assertEqual((self.visits(self.asha), len(self.visits(self.ravi))), ([], 2))
        self.call("PUT", f"/v1/duty/{self.people['ravi']}", self.asha, 403, on=False)
        # someone who leaves does not take patients with them
        self.call("DELETE", f"/v1/org/team/{self.people['ravi']}", self.owner, 204)
        self.assertEqual(len(self.visits(self.asha)), 2)

    def test_urgent_patients_come_first_and_a_deleted_registration_ends_the_visit(self):
        self.on_duty(self.asha); self.arrive(); self.arrive(reason="மூச்சு விட முடியவில்லை")
        first, second = self.visits(self.asha)
        self.assertEqual((first["urgent"], second["urgent"]), (True, False))
        entries = self.call("GET", f"/v1/roles/{self.desk['reception']}/entries", self.owner)["entries"]
        for e in entries:
            self.call("DELETE", f"/v1/roles/{self.desk['reception']}/entries/{e['id']}", self.owner, 204)
        self.assertEqual((self.visits(self.asha), self.news(self.asha)), ([], []))

    def test_a_repeated_confirmation_does_not_start_a_second_visit(self):
        self.on_duty(self.asha)
        draft = self.call("POST", "/v1/forms/new-patient/preview", self.front, 201, values=PATIENT, consent=True)
        for _ in range(2):
            self.call("POST", f"/v1/entries/{draft['entry_id']}/confirm", self.front, approval_token=draft["approval_token"])
        self.assertEqual(len(self.visits(self.asha)), 1)

def load_tests(loader, standard, pattern):
    return unittest.TestSuite(VisitTests(n) for n in vars(VisitTests) if n.startswith("test_"))

if __name__ == "__main__":
    unittest.main()
