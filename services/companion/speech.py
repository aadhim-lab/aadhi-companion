"""The speech service: turns audio into text and text into audio.

The key and address come only from the server's own settings. Devices never see them.
Only Sarvam is supported today. Another service needs the same two functions.
"""
from contextlib import asynccontextmanager
from urllib.parse import urlencode, urlsplit
import base64
import json
import os
import httpx
from websockets.asyncio.client import connect

HEARD_RATE, SPOKEN_RATE = 16000, 24000  # samples a second, mono, 16-bit

class SpeechError(Exception):
    pass

def enabled():
    return bool(os.environ.get("AADHI_SPEECH_API_KEY"))

def _address():
    base = os.environ.get("AADHI_SPEECH_URL", "https://api.sarvam.ai").rstrip("/")
    url = urlsplit(base)
    local = url.hostname in ("127.0.0.1", "localhost")
    if not url.hostname or url.username or url.query or url.fragment or url.scheme != "https" and not (local and url.scheme == "http"):
        raise SpeechError("Invalid speech address")
    return base

def _key():
    return {"api-subscription-key": os.environ["AADHI_SPEECH_API_KEY"]}

class Ears:
    def __init__(self, socket):
        self.socket = socket

    async def hear(self, audio):
        await self.socket.send(json.dumps({"event": "audio_input", "audio": base64.b64encode(audio).decode()}))

    async def events(self):
        """Yield (kind, text): started, stopped, partial or final."""
        names = {"vad.speech_start": "started", "vad.speech_end": "stopped", "transcript.partial": "partial", "transcript.final": "final"}
        async for raw in self.socket:
            event = json.loads(raw)
            if event.get("event") == "error" and event.get("is_fatal"):
                raise SpeechError(str(event.get("code")))
            if event.get("event") in names:
                yield names[event["event"]], (event.get("text") or "").strip()
        raise SpeechError("closed")

@asynccontextmanager
async def ears(language):
    query = urlencode({"language_code": language, "model": "saaras:v4", "encoding": "linear16", "sample_rate": HEARD_RATE,
                       "endpointing": "vad", "silence_duration_ms": os.environ.get("AADHI_SPEECH_PAUSE_MS", "800")})
    async with connect(f"{_address().replace('http', 'ws', 1)}/speech-to-text-realtime/ws?{query}", additional_headers=_key(), open_timeout=10, close_timeout=2) as socket:
        yield Ears(socket)

async def voice(text, language):
    """Yield raw audio while it is still being made."""
    body = {"text": text, "language_code": language, "model": os.environ.get("AADHI_SPEECH_VOICE_MODEL", "bulbul:v3"),
            "speech_sample_rate": SPOKEN_RATE, "output_audio_codec": "linear16"}
    if os.environ.get("AADHI_SPEECH_VOICE"):
        body["speaker"] = os.environ["AADHI_SPEECH_VOICE"]
    async with httpx.AsyncClient(timeout=httpx.Timeout(20, connect=10)) as http:
        async with http.stream("POST", _address() + "/text-to-speech/stream", json=body, headers=_key()) as answer:
            if answer.status_code != 200:
                raise SpeechError(f"voice {answer.status_code}")
            half = b""
            async for chunk in answer.aiter_bytes():
                chunk = half + chunk
                whole = len(chunk) - len(chunk) % 2  # never split a sample
                half = chunk[whole:]
                if whole:
                    yield chunk[:whole]
