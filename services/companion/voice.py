"""Live voice for a device: it streams sound in, and gets words and a spoken reply back.

Every reply goes through the same turn as a typed question, so the limits of the
device's role, the safety replies and the approval rules are exactly the same.
"""
import asyncio
import json
import logging
import os
import time
from fastapi import HTTPException, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool
from . import roles, speech
from .store import connection, new_id, now

log = logging.getLogger(__name__)
QUIET_SECONDS, LONGEST_SECONDS, BIGGEST_CHUNK, SAY_LIMIT = 30, 600, 16000, 500
BYTES_A_SECOND = speech.HEARD_RATE * 2
_open = {}  # one live connection for each device

class Refused(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message

def cap(name, default):
    return int(os.environ.get(name, default))

def spend(tenant, seconds=0, letters=0):
    """Count use against the organisation's daily limit. Paid services must not run without one."""
    day = now() // 86400
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT OR IGNORE INTO companion_voice_usage VALUES (?,?,0,0)", (tenant, day))
        used = db.execute("SELECT seconds,letters FROM companion_voice_usage WHERE tenant_id=? AND day=?", (tenant, day)).fetchone()
        if used["seconds"] >= cap("AADHI_VOICE_DAILY_MINUTES", 120) * 60 or used["letters"] + letters > cap("AADHI_VOICE_DAILY_LETTERS", 50000):
            raise Refused("limit", "Voice has reached today's limit. Please use the screen.")
        db.execute("UPDATE companion_voice_usage SET seconds=seconds+?,letters=letters+? WHERE tenant_id=? AND day=?", (seconds, letters, tenant, day))

class Call:
    def __init__(self, socket, who, mode, language, again, answer):
        self.socket, self.who, self.mode, self.language, self.again, self.answer = socket, who, mode, language, again, answer
        self.sending, self.reply, self.talking = asyncio.Lock(), None, False
        self.silent = asyncio.Event()
        self.silent.set()
        self.begun = self.active = time.monotonic()
        self.heard = self.billed = 0

    async def send(self, kind, **body):
        async with self.sending:
            await self.socket.send_json({"type": kind, **body})

    async def interrupt(self):
        """Silence the reply. The device must also drop sound it has not played yet."""
        task, self.reply = self.reply, None
        if task and not task.done():
            task.cancel()
            await asyncio.wait([task])
        if self.talking:
            self.talking = False
            await self.send("stop")

    async def speak(self, text, language):
        await run_in_threadpool(spend, self.who["tenant_id"], 0, len(text))
        self.talking = True
        async for chunk in speech.voice(text, language):
            async with self.sending:
                await self.socket.send_bytes(chunk)
            self.active = time.monotonic()
        self.talking = False

    async def perform(self, text, language, question):
        """Answer a question, or say a given text."""
        try:
            if question:
                answer = await self.answer(text)
                await self.silent.wait()  # they may have started talking again while Aadhi was thinking
                await self.send("reply", text=answer["reply_text"], sources=answer["sources"], proposal=answer["proposal"], language=answer["language"], mode=answer["mode"])
                text, language = answer["reply_text"], answer["language"]
            await self.speak(text, language)
        except Refused as no:
            await self.send("error", code=no.code, message=no.message)
        except HTTPException as no:
            await self.send("error", code="refused", message=str(no.detail))
        except (speech.SpeechError, speech.httpx.HTTPError) as exc:
            log.warning("Voice unavailable: %s", type(exc).__name__)
            await self.send("error", code="voice", message="I can't speak right now. Please read the screen.")
        self.talking = False
        self.active = time.monotonic()
        await self.send("done")

    async def begin(self, text, language, question):
        await self.interrupt()
        self.reply = asyncio.create_task(self.perform(text, language, question))

    async def from_device(self, ears):
        while True:
            message = await self.socket.receive()
            if message["type"] == "websocket.disconnect":
                raise WebSocketDisconnect(message.get("code") or 1000)
            sound = message.get("bytes")
            if sound is not None:
                self.heard += len(sound)
                if len(sound) > BIGGEST_CHUNK or len(sound) % 2 or self.heard > (time.monotonic() - self.begun + 5) * BYTES_A_SECOND:
                    raise Refused("audio", "The sound arrived in the wrong form.")
                await ears.hear(sound)
                continue
            order = parse(message.get("text"))
            if order.get("type") == "interrupt":
                await self.interrupt()
            elif order.get("type") == "say" and isinstance(order.get("text"), str) and 0 < len(order["text"].strip()) <= SAY_LIMIT:
                self.active = time.monotonic()
                await self.begin(order["text"].strip(), self.language, False)
            else:
                raise Refused("message", "That message was not understood.")

    async def from_ears(self, ears):
        async for kind, text in ears.events():
            self.active = time.monotonic()
            if kind == "started":
                self.silent.clear()
                if self.talking:
                    await self.interrupt()
            elif kind == "stopped":
                self.silent.set()
            elif kind == "partial" and text:
                await self.send("partial", text=text)
            elif kind == "final":
                self.silent.set()
                if text:
                    await self.send("final", text=text)
                    if self.mode == "talk":
                        await self.begin(text[:2000], self.language, True)

    async def watch(self):
        """End calls that are quiet, long, over the limit, or from a device that was switched off."""
        checked = time.monotonic()
        while True:
            await asyncio.sleep(0.25)
            clock = time.monotonic()
            busy = self.reply and not self.reply.done()
            if clock - self.active > QUIET_SECONDS and not busy or clock - self.begun > LONGEST_SECONDS:
                await self.send("idle")
                return
            if clock - checked > 10:
                checked = clock
                await run_in_threadpool(self.again)
                await run_in_threadpool(self.bill)

    def bill(self):
        seconds = self.heard // BYTES_A_SECOND - self.billed
        self.billed += seconds
        spend(self.who["tenant_id"], seconds)

    async def run(self):
        async with speech.ears(self.language) as ears:
            await self.send("ready", audio={"encoding": "pcm_s16le", "sample_rate": speech.SPOKEN_RATE, "channels": 1})
            tasks = [asyncio.create_task(t) for t in (self.from_device(ears), self.from_ears(ears), self.watch())]
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
            finally:
                tasks += [self.reply] if self.reply else []
                for task in tasks:
                    task.cancel()
                try:
                    self.bill()  # not awaited: a cancelled call must still be counted
                except Refused:
                    pass
                await asyncio.gather(*tasks, return_exceptions=True)

def parse(raw):
    try:
        order = json.loads(raw or "")
    except ValueError:
        order = None
    return order if isinstance(order, dict) else {}

def build(app, find, running, limit, language_of, new_session, turn):
    @app.websocket("/v1/voice")
    async def live(socket: WebSocket):
        scheme, _, token = socket.headers.get("authorization", "").partition(" ")

        def look(wanted=None):
            """Read the device again, so switching it off or taking the microphone away works at once."""
            with connection() as db:
                who = find(db, token)
                if not who or who["kind"] != "device":
                    raise Refused("signin", "Please connect this device again.")
                if not who["mic_enabled"]:
                    raise Refused("microphone", "The microphone is switched off for this device.")
                if roles.device_role(db, who) and roles.open_attempt(db, who, "exam"):
                    raise Refused("exam", "Finish the exam first.")
                return who, language_of(db, who, wanted=wanted)

        def prepare(mode, wanted):
            who, language = look(wanted)
            running(who)
            limit(("voice", who["id"]), 20, 60)
            spend(who["tenant_id"])
            session = new_session(language, who)["session_id"] if mode == "talk" else None
            return who, language, session

        if scheme.lower() != "bearer" or not token:
            await socket.close(4401)
            return
        try:
            await run_in_threadpool(look)
        except Refused as no:
            if no.code == "signin":
                await socket.close(4401)
                return
        await socket.accept()
        who = None
        try:
            if not speech.enabled():
                raise Refused("unavailable", "Natural voice is not connected yet.")
            start = parse(await asyncio.wait_for(socket.receive_text(), 10))
            if start.get("type") != "start" or start.get("mode", "talk") not in ("talk", "listen"):
                raise Refused("message", "Start the conversation first.")
            mode = start.get("mode", "talk")
            who, language, session = await run_in_threadpool(prepare, mode, start.get("language") if isinstance(start.get("language"), str) else None)
            earlier, _open[who["id"]] = _open.get(who["id"]), socket
            if earlier:
                try:
                    await earlier.close(4409)
                except RuntimeError:
                    pass  # it was already closing

            def reply(text):
                fresh, _ = look()
                return turn(session, text, language, new_id(), fresh)

            await Call(socket, who, mode, language, look, lambda text: asyncio.to_thread(reply, text)).run()
            await socket.close(1000)
        except (WebSocketDisconnect, asyncio.CancelledError):
            pass
        except Exception as exc:
            code, message = "voice", "I can't hear you right now. Please use the screen."
            if isinstance(exc, Refused):
                code, message = exc.code, exc.message
            elif isinstance(exc, HTTPException):
                code, message = "refused", str(exc.detail)
            else:
                log.warning("Voice ended: %s", type(exc).__name__)
            try:
                await socket.send_json({"type": "error", "code": code, "message": message})
                await socket.close(4401 if code == "signin" else 1000)
            except (RuntimeError, WebSocketDisconnect):
                pass  # the device has already gone
        finally:
            if who and _open.get(who["id"]) is socket:
                del _open[who["id"]]
