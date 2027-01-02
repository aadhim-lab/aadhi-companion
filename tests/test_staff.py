"""Staff access, emergency alerts, device health and app updates."""
import hashlib
import json
import tempfile
import unittest
from services.companion.store import connection
from pathlib import Path
from unittest.mock import patch
from services.companion import staff
from tests.test_companion import CompanionTests as Base
from tests.test_roles import PATIENT

class StaffTests(Base):
    def setUp(self):
        super().setUp()
        self.owner = self.join("o@example.test", "Demo Hospital")
        self.desk = {t: self.call("POST", "/v1/roles", self.owner, 201, template=t)["id"] for t in ("reception", "cabin", "pharmacy")}
        self.doctor = self.join("doctor@example.test")
        code = self.call("POST", "/v1/org/invitations", self.owner, 201, email="doctor@example.test")["code"]
        self.call("POST", "/v1/me/join", self.doctor, 204, code=code)
        self.doctor_id = next(p["id"] for p in self.call("GET", "/v1/org/team", self.owner)["people"] if p["email"] == "doctor@example.test")

    def device(self, desk):
        code = self.call("POST", "/v1/devices/pairings", self.owner, 201, role_id=self.desk[desk])["provisioning_token"]
        return self.call("POST", "/v1/devices/register", expect=201, provisioning_token=code, model="bench", app_version="1")["device_token"]

    def allow(self, *desks, expect=204):
        self.call("PUT", f"/v1/org/team/{self.doctor_id}/access", self.owner, expect, role_ids=[self.desk[d] for d in desks])

    def register(self, key):
        draft = self.call("POST", "/v1/forms/new-patient/preview", key, 201, values=PATIENT, consent=True)
        return self.call("POST", f"/v1/entries/{draft['entry_id']}/confirm", key, approval_token=draft["approval_token"])["reference"]

    def alerts(self, token):
        return self.call("GET", "/v1/alerts", token)["alerts"]

    def test_staff_see_only_the_desks_they_were_given(self):
        self.register(self.device("reception"))
        path = f"/v1/roles/{self.desk['reception']}"
        self.assertEqual(self.call("GET", "/v1/desks", self.doctor), {"desks": []})
        self.call("GET", path + "/entries", self.doctor, 403)
        self.allow("reception")
        self.assertEqual(self.call("GET", "/v1/desks", self.doctor)["desks"], [{"id": self.desk["reception"], "name": "Hospital reception", "waiting": 1}])
        entry = self.call("GET", path + "/entries", self.doctor)["entries"][0]
        self.assertEqual(entry["values"][0]["value"], "Test Patient")
        self.call("GET", path + "/results", self.doctor)
        self.call("GET", f"/v1/roles/{self.desk['cabin']}/entries", self.doctor, 403)
        # They can finish work, but not delete records, change the desk or give access.
        self.call("DELETE", f"{path}/entries/{entry['id']}", self.doctor, 403)
        self.call("GET", path, self.doctor, 403)
        self.call("GET", "/v1/org/team", self.doctor, 403)
        self.call("PUT", f"/v1/org/team/{self.doctor_id}/access", self.doctor, 403, role_ids=[self.desk["cabin"]])
        self.call("POST", f"{path}/entries/{entry['id']}/done", self.doctor, 204)
        self.allow()
        self.call("GET", path + "/entries", self.doctor, 403)

    def test_a_device_cannot_read_records(self):
        self.call("GET", f"/v1/roles/{self.desk['reception']}/entries", self.device("reception"), 403)
        self.call("GET", "/v1/alerts", self.device("reception"), 403)
        self.call("GET", "/v1/desks", self.device("reception"), 403)

    def test_access_stays_inside_the_organisation(self):
        other = self.join("x@example.test", "Other Hospital")
        theirs = self.call("POST", "/v1/roles", other, 201, template="cabin")["id"]
        self.call("PUT", f"/v1/org/team/{self.doctor_id}/access", self.owner, 404, role_ids=[theirs])
        self.call("PUT", f"/v1/org/team/{self.doctor_id}/access", other, 404, role_ids=[theirs])
        self.call("DELETE", f"/v1/org/team/{self.doctor_id}", other, 404)
        self.call("GET", f"/v1/roles/{self.desk['cabin']}/entries", other, 404)
        self.call("POST", "/v1/forms/history/check", self.device("cabin"), key="problem", value="Chest pain")
        self.assertEqual(self.alerts(other), [])
        self.call("POST", f"/v1/alerts/{self.alerts(self.owner)[0]['id']}/seen", other, 404)

    def test_an_emergency_alerts_the_right_staff_before_the_form_is_sent(self):
        key = self.device("cabin")
        self.call("POST", "/v1/forms/history/check", key, key="problem", value="A small cough")
        self.assertEqual(self.alerts(self.owner), [])
        for _ in range(2):
            self.call("POST", "/v1/forms/history/check", key, key="problem", value="I have chest pain")
        found = self.alerts(self.owner)
        self.assertEqual([(a["kind"], a["desk"]) for a in found], [("emergency", "Doctor's cabin")])
        self.assertNotIn("chest", json.dumps(found))
        self.assertEqual(self.alerts(self.doctor), [])
        self.call("POST", f"/v1/alerts/{found[0]['id']}/seen", self.doctor, 404)
        self.allow("cabin")
        self.assertEqual(len(self.alerts(self.doctor)), 1)
        self.call("POST", f"/v1/alerts/{found[0]['id']}/seen", self.doctor, 204)
        self.assertEqual(self.alerts(self.owner), [])
        self.call("POST", "/v1/forms/history/check", key, key="problem", value="I have chest pain")  # said again after someone came
        self.assertEqual(len(self.alerts(self.owner)), 1)
        with patch.object(staff, "REPEAT_SECONDS", -1):  # nobody answered the last one
            self.call("POST", "/v1/forms/history/check", key, key="problem", value="I have chest pain")
        self.assertEqual(len(self.alerts(self.owner)), 2)

    def test_a_question_can_raise_an_alert_but_a_password_or_a_private_talk_does_not(self):
        def ask(key, text):
            session = self.call("POST", "/v1/sessions", key, 201, language="en-IN")["session_id"]
            self.count += 1
            return self.call("POST", f"/v1/sessions/{session}/turns", key, text=text, idempotency_key=f"question-{self.count}")
        key = self.device("reception")
        ask(key, "my pin is 4321")
        ask(self.doctor, "I want to die")  # someone's own companion is never reported to their employer
        self.assertEqual(self.alerts(self.owner), [])
        ask(key, "I want to die")
        self.assertEqual([a["kind"] for a in self.alerts(self.owner)], ["crisis"])

    def test_removing_someone_ends_their_access(self):
        self.allow("reception")
        self.call("DELETE", f"/v1/org/team/{self.doctor_id}", self.owner, 204)
        self.call("GET", "/v1/desks", self.doctor, 401)
        self.assertEqual([p["email"] for p in self.call("GET", "/v1/org/team", self.owner)["people"]], ["o@example.test"])
        me = self.call("GET", "/v1/org/team", self.owner)["people"][0]["id"]
        self.call("DELETE", f"/v1/org/team/{me}", self.owner, 409)
        again = self.call("POST", "/v1/login", email="doctor@example.test", password="long-test-password")["token"]
        self.assertEqual(self.call("GET", "/v1/me", again)["space"]["kind"], "personal")  # their own space is untouched

    def test_device_reports_battery_and_version(self):
        key = self.device("reception")
        shown = lambda: self.call("GET", f"/v1/roles/{self.desk['reception']}", self.owner)["devices"][0]
        self.call("POST", "/v1/devices/me/heartbeat", key, app_version="0.1", config_version=1)  # an older app
        self.assertEqual((shown()["app_version"], shown()["battery"], shown()["charging"]), ("0.1", None, None))
        self.call("POST", "/v1/devices/me/heartbeat", key, app_version="0.2", config_version=1, version_code=2, battery_percent=18, charging=False)
        self.assertEqual((shown()["app_version"], shown()["battery"], shown()["charging"]), ("0.2", 18, False))
        self.call("POST", "/v1/devices/me/heartbeat", key, 422, app_version="0.2", config_version=1, battery_percent=101)

    def test_updates(self):
        key = self.device("reception")
        check = lambda code: self.call("GET", f"/v1/devices/me/update?version_code={code}", key)["update"]
        self.assertIsNone(check(1))
        self.call("GET", "/v1/devices/me/update/file", key, 404)
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", {"AADHI_UPDATES_DIR": folder}):
            app = b"PK made-up app"
            (Path(folder) / "aadhi.apk").write_bytes(app)
            about = {"file": "aadhi.apk", "version_code": 2, "version_name": "0.2"}
            (Path(folder) / "release.json").write_text(json.dumps(about))
            self.assertEqual(check(1), {"version_code": 2, "version_name": "0.2", "size": len(app), "sha256": hashlib.sha256(app).hexdigest()})
            self.assertIsNone(check(2))
            got = self.http.get("/v1/devices/me/update/file", headers={"Authorization": f"Bearer {key}"})
            self.assertEqual(got.content, app)
            self.call("GET", "/v1/devices/me/update/file", self.owner, 403)
            self.call("GET", "/v1/devices/me/update/file", expect=401)
            for bad in ({"file": "../secret.apk"}, {"file": "notes.txt"}, {"version_code": "3"}, {"file": "missing.apk"}):
                (Path(folder) / "release.json").write_text(json.dumps({**about, **bad}))
                self.assertIsNone(check(1), bad)

    def test_no_update_during_an_exam(self):
        self.desk["neet"] = self.call("POST", "/v1/roles", self.owner, 201, template="neet")["id"]
        key = self.device("neet")
        with patch("services.companion.updates.release", return_value=(Path(__file__), {"version_code": 9})):
            self.assertEqual(self.call("GET", "/v1/devices/me/update?version_code=1", key)["update"], {"version_code": 9})
            self.call("POST", "/v1/exams/mock-test/start", key, 201, name="Asha", roll_number="1")
            self.assertIsNone(self.call("GET", "/v1/devices/me/update?version_code=1", key)["update"])
            self.call("GET", "/v1/devices/me/update/file", key, 409)

    def test_a_device_connects_with_six_digits(self):
        owner = self.join("digits@example.test", "Demo Hospital"); role = self.call("POST", "/v1/roles", owner, 201, template="reception")["id"]
        staff = self.join("digits2@example.test")
        def fresh():
            return self.call("POST", "/v1/devices/claims", expect=201, model="Aadhi 10", app_version="1")
        def collect(claim, expect=200):
            return self.call("POST", "/v1/devices/claims/collect", expect=expect, claim=claim["claim"])
        new = fresh()
        self.assertRegex(new["code"], r"^\d{6}$"); self.assertEqual(collect(new), {"status": "waiting"})
        self.assertEqual(self.call("POST", "/v1/devices/claims/look", owner, code=new["code"])["model"], "Aadhi 10")
        self.call("POST", "/v1/devices/claims/approve", staff, 404, code=new["code"], role_id=role)
        self.call("POST", "/v1/devices/claims/approve", owner, 204, code=new["code"], role_id=role)
        self.call("POST", "/v1/devices/claims/approve", staff, 404, code=new["code"])  # already taken
        ready = collect(new)
        self.assertEqual(self.call("GET", "/v1/devices/me/config", ready["device_token"])["role"]["name"], "Hospital reception")
        collect(new, 404)
        mine = fresh(); self.call("POST", "/v1/devices/claims/approve", staff, 204, code=mine["code"])
        config = self.call("GET", "/v1/devices/me/config", collect(mine)["device_token"])
        self.assertEqual((config["role"], config["mode"], len(config["suggestions"])), (None, "personal", 3))
        # a role removed in between connects nothing
        late = fresh(); self.call("POST", "/v1/devices/claims/approve", owner, 204, code=late["code"], role_id=role)
        with connection() as db:
            db.execute("DELETE FROM companion_roles WHERE id=?", (role,))
        collect(late, 404)
        # guessing stops
        codes = [self.http.post("/v1/devices/claims/look", json={"code": f"{n:06d}"}, headers={"Authorization": f"Bearer {staff}"}).status_code for n in range(12)]
        self.assertEqual(codes[-1], 429)

def load_tests(loader, tests, pattern):
    """Only the tests written here; the shared ones run in their own module."""
    return unittest.TestSuite(StaffTests(n) for n in vars(StaffTests) if n.startswith("test_"))

if __name__ == "__main__":
    unittest.main()
