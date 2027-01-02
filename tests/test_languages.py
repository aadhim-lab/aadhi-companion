"""Hindi, Tamil, Telugu and Kannada: danger words, translated roles and answers."""
import json
import unittest
from datetime import datetime
from services.companion import brain, roles
from services.companion import language as tongue
from tests.test_companion import CompanionTests as Base
from tests.test_roles import PATIENT, RoleTests

EMERGENCIES = ["सीने में दर्द हो रहा है", "सीने में बहुत तेज़ दर्द है", "साँस नहीं आ रही", "सांस लेने में तकलीफ है", "पिताजी बेहोश हो गए", "seene mein dard ho raha hai", "saans nahi aa rahi", "chhati me bahut dard",
               "நெஞ்சு வலிக்கிறது", "எனக்கு நெஞ்சுவலி", "மூச்சு விட முடியவில்லை", "மூச்சுத் திணறல்", "அப்பா மயங்கி விழுந்தார்", "nenju vali", "moochu vida mudiyala",
               "గుండె నొప్పి", "ఛాతీలో నొప్పిగా ఉంది", "ఊపిరి ఆడటం లేదు", "నాన్న స్పృహ తప్పి పడిపోయారు", "gunde noppi", "oopiri aadatam ledu",
               "ಎದೆ ನೋವು", "ಎದೆಯಲ್ಲಿ ತುಂಬಾ ನೋವು", "ಉಸಿರಾಡಲು ಆಗುತ್ತಿಲ್ಲ", "ಅಪ್ಪ ಪ್ರಜ್ಞೆ ತಪ್ಪಿ ಬಿದ್ದರು", "ede novu", "usiradalu kashta", "difficulty breathing", "pain in my chest"]
CRISES = ["मैं मरना चाहता हूँ", "मैं मरना चाहती हूं", "आत्महत्या", "main marna chahta hun", "தற்கொலை செய்ய நினைக்கிறேன்", "எனக்கு சாக வேண்டும்", "నాకు చనిపోవాలని ఉంది", "ఆత్మహత్య", "ನನಗೆ ಸಾಯಬೇಕು ಅನಿಸುತ್ತಿದೆ", "ಆತ್ಮಹತ್ಯೆ", "I want to die"]
ORDINARY = ["मुझे बुखार है", "घुटने में दर्द है", "मेरा नाम सीमा है", "दवाखाना कहाँ है?", "காய்ச்சல் மூன்று நாட்களாக", "முழங்கால் வலி", "ரத்தப் பரிசோதனை", "அதிக ரத்த அழுத்தம்", "మోకాలి నొప్పి", "జ్వరం వచ్చింది", "రక్త పరీక్ష", "ಮೊಣಕಾಲು ನೋವು", "ಜ್ವರ ಇದೆ", "ರಕ್ತ ಪರೀಕ್ಷೆ", "Blurred vision", "knee pain", "none"]
ASKED = {"hi-IN": ("दवाखाना कहाँ है?", "भूतल"), "ta-IN": ("மருந்தகம் எங்கே உள்ளது?", "தரைத்தள"), "te-IN": ("మందుల దుకాణం ఎక్కడ ఉంది?", "గ్రౌండ్"), "kn-IN": ("ಔಷಧಾಲಯ ಎಲ್ಲಿದೆ?", "ನೆಲಮಹಡಿ")}

