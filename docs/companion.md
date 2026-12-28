# Aadhi Companion

A separate product that gives a person Aadhi as their companion across learning, health, work, shopping, travel, factory and banking help. It has its own app, address and sign-in tokens, and shares accounts, organisations, the database and the AI gateway with the AADHI platform.

| Part | Path |
|---|---|
| API | `services/companion/main.py` |
| Replies, safety rules, checks on AI output | `services/companion/brain.py` |
| Areas and sample content | `services/companion/domains.json` |
| Phone and web app | `apps/companion/` |
| Tests | `tests/test_companion.py` |

## Run it

```sh
python -m pip install -r requirements.txt httpx==0.28.1
AADHI_DB_PATH=data/aadhi.db uvicorn services.companion.main:app --port 8001
python -m unittest tests.test_companion
```

With Docker Compose it is served on `127.0.0.1:18081`. API reference: `/docs` on the running service.

Set `AADHI_ASSISTANT_ENABLED=1` and the existing `AADHI_AI_*` values to connect a model. Without one, Aadhi quotes approved content, sets reminders, remembers and prepares requests, in English only. Model calls count towards `AADHI_ASSISTANT_DAILY_LIMIT` (100 per organisation per day by default).

## Rules the server enforces

- Nothing is remembered or sent until the user confirms. An approval works once, for five minutes, on the device that asked.
- Crisis, emergency and secret-sharing messages get a fixed reply, never reach the model, and their words are not stored.
- AI output is untrusted. Unknown proposals, past reminder times and unlisted fields are dropped.
- Organisations are isolated. A shared device has no personal memory or reminders.
- Companion tokens cannot open the workspace. A lost device can be disconnected at once.
- Conversations are deleted after 30 days, the next time someone in that space starts a conversation.

## Aadhi device

The user creates a setup code under You. The device sends it to `POST /v1/devices/register` and receives its own token. Then it uses `/config`, `/heartbeat`, `/v1/sessions`, `/v1/sessions/{id}/turns`, `/v1/memories` and `/v1/actions/{id}/confirm`.

## Not done yet

- Reminders alert only while the app is open. Closed-app alerts need push notifications.
- Voice uses the browser's own speech service, which varies by browser and language.
- Requests go to the organisation's inbox in Aadhi, not to an outside hospital, school or shop system.
- No email verification, password reset, per-address rate limiting, billing or parental consent. All are needed before a public launch.
- The sample content is for demonstration and needs replacing with approved content.
