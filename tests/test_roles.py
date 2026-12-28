import json
import unittest
from unittest.mock import patch
from services.companion import roles
from tests.test_companion import CompanionTests as Base

PATIENT = {"full_name": "Test Patient", "birth_date": "12/03/1980", "gender": "female", "phone": "+91 98765 43210", "department": "Eye", "reason": "Blurred vision"}

class RoleTests(Base):
    """Reuses the companion test helpers; the inherited tests run in their own module."""

    def owner(self, email="o@example.test", name="Demo Hospital"):
        return self.join(email, name)

    def role(self, token, template):
        return self.call("POST", "/v1/roles", token, 201, template=template)["id"]

    def at_work(self, token, role_id):
        code = self.call("POST", "/v1/devices/pairings", token, 201, role_id=role_id)["provisioning_token"]
        made = self.call("POST", "/v1/devices/register", expect=201, provisioning_token=code, model="bench", app_version="1")
        return made["device_id"], made["device_token"]

    def fill(self, key, values=PATIENT, consent=True, expect=201):
        return self.call("POST", "/v1/forms/new-patient/preview", key, expect, values=values, consent=consent)

    # reception

    def test_patient_is_registered_only_after_consent_and_confirmation(self):
        token = self.owner(); rid = self.role(token, "reception"); _, key = self.at_work(token, rid)
        self.fill(key, consent=False, expect=422)
        draft = self.fill(key)
        self.assertEqual({v["key"]: v["value"] for v in draft["values"]}["phone"], "9876543210")
        self.assertEqual({v["key"]: v["value"] for v in draft["values"]}["birth_date"], "1980-03-12")
        self.assertEqual(self.call("GET", f"/v1/roles/{rid}/entries", token)["entries"], [])
        self.call("POST", f"/v1/entries/{draft['entry_id']}/confirm", key, 409, approval_token="x" * 32)
        first = self.call("POST", f"/v1/entries/{draft['entry_id']}/confirm", key, approval_token=draft["approval_token"])
        again = self.call("POST", f"/v1/entries/{draft['entry_id']}/confirm", key, approval_token=draft["approval_token"])
        self.assertEqual(first["reference"], again["reference"])
        saved = self.call("GET", f"/v1/roles/{rid}/entries", token)["entries"]
        self.assertEqual([e["reference"] for e in saved], [first["reference"]])
        self.call("POST", f"/v1/roles/{rid}/entries/{draft['entry_id']}/done", token, 204)
        self.call("DELETE", f"/v1/roles/{rid}", token, 409)
        self.call("DELETE", f"/v1/roles/{rid}/entries/{draft['entry_id']}", token, 204)

    def test_bad_details_are_refused(self):
        token = self.owner(); _, key = self.at_work(token, self.role(token, "reception"))
        for change in ({"phone": "12345"}, {"birth_date": "2999-01-01"}, {"birth_date": "31/02/2000"}, {"gender": "x"}, {"full_name": " "}, {"admin": "1"}):
            self.fill(key, {**PATIENT, **change}, expect=422)
        self.assertEqual(self.call("POST", "/v1/forms/new-patient/check", key, key="phone", value="98765")["problem"], "Enter a 10-digit mobile number")

    # free speech

    def fill_from(self, key, said, answer, consent=True, expect=200):
        with patch.dict("os.environ", {"AADHI_ASSISTANT_ENABLED": "1"}), patch("services.core.ai_gateway.generate", return_value=answer if isinstance(answer, str) else json.dumps({"values": answer})) as model:
            return self.call("POST", "/v1/forms/new-patient/fill", key, expect, text=said, consent=consent), model

    def test_one_free_answer_fills_the_form(self):
        token = self.owner(); _, key = self.at_work(token, self.role(token, "reception"))
        said = "I am Meena, born 12 March 1980, my number is 98765 43210, my eyes are blurred"
        full = {"full_name": "Meena", "birth_date": "1980-03-12", "phone": "9876543210", "department": "Eye", "reason": "my eyes are blurred"}
        self.assertEqual(self.fill_from(key, said, full)[0], {"values": full, "alert": None, "alert_language": None})
        _, model = self.fill_from(key, said, full, consent=False, expect=422)
        model.assert_not_called()
        self.assertEqual(self.call("POST", "/v1/forms/new-patient/fill", key, text=said, consent=True)["values"], {})  # no model

    def test_what_a_model_makes_up_is_thrown_away(self):
        token = self.owner(); _, key = self.at_work(token, self.role(token, "reception"))
        invented = {"full_name": "Meena", "phone": "9999999999", "birth_date": "1975-01-01", "gender": "Queen", "admin": "yes", "address": True}
        self.assertEqual(self.fill_from(key, "I am Meena", invented)[0]["values"], {"full_name": "Meena"})
        for broken in ("no idea", '{"values": [1]}', '{"values": '):
            self.assertEqual(self.fill_from(key, "I am Meena", broken)[0]["values"], {})

    def test_an_emergency_never_reaches_the_model(self):
        token = self.owner(); _, key = self.at_work(token, self.role(token, "reception"))
        for said in ("I am Meena and I have chest pain", "நெஞ்சு வலிக்கிறது"):
            out, model = self.fill_from(key, said, {"full_name": "Meena"})
            model.assert_not_called()
            self.assertIn("112", out["alert"])
        self.assertEqual(len(self.call("GET", "/v1/alerts", token)["alerts"]), 1)

    def test_a_conversation_offers_the_right_form(self):
        token = self.owner(); _, key = self.at_work(token, self.role(token, "reception"))
        for said, wanted in (("I want to register as a new patient", "new-patient"), ("புதிய நோயாளி பதிவு", "new-patient"), ("I have an appointment, how do I check in?", "check-in"), ("What are the visiting hours?", None)):
            found = self.say(key, said)["proposal"]
            self.assertEqual(found and found["task_id"], wanted, said)
        with patch.dict("os.environ", {"AADHI_ASSISTANT_ENABLED": "1"}), patch("services.core.ai_gateway.generate") as model:
            for task, wanted in (("new-patient", "new-patient"), ("delete-everything", None), (["x"], None)):
                model.return_value = json.dumps({"reply": "Sure", "proposal": {"type": "form", "task_id": task}})
                found = self.say(key, "My eyes are blurred")["proposal"]
                self.assertEqual(found and found["task_id"], wanted)

    def test_emergency_words_alert_at_once(self):
        token = self.owner(); _, key = self.at_work(token, self.role(token, "reception"))
        self.assertIn("112", self.call("POST", "/v1/forms/new-patient/check", key, key="reason", value="chest pain since morning")["alert"])

    def test_hospital_desks_share_the_reference_number(self):
        token, other = self.owner(), self.owner("b@example.test", "Other Hospital")
        _, desk = self.at_work(token, self.role(token, "reception"))
        draft = self.fill(desk); path = f"/v1/entries/{draft['entry_id']}/confirm"
        cabin = self.role(token, "cabin"); _, key = self.at_work(token, cabin)
        ref = self.call("POST", path, desk, approval_token=draft["approval_token"])["reference"]
        spoken = ref.lower().replace("-", " ")
        checked = self.call("POST", "/v1/forms/history/check", key, key="reference", value=spoken)
        self.assertEqual(checked, {"value": ref, "problem": None, "alert": None, "alert_language": None})  # nothing about the patient
        self.assertTrue(self.call("POST", "/v1/forms/history/check", key, key="reference", value="AD-000000")["problem"])
        _, theirs = self.at_work(other, self.role(other, "cabin"))
        self.assertTrue(self.call("POST", "/v1/forms/history/check", theirs, key="reference", value=ref)["problem"])
        d = self.call("POST", "/v1/forms/history/preview", key, 201, consent=True, values={"reference": ref, "problem": "Chest pain", "since": "Today", "allergies": "none"})
        self.call("POST", f"/v1/entries/{d['entry_id']}/confirm", key, approval_token=d["approval_token"])
        entry = self.call("GET", f"/v1/roles/{cabin}/entries", token)["entries"][0]
        self.assertTrue(entry["urgent"])
        linked = entry["linked"]
        self.assertIn("Test Patient", [v["value"] for v in linked["values"]])
        for _ in range(8):
            self.call("POST", "/v1/forms/history/check", key, key="reference", value="AD-111111")
        self.call("POST", "/v1/forms/history/check", key, 429, key="reference", value="AD-111111")

    def test_old_entries_are_deleted(self):
        token = self.owner(); rid = self.role(token, "reception"); _, key = self.at_work(token, rid)
        draft = self.fill(key)
        self.call("POST", f"/v1/entries/{draft['entry_id']}/confirm", key, approval_token=draft["approval_token"])
        with patch.object(roles, "now", return_value=roles.now() + 31 * 86400):
            self.assertEqual(self.call("GET", f"/v1/roles/{rid}/entries", token)["entries"], [])

    # lock

    def test_a_role_device_can_do_nothing_else(self):
        token = self.owner(); rid = self.role(token, "reception"); did, key = self.at_work(token, rid)
        config = self.call("GET", f"/v1/devices/{did}/config", key)
        self.assertEqual((config["role"]["name"], config["mode"], config["domains"]), ("Hospital reception", "shared", []))
        self.assertNotIn("guidance", config["role"])
        self.call("POST", "/v1/exams/mock-test/start", key, 404, name="A", roll_number="1")
        for method, path in (("GET", "/v1/reminders"), ("GET", "/v1/me"), ("GET", "/v1/roles"), ("GET", f"/v1/roles/{rid}/entries"), ("GET", "/v1/org/requests")):
            self.call(method, path, key, 403)
        self.assertIn("5 pm", self.say(key, "What are the visiting hours?", "banking")["reply_text"])
        self.assertIn("couldn't find", self.say(key, "What is an EMI?", "banking")["reply_text"])

    def test_role_changes_reach_the_device(self):
        token = self.owner(); rid = self.role(token, "reception"); did, key = self.at_work(token, rid)
        seen = self.call("GET", f"/v1/devices/{did}/config", key)["config_version"]
        role = self.call("GET", f"/v1/roles/{rid}", token)["role"]
        role = {k: v for k, v in role.items() if k not in ("id", "version")}
        role["tasks"] = [t for t in role["tasks"] if t["kind"] == "form"]
        self.call("PUT", f"/v1/roles/{rid}", token, 204, **role)
        self.assertTrue(self.call("POST", f"/v1/devices/{did}/heartbeat", key, app_version="1", config_version=seen)["config_changed"])
        self.call("POST", "/v1/sessions", key, 403, language="en-IN")
        neet = self.role(token, "neet")
        self.call("PUT", f"/v1/devices/{did}/role", token, 204, role_id=neet)
        self.assertEqual(self.call("GET", f"/v1/devices/{did}/config", key)["role"]["name"], "NEET study desk")
        self.fill(key, expect=404)

    def test_roles_are_private_to_the_business(self):
        a, b = self.owner(), self.owner("b@example.test", "Other")
        rid = self.role(a, "reception"); did, _ = self.at_work(a, rid)
        for method, path in (("GET", ""), ("DELETE", ""), ("GET", "/entries"), ("GET", "/results")):
            self.call(method, f"/v1/roles/{rid}{path}", b, 404)
        self.call("POST", "/v1/devices/pairings", b, 404, role_id=rid)
        self.call("PUT", f"/v1/devices/{did}/role", b, 404, role_id=self.role(b, "neet"))

    def test_bad_role_definitions_are_refused(self):
        token = self.owner(); rid = self.role(token, "blank")
        good = {k: v for k, v in self.call("GET", f"/v1/roles/{rid}", token)["role"].items() if k not in ("id", "version")}
        form = {"id": "f", "kind": "form", "title": "F", "fields": [{"key": "a", "label": "A", "type": "choice", "choices": ["one"]}]}
        for tasks in ([], [form], [good["tasks"][0]] * 2, [{"id": "x", "kind": "shell", "title": "X"}]):
            self.assertIn(self.http.put(f"/v1/roles/{rid}", json={**good, "tasks": tasks}, headers={"Authorization": f"Bearer {token}"}).status_code, (422,))

    # exams

    def exam(self, template="neet"):
        token = self.owner("t@example.test", "Coaching Centre"); rid = self.role(token, template); did, key = self.at_work(token, rid)
        return token, rid, key, self.call("POST", "/v1/exams/mock-test/start", key, 201, name="Asha", roll_number="N-7")

    def test_exam_is_marked_by_the_server_and_hides_answers(self):
        token, rid, key, paper = self.exam()
        self.assertEqual(len(paper["questions"]), 15)
        self.assertFalse(any("answer" in q or "explanation" in q for q in paper["questions"]))
        self.assertEqual({q["subject"] for q in paper["questions"]}, {"Physics", "Chemistry", "Biology"})
        right = {q["text"]: q["answer"] for q in roles.TEMPLATES["neet"]["role"]["questions"]}
        q = paper["questions"]
        path = f"/v1/attempts/{paper['attempt_id']}"
        self.call("PUT", path + "/answers", key, answers={q[0]["id"]: right[q[0]["text"]], q[1]["id"]: (right[q[1]["text"]] + 1) % 4})
        self.call("PUT", path + "/answers", key, 422, answers={q[0]["id"]: 9})
        self.call("POST", path + "/check", key, 403, question_id=q[0]["id"], choice=1)
        done = self.call("POST", path + "/submit", key, answers={q[2]["id"]: right[q[2]["text"]]})
        self.assertEqual((done["result"]["score"], done["result"]["max"], done["result"]["skipped"]), (7, 60, 12))
        self.assertIn("explanation", done["questions"][0])
        self.assertEqual(self.call("POST", path + "/submit", key, answers={q[3]["id"]: right[q[3]["text"]]})["result"]["score"], 7)
        row = self.call("GET", f"/v1/roles/{rid}/results", token)["results"][0]
        self.assertEqual((row["candidate"], row["roll_number"], row["result"]["score"]), ("Asha", "N-7", 7))

    def test_no_help_and_no_second_exam_while_one_runs(self):
        _, _, key, paper = self.exam()
        self.call("POST", "/v1/sessions", key, 403, language="en-IN")
        self.call("POST", "/v1/exams/practice/start", key, 409, subject="Physics")
        self.assertEqual(self.call("GET", "/v1/attempts/current", key)["attempt"]["attempt_id"], paper["attempt_id"])
        self.call("POST", f"/v1/attempts/{paper['attempt_id']}/submit", key, answers={})
        self.assertIsNone(self.call("GET", "/v1/attempts/current", key)["attempt"])
        self.assertIn("reply_text", self.say(key, "Explain the mole"))

    def test_exam_ends_when_time_runs_out(self):
        token, rid, key, paper = self.exam()
        q = paper["questions"][0]["id"]
        later = roles.now() + 15 * 60 + 16
        with patch.object(roles, "now", return_value=later):
            self.assertTrue(self.call("PUT", f"/v1/attempts/{paper['attempt_id']}/answers", key, answers={q: 0})["submitted"])
            self.assertEqual(self.call("GET", f"/v1/roles/{rid}/results", token)["results"][0]["result"]["skipped"], 15)

    def test_practice_explains_each_answer(self):
        token = self.owner(); _, key = self.at_work(token, self.role(token, "jee"))
        paper = self.call("POST", "/v1/exams/practice/start", key, 201, subject="Mathematics")
        self.assertEqual({q["subject"] for q in paper["questions"]}, {"Mathematics"})
        self.assertNotIn("answer", paper["questions"][0])
        seen = self.call("POST", f"/v1/attempts/{paper['attempt_id']}/check", key, question_id=paper["questions"][0]["id"], choice=0)
        self.assertTrue(seen["explanation"])
        self.assertEqual(self.call("GET", "/v1/attempts/current", key)["attempt"], None)

    def test_own_questions_replace_the_samples(self):
        token = self.owner(); rid = self.role(token, "neet"); _, key = self.at_work(token, rid)
        mine = [{"subject": "Physics", "text": "Mine?", "options": ["a", "b"], "answer": 1, "explanation": ""}]
        self.call("PUT", f"/v1/roles/{rid}/questions", token, 422, questions=[{**mine[0], "answer": 4}])
        self.assertEqual(self.call("PUT", f"/v1/roles/{rid}/questions", token, questions=mine)["count"], 1)
        self.assertEqual([q["text"] for q in self.call("POST", "/v1/exams/mock-test/start", key, 201, name="A", roll_number="1")["questions"]], ["Mine?"])

    def test_every_starting_point_makes_a_working_device(self):
        token = self.owner()
        for name in roles.TEMPLATES:
            did, key = self.at_work(token, self.role(token, name))
            self.assertTrue(self.call("GET", f"/v1/devices/{did}/config", key)["role"]["tasks"], name)

    def test_a_business_can_define_a_role_nobody_planned_for(self):
        token = self.owner("v@example.test", "Village Vet"); rid = self.role(token, "blank")
        role = {k: v for k, v in self.call("GET", f"/v1/roles/{rid}", token)["role"].items() if k not in ("id", "version")}
        role.update(name="Animal clinic", greeting="Who is your animal?", accent="rose", tasks=[{"id": "animal", "kind": "form", "title": "Register an animal", "fields": [
            {"key": "kind", "label": "Which animal?", "type": "choice", "choices": ["Cow", "Goat"]}, {"key": "weight", "label": "Weight in kg", "type": "number", "required": False}]}])
        self.call("PUT", f"/v1/roles/{rid}", token, 204, **role)
        _, key = self.at_work(token, rid)
        draft = self.call("POST", "/v1/forms/animal/preview", key, 201, values={"kind": "goat", "weight": "1,250.5"})
        self.assertEqual([v["value"] for v in draft["values"]], ["Goat", "1250.5"])

    def test_sample_answer_keys_are_well_formed(self):
        for name in ("neet", "jee"):
            for q in roles.TEMPLATES[name]["role"]["questions"]:
                roles.Question(**q)
                self.assertEqual(len(set(q["options"])), 4)

for name in [n for n in dir(Base) if n.startswith("test_")]:
    setattr(RoleTests, name, None)  # already covered by tests.test_companion
del Base

if __name__ == "__main__":
    unittest.main()
