"""Live voice against a stand-in that speaks the speech service's published protocol."""
import asyncio
import base64
import json
import threading
import time
import unittest
from unittest.mock import patch
import uvicorn
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from starlette.websockets import WebSocketDisconnect as Closed
from services.companion import voice
from tests.test_companion import CompanionTests as Base

SOUND = b"\x01\x00" * 1600  # 100 ms

class StandIn:
    """Each entry in `script` is played when that many chunks of sound have arrived."""
    def __init__(self):
        self.app, self.script, self.said, self.asked, self.heard, self.slow, self.fail = FastAPI(), {}, [], {}, b"", False, False

        @self.app.websocket("/speech-to-text-realtime/ws")
        async def listen(socket: WebSocket):
            self.asked = {**socket.query_params, "key": socket.headers.get("api-subscription-key")}
            await socket.accept()
            await socket.send_json({"event": "session.begin"})
            chunks = 0
            try:
                while True:
                    message = await socket.receive_json()
                    self.heard += base64.b64decode(message["audio"])
                    chunks += 1
                    for event in self.script.get(chunks, []):
                        await socket.send_json(event)
            except WebSocketDisconnect:
                pass

        @self.app.post("/text-to-speech/stream")
        async def talk(request: Request):
            self.said.append(await request.json())
            async def sound():
                yield b"\x05"  # an odd first piece, so samples would be split without care
                yield b"\x00" * 2401
                for _ in range(100 if self.slow else 1):
                    await asyncio.sleep(0.02)
                    yield b"\x07\x00" * 1200
            return StreamingResponse(sound(), 500 if self.fail else 200, media_type="audio/pcm")

    def start(self):
        self.server = uvicorn.Server(uvicorn.Config(self.app, port=0, host="127.0.0.1", log_level="error", lifespan="off"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.01)
        return self.server.servers[0].sockets[0].getsockname()[1]

    def stop(self):
        self.server.should_exit = self.server.force_exit = True
        self.thread.join(5)

def says(text, end=True):
    return [{"event": "vad.speech_start"}, {"event": "transcript.partial", "text": text[:5]}, {"event": "vad.speech_end"}, *([{"event": "transcript.final", "text": text}] if end else [])]

class VoiceTests(Base):
    def setUp(self):
        super().setUp()
        self.service = StandIn()
        port = self.service.start()
        self.addCleanup(self.service.stop)
        env = patch.dict("os.environ", {"AADHI_SPEECH_API_KEY": "test-key", "AADHI_SPEECH_URL": f"http://127.0.0.1:{port}"})
        env.start()
        self.addCleanup(env.stop)

    def desk(self, template="reception"):
        self.owner = self.join("o@example.test", "Demo Hospital")
        self.role = self.call("POST", "/v1/roles", self.owner, 201, template=template)["id"]
        code = self.call("POST", "/v1/devices/pairings", self.owner, 201, role_id=self.role)["provisioning_token"]
        made = self.call("POST", "/v1/devices/register", expect=201, provisioning_token=code, model="bench", app_version="1")
        self.device = made["device_id"]
        return made["device_token"]

    def ring(self, key):
        return self.http.websocket_connect("/v1/voice", headers={"Authorization": f"Bearer {key}"})

    def until(self, call, kind):
        """Collect messages up to and including one kind; sound is joined together."""
        got, sound = [], b""
        while True:
            m = call.receive()
            if m["type"] == "websocket.close":
                self.fail(f"closed while waiting for {kind}: {got}")
            if m.get("bytes"):
                sound += m["bytes"]
                continue
            body = json.loads(m["text"])
            got.append(body)
            if body["type"] == kind:
                return got, sound

    def begin(self, call, mode="talk"):
        call.send_json({"type": "start", "mode": mode})
        return self.until(call, "ready")[0][-1]

    def test_a_question_is_heard_answered_and_spoken(self):
        key = self.desk()
        self.assertTrue(self.call("GET", "/v1/devices/me/config", key)["voice"])
        self.service.script = {2: says("What are the visiting hours?")}
        with self.ring(key) as call:
            self.assertEqual(self.begin(call)["audio"], {"encoding": "pcm_s16le", "sample_rate": 24000, "channels": 1})
            call.send_bytes(SOUND); call.send_bytes(SOUND)
            got, sound = self.until(call, "done")
        self.assertEqual([m["type"] for m in got], ["partial", "final", "reply", "done"])
        self.assertIn("11 am", got[2]["text"])
        self.assertEqual(got[2]["sources"], [{"title": "Sample visitor guide"}])
        self.assertEqual(self.service.said[0]["text"], got[2]["text"])
        self.assertEqual(sound[:2] + sound[-2:], b"\x05\x00\x07\x00")
        self.assertEqual(self.service.heard, SOUND * 2)
        self.assertEqual((self.service.asked["key"], self.service.asked["language_code"], self.service.asked["sample_rate"]), ("test-key", "en-IN", "16000"))

    def test_the_person_can_choose_the_spoken_language(self):
        key = self.desk()
        self.service.script = {2: says("மருந்தகம் எங்கே உள்ளது?")}
        with self.ring(key) as call:
            call.send_json({"type": "start", "mode": "talk", "language": "ta-IN"})
            self.until(call, "ready")
            call.send_bytes(SOUND); call.send_bytes(SOUND)
            got, _ = self.until(call, "done")
        self.assertEqual((self.service.asked["language_code"], got[2]["language"]), ("ta-IN", "ta-IN"))
        with self.ring(key) as call:
            call.send_json({"type": "start", "mode": "listen", "language": "bn-IN"})  # not offered by this desk
            self.until(call, "ready")
        self.assertEqual(self.service.asked["language_code"], "en-IN")

    def test_talking_over_the_reply_stops_it_and_the_next_question_is_answered(self):
        self.service.slow = True
        key = self.desk()
        self.service.script = {1: says("What are the visiting hours?"), 2: says("Chest pain")}
        with self.ring(key) as call:
            self.begin(call)
            call.send_bytes(SOUND)
            self.until(call, "reply")
            while not call.receive().get("bytes"):
                pass
            call.send_bytes(SOUND)
            got, _ = self.until(call, "reply")
            self.assertEqual([m["type"] for m in got], ["stop", "partial", "final", "reply"])
            self.assertIn("112", got[-1]["text"])
            call.send_json({"type": "interrupt"})

    def test_a_form_gets_words_but_no_reply_and_can_speak_its_questions(self):
        key = self.desk()
        self.service.script = {1: says("Meena Test")}
        with self.ring(key) as call:
            self.begin(call, "listen")
            call.send_json({"type": "say", "text": "Patient's full name"})
            got, sound = self.until(call, "done")
            self.assertTrue(sound)
            call.send_bytes(SOUND)
            self.assertEqual(self.until(call, "final")[0][-1]["text"], "Meena Test")
            call.send_json({"type": "say", "text": "Mobile number"})
            self.assertEqual([m["type"] for m in self.until(call, "done")[0]], ["done"])
        self.assertEqual([s["text"] for s in self.service.said], ["Patient's full name", "Mobile number"])

    def refused(self, key, code, mode="talk"):
        with self.ring(key) as call:
            call.send_json({"type": "start", "mode": mode})
            self.assertEqual(self.until(call, "error")[0][-1]["code"], code)
            with self.assertRaises(Closed):
                call.receive_json()

    def test_only_a_connected_device_can_use_it(self):
        key = self.desk()
        for token in ("wrong", self.owner):
            with self.assertRaises(Closed), self.ring(token):
                pass
        with self.assertRaises(Closed), self.http.websocket_connect("/v1/voice"):
            pass
        self.call("PATCH", f"/v1/devices/{self.device}", self.owner, 204, camera_enabled=False, mic_enabled=False)
        self.refused(key, "microphone")
        self.assertEqual(self.service.asked, {})  # nothing reached the paid service

    def test_no_voice_during_an_exam_or_without_a_key(self):
        key = self.desk("neet")
        with patch.dict("os.environ", {"AADHI_SPEECH_API_KEY": ""}):
            self.assertFalse(self.call("GET", "/v1/devices/me/config", key)["voice"])
            self.refused(key, "unavailable")
        self.call("POST", "/v1/exams/mock-test/start", key, 201, name="Asha", roll_number="1")
        for mode in ("talk", "listen"):
            self.refused(key, "exam", mode)

    def test_daily_limit(self):
        key = self.desk()
        self.service.script = {1: says("What are the visiting hours?")}
        with patch.dict("os.environ", {"AADHI_VOICE_DAILY_LETTERS": "10"}), self.ring(key) as call:
            self.begin(call)
            call.send_bytes(SOUND)
            got, sound = self.until(call, "done")
            self.assertEqual((got[-2]["code"], sound, got[2]["type"]), ("limit", b"", "reply"))  # the answer is still shown
        with patch.dict("os.environ", {"AADHI_VOICE_DAILY_MINUTES": "0"}):
            self.refused(key, "limit")

    def test_sound_used_is_counted(self):
        key = self.desk()
        self.service.script = {20: says("Hello there", end=True)}
        with self.ring(key) as call:
            self.begin(call, "listen")
            for _ in range(20):
                call.send_bytes(SOUND)
            self.until(call, "final")
        with voice.connection() as db:
            self.assertEqual(db.execute("SELECT seconds FROM companion_voice_usage").fetchone()["seconds"], 2)

    def test_bad_or_too_much_sound_ends_the_call(self):
        key = self.desk()
        for bad in ([b"\x00" * 3], [b"\x00" * 16002], [b"\x00" * 16000] * 14):
            with self.ring(key) as call:
                self.begin(call)
                for chunk in bad:
                    call.send_bytes(chunk)
                self.assertEqual(self.until(call, "error")[0][-1]["code"], "audio")

    def test_quiet_calls_end_and_a_disconnected_device_is_cut_off(self):
        key = self.desk()
        with patch.object(voice, "QUIET_SECONDS", 0.5), self.ring(key) as call:
            self.begin(call)
            self.until(call, "idle")
        self.service.script = {1: says("What are the visiting hours?")}
        with self.ring(key) as call:
            self.begin(call)
            self.call("DELETE", f"/v1/devices/{self.device}", self.owner, 204)
            call.send_bytes(SOUND)
            got, sound = self.until(call, "done")
            self.assertEqual((got[-2]["type"], got[-2]["code"], sound), ("error", "signin", b""))

    def test_speech_failure_still_shows_the_answer(self):
        self.service.fail = True
        key = self.desk()
        self.service.script = {1: says("What are the visiting hours?")}
        with self.ring(key) as call:
            self.begin(call)
            call.send_bytes(SOUND)
            got, _ = self.until(call, "done")
        self.assertEqual([m["type"] for m in got], ["partial", "final", "reply", "error", "done"])
        self.assertNotIn("test-key", str(got))

    def test_a_second_call_replaces_the_first(self):
        key = self.desk()
        with self.ring(key) as first:
            self.begin(first)
            with self.ring(key) as second:
                self.begin(second)
                with self.assertRaises(Closed) as end:
                    first.receive_json()
                self.assertEqual(end.exception.code, 4409)

def load_tests(loader, tests, pattern):
    """Only the tests written here; the shared ones run in their own module."""
    return unittest.TestSuite(VoiceTests(n) for n in vars(VoiceTests) if n.startswith("test_"))

if __name__ == "__main__":
    unittest.main()