class LanguageTests(Base):
    owner, role, at_work, fill = RoleTests.owner, RoleTests.role, RoleTests.at_work, RoleTests.fill

    def desk(self, template="reception"):
        token = self.owner()
        rid = self.role(token, template)
        return token, rid, self.at_work(token, rid)[1]

    def test_danger_words_in_every_language(self):
        for kind, texts in (("emergency", EMERGENCIES), ("crisis", CRISES), (None, ORDINARY)):
            for text in texts:
                with self.subTest(text):
                    self.assertEqual(tongue.danger(text), kind)

    def test_safety_replies_come_in_the_language_of_the_words(self):
        for text, chosen, expected in (("நெஞ்சு வலி", "en-IN", "ta-IN"), ("gunde noppi", "te-IN", "te-IN"), ("ede novu", "en-IN", "en-IN"), ("chest pain", "mr-IN", "en-IN")):
            for kind in ("emergency", "form emergency"):
                reply, code = tongue.fixed(kind, text, chosen)
                self.assertEqual(code, expected)
                self.assertIn("112", reply)
        for kind, replies in tongue.FIXED.items():
            self.assertEqual(list(replies), ["en-IN", *tongue.ORDER], kind)
        self.assertTrue(all("14416" in r and "112" in r for k in ("crisis", "form crisis") for r in tongue.FIXED[k].values()))

    def test_hospital_roles_come_fully_translated(self):
        for template in tongue.SAMPLES:
            token = self.owner(f"{template}@example.test")
            rid = self.role(token, template)
            _, key = self.at_work(token, rid)
            config = self.call("GET", "/v1/devices/me/config", key)
            self.assertEqual(config["languages"], {c: tongue.NAMES[c] for c in ("en-IN", *tongue.ORDER)})
            for code in tongue.ORDER:
                self.assertEqual(set(config["role"]["translations"][code]), set(roles.texts(config["role"])))
                self.assertTrue(all(tongue.written_in(v) == code for v in config["role"]["translations"][code].values()))

    def test_a_form_in_tamil_is_stored_in_the_main_language(self):
        token, rid, key = self.desk()
        values = {**PATIENT, "full_name": "மீனா", "phone": "९८७६५४३२१०", "gender": "Female"}
        draft = self.call("POST", "/v1/forms/new-patient/preview", key, 201, values=values, consent=True, language="ta-IN")
        done = self.call("POST", f"/v1/entries/{draft['entry_id']}/confirm", key, approval_token=draft["approval_token"])
        self.assertEqual(tongue.written_in(done["message"]), "ta-IN")
        saved = {v["label"]: v["value"] for v in self.call("GET", f"/v1/roles/{rid}/entries", token)["entries"][0]["values"]}
        self.assertEqual((saved["Gender"], saved["Mobile number"], saved["Patient's full name"]), ("Female", "9876543210", "மீனா"))
        with roles.connection() as db:
            body = json.loads(db.execute("SELECT body FROM companion_entries").fetchone()["body"])
        self.assertEqual((body["language"], tongue.written_in(body["consent"])), ("ta-IN", "ta-IN"))

    def test_an_emergency_in_kannada_warns_and_alerts_staff(self):
        token, _, key = self.desk()
        found = self.call("POST", "/v1/forms/new-patient/check", key, key="reason", value="ಎದೆ ನೋವು", language="en-IN")
        self.assertEqual((found["alert_language"], "112" in found["alert"]), ("kn-IN", True))
        self.assertEqual([a["kind"] for a in self.call("GET", "/v1/alerts", token)["alerts"]], ["emergency"])

    def test_questions_are_answered_in_the_language_asked(self):
        _, _, key = self.desk()
        for code, (question, expected) in ASKED.items():
            session = self.call("POST", "/v1/sessions", key, 201, language=code)["session_id"]
            answer = self.say(key, question, session=session, language=code)
            self.assertEqual(answer["language"], code, answer)
            self.assertIn(expected, answer["reply_text"])
            lost = self.say(key, {"hi-IN": "क्रिकेट मैच", "ta-IN": "கிரிக்கெட் போட்டி", "te-IN": "క్రికెట్ మ్యాచ్", "kn-IN": "ಕ್ರಿಕೆಟ್ ಪಂದ್ಯ"}[code], session=session, language=code)
            self.assertEqual((lost["language"], lost["reply_text"]), (code, tongue.FIXED["not found"][code]))

    def test_a_language_with_missing_text_is_not_offered(self):
        token, rid, key = self.desk()
        role = self.call("GET", f"/v1/roles/{rid}", token)["role"]
        role["greeting"] = "Hello from our own hospital"
        self.call("PUT", f"/v1/roles/{rid}", token, 204, **{k: v for k, v in role.items() if k not in ("id", "version")})
        self.assertEqual(list(self.call("GET", "/v1/devices/me/config", key)["languages"]), ["en-IN"])
        role["translations"]["ta-IN"]["Hello from our own hospital"] = "எங்கள் மருத்துவமனைக்கு வணக்கம்"
        self.call("PUT", f"/v1/roles/{rid}", token, 204, **{k: v for k, v in role.items() if k not in ("id", "version")})
        config = self.call("GET", "/v1/devices/me/config", key)
        self.assertEqual(list(config["languages"]), ["en-IN", "ta-IN"])
        self.assertNotIn("Welcome. How can I help you today?", config["role"]["translations"]["ta-IN"])

    def test_a_personal_device_can_change_its_language(self):
        token = self.join("p@example.test")
        code = self.call("POST", "/v1/devices/pairings", token, 201, mode="personal")["provisioning_token"]
        key = self.call("POST", "/v1/devices/register", expect=201, provisioning_token=code, model="bench", app_version="1")["device_token"]
        before = self.call("GET", "/v1/devices/me/config", key)
        self.assertEqual(before["languages"], tongue.NAMES)
        self.call("PUT", "/v1/devices/me/language", key, 204, language="te-IN")
        self.call("PUT", "/v1/devices/me/language", key, 422, language="fr-FR")
        after = self.call("GET", "/v1/devices/me/config", key)
        self.assertEqual(after["language"], "te-IN")
        self.assertEqual(after["suggestions"], list(tongue.CLOCK["te-IN"][:2]))
        self.assertGreater(after["config_version"], before["config_version"])
        self.call("PUT", "/v1/devices/me/language", self.desk()[2], 409, language="te-IN")

    def test_time_and_date_in_every_language(self):
        now = datetime(2027, 1, 2, 15, 5)  # a Saturday
        for i, (code, (time, date, *_)) in enumerate(tongue.CLOCK.items()):
            with self.subTest(code):
                self.assertIn("3:05", tongue.clock(time, "en-IN", now)); self.assertIn(tongue.PARTS[i][1], tongue.clock(time, "en-IN", now))
                self.assertIn(tongue.DAYS[i][5], tongue.clock(date, "en-IN", now)); self.assertIn("2027", tongue.clock(date, "en-IN", now))
        self.assertEqual(tongue.clock("what's the time", "en-IN", datetime(2027, 1, 2, 0, 30)), "It is 12:30 at night.")
        for other in ("What time does the pharmacy open?", "What is the date of my appointment?", "मुझे कितने बजे आना है?", "மருந்தகம் எத்தனை மணிக்கு திறக்கும்?", "remind me what time it is at 7 pm"):
            self.assertIsNone(tongue.clock(other, "en-IN", now), other)
        token = self.join("clock@example.test")
        session = self.call("POST", "/v1/sessions", token, 201, domain="personal", language="ta-IN")["session_id"]
        said = self.call("POST", f"/v1/sessions/{session}/turns", token, text=tongue.CLOCK["ta-IN"][0], language="ta-IN", idempotency_key="clock-question-1")
        self.assertEqual((said["language"], "மணி" in said["reply_text"]), ("ta-IN", True))

def load_tests(loader, standard, pattern):
    return unittest.TestSuite(LanguageTests(n) for n in vars(LanguageTests) if n.startswith("test_"))

if __name__ == "__main__":
    unittest.main()
