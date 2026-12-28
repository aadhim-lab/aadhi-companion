# Aadhi Companion

One Aadhi device does one job for one business. The business chooses the job (its *role*) on the setup screens, without code. The same service also runs the personal companion app for phone and web.

| Part | Path |
|---|---|
| API | `services/companion/main.py` |
| Roles: forms, exams, records, limits | `services/companion/roles.py` |
| Starting roles | `services/companion/templates.json` |
| Live voice for devices | `services/companion/voice.py`, `speech.py` |
| Replies and safety rules | `services/companion/brain.py` |
| Companion app and setup screens | `apps/companion/` (`app.js`, `roles.js`) |
| Screen shown on a device | `apps/companion/device.html`, `device.js` |
| Accounts, storage and AI gateway, copied from aadhi-platform | `services/core/` |

## Try the hospital

1. Start the service, open it, and choose **Set up for an organisation**.
2. Open **Devices** and pick **Hospital reception**, then its **Devices** tab and **Open device screen**.
3. Register a made-up patient and note the reference number.
4. Do the same for **Doctor's cabin** and **Hospital pharmacy**, using that number.
5. See the details under **Records**.

## Run it

```sh
python -m pip install -r requirements.txt
AADHI_DB_PATH=data/aadhi.db uvicorn services.companion.main:app --port 8001
python -m unittest tests.test_companion tests.test_roles tests.test_voice
```

API reference: `/docs` on the running service.

Set `AADHI_ASSISTANT_ENABLED=1` and the existing `AADHI_AI_*` values to connect a model. Without one, Aadhi quotes approved content, sets reminders, remembers and prepares requests, in English only. Model calls count towards `AADHI_ASSISTANT_DAILY_LIMIT` (100 per organisation per day by default).

## Natural voice

Set these on the server only. Never put a key in the app or in this repository.

| Setting | Meaning |
|---|---|
| `AADHI_SPEECH_API_KEY` | [Sarvam](https://docs.sarvam.ai) key. Voice is off without it |
| `AADHI_SPEECH_VOICE` | Speaker name. The service chooses one if this is empty |
| `AADHI_VOICE_DAILY_MINUTES`, `AADHI_VOICE_DAILY_LETTERS` | Daily limit for each organisation, 120 minutes heard and 50,000 letters spoken by default |

The same account can write the replies: `AADHI_ASSISTANT_ENABLED=1`, `AADHI_AI_PROVIDER=openai`, `AADHI_AI_BASE_URL=https://api.sarvam.ai/v1`, `AADHI_AI_MODEL=sarvam-105b-conversations` and `AADHI_AI_API_KEY`.

A device connects to the WebSocket `/v1/voice` with `Authorization: Bearer <device token>`.

| Device sends | Meaning |
|---|---|
| `{"type":"start","mode":"talk"}` | First message. Use `"listen"` during a form, to get words without a reply |
| binary | Raw mono 16-bit sound at 16,000 Hz, about 100 ms at a time, at most 16,000 bytes |
| `{"type":"say","text":"..."}` | Speak this text, up to 500 letters |
| `{"type":"interrupt"}` | Stop speaking |

| Server sends | Meaning |
|---|---|
| `ready` | Start sending sound. `audio` describes the sound that comes back |
| `partial`, `final` | The words heard, in `text` |
| `reply` | `text`, `sources`, `proposal`, `language`, `mode` |
| binary | The spoken reply, raw mono 16-bit at 24,000 Hz |
| `stop` | The person started talking. Drop any sound not played yet |
| `done` | This reply is finished. Keep listening for a follow-up |
| `idle` | Nothing was said for 30 seconds, or the call reached 10 minutes. The connection closes |
| `error` | `code` and `message`. Codes: `unavailable`, `signin`, `microphone`, `exam`, `limit`, `refused`, `voice`, `audio`, `message` |

Close code 4401 means the device must be connected again (HTTP 403 if refused before the connection opens). 4409 means the same device opened a newer connection.

## Rules the server enforces

- Nothing is remembered or sent until the user confirms. An approval works once, for five minutes, on the device that asked.
- Crisis, emergency and secret-sharing messages get a fixed reply, never reach the model, and their words are not stored.
- AI output is untrusted. Unknown proposals, past reminder times and unlisted fields are dropped.
- Organisations are isolated. A shared device has no personal memory or reminders.
- Companion tokens cannot open the workspace. A lost device can be disconnected at once.
- Conversations are deleted after 30 days, the next time someone in that space starts a conversation.

## What a role can contain

- **Collect details:** questions with typed answers (text, list, mobile number, date, number, or a reference number from another device), permission text and a closing message.
- **Answer questions:** only from the text under Content.
- **Practice and timed exams:** from a question bank uploaded as CSV. Answers stay on the server until the exam ends, and Aadhi gives no help during it.

A device with a role gets no personal memory or reminders. Its screen clears after a set time. Records are deleted after the number of days the business sets, when the role is next used or its records are opened.

## Aadhi device

The user creates a setup code under You. The device sends it to `POST /v1/devices/register` and receives its own token. Then it uses `/config`, `/heartbeat`, `/v1/sessions`, `/v1/sessions/{id}/turns`, `/v1/memories` and `/v1/actions/{id}/confirm`.

## Not done yet

- Reminders alert only while the app is open. Closed-app alerts need push notifications.
- Voice uses the browser's own speech service, which varies by browser and language.
- Requests go to the organisation's inbox in Aadhi, not to an outside hospital, school or shop system.
- No email verification, password reset, per-address rate limiting, billing or parental consent. All are needed before a public launch.
- Records stay in Aadhi. There is no connection to a hospital system yet, and staff are not alerted; urgent entries are only marked under Records.
- Live voice is tested only against a stand-in for the speech service, not with a real account, real speech or measured delays.
- With natural voice, the sound goes to the speech service. Tell people so in the consent text, and check the service's data terms before using it with patients.
- The fixed emergency and crisis replies recognise English phrases only.
- Fixed buttons on the device are in English.
- The sample content is for demonstration and needs replacing with approved content.
