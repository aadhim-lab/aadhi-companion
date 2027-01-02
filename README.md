# Aadhi Companion

One Aadhi device does one job for one business. The business chooses the job (its *role*) on the setup screens, without code. The same service also runs the personal companion app for phone and web.

| Part | Path |
|---|---|
| API | `services/companion/main.py` |
| Roles: forms, exams, records, limits | `services/companion/roles.py` |
| Starting roles | `services/companion/templates.json` |
| Live voice for devices | `services/companion/voice.py`, `speech.py` |
| Replies and safety rules | `services/companion/brain.py` |
| Staff access and emergency alerts | `services/companion/staff.py`, `apps/companion/records.js` |
| Link to a hospital's system, the doctor's brief and answers | `services/companion/hospital.py`, `compounder.py`, `services/practice_hospital/` |
| The demo hospital | `services/companion/demo.py` |
| The organisation's AI key | `services/companion/ai.py` |
| A patient's visit across desks | `services/companion/visits.py`, `apps/companion/visits.js` |
| App updates for devices | `services/companion/updates.py` |
| Companion app and setup screens | `apps/companion/` (`app.js`, `roles.js`) |
| Android app for the device | `device-android/` |
| Screen shown on a device | `apps/companion/device.html`, `device.js` |
| Accounts, storage and AI gateway, copied from aadhi-platform | `services/core/` |

## Try the hospital

On a test site, sign up and tap **Open the demo hospital**. It makes a hospital of its own with three desks, the practice hospital connected, you as the doctor and two patients waiting. Switch between **Doctor**, **Reception** and **Pharmacy** at the top of **Visits**.

To set one up by hand:

1. Start the service, open it, and choose **Set up for an organisation**.
2. Open **Devices** and pick **Hospital reception**, then its **Devices** tab and **Open device screen**.
3. Register a made-up patient and note the reference number.
4. Do the same for **Doctor's cabin** and **Hospital pharmacy**, using that number.
5. See the details under **Records**.
6. Reload, then add a doctor under **Organisation** (it can be you). That person opens **Visits** and taps **Go on duty**. The next patient who registers goes to them.

## Run it

```sh
python -m pip install -r requirements.txt
AADHI_DB_PATH=data/aadhi.db uvicorn services.companion.main:app --port 8001
python -m unittest tests.test_companion tests.test_roles tests.test_voice tests.test_staff tests.test_languages tests.test_visits tests.test_ai tests.test_hospital tests.test_demo
```

API reference: `/docs` on the running service.

The owner connects an AI model under **Organisation**, **AI service**, by pasting a key from [Google AI Studio](https://aistudio.google.com/apikey) (free, test sites only) or Sarvam. Aadhi tries the key once, encrypts it with a lock file kept beside the database (`AADHI_SECRET_FILE`), and never shows it again. Google may use what a free key sends, and its [terms](https://ai.google.dev/gemini-api/terms) rule out personal details, clinical practice and users under 18.

A server can also provide one model for everyone. Set `AADHI_ASSISTANT_ENABLED=1` and the existing `AADHI_AI_*` values to connect a model. Without one, Aadhi quotes approved content, sets reminders, remembers and prepares requests. Reminders and memory work in English only without a model. Model calls count towards `AADHI_ASSISTANT_DAILY_LIMIT` (100 per organisation per day by default).

## Staff

The owner invites people under **Organisation**, and they join with the code under **You**. The owner or an admin then ticks the desks each person may see under **Staff access**. Staff can read those records and mark them done. They cannot download or delete them, or change a desk.

If someone at a device mentions an emergency or a crisis, those staff see and hear an alert within about five seconds, even if the form is never sent. It names the desk, not the person or what they said. It repeats until someone taps **I'm going**. Aadhi must be open on a phone or computer, and the first tap after opening it turns the sound on.

## A patient's visit

1. A patient confirms the form at a device whose role has the reception part. A visit starts and goes to a doctor on duty: first by department, then a doctor who sees everyone, then anyone. The shortest queue wins. With nobody on duty, reception is told and the patient waits for the next doctor who goes on duty.
2. The doctor opens it under **Visits**, on any phone or computer, with their own sign-in. They see the patient's answers from every desk that used the same reference number, write notes, medicines and advice, check them, and approve.
3. Only then does the pharmacy get a notice. It can write to the doctor and get an answer, mark the medicines ready, and mark them collected.
4. The doctor, pharmacy or a manager can print the prescription.

| Who | Sees |
|---|---|
| Doctor | Their own patients and those without a doctor |
| Reception staff | Name, age, gender, phone, doctor and status |
| Pharmacy staff | Approved prescriptions, with name, age, gender, phone, allergies, advice and messages. Not the notes or the reason for the visit |
| Owner, admin | Everything, but they cannot approve unless they are listed as a doctor |

Aadhi never fills in a medicine or a dose. The doctor can take a prescription back until the pharmacy marks it ready. Deleting the registration deletes the visit. A desk's part is set under **Rules** in its setup.

## The hospital's own system

`services/practice_hospital/` is a made-up hospital's records system. It runs as its own service with its own data and speaks a small part of FHIR R4, the common standard for hospital systems. The owner connects it under **Organisation**.

- **To the hospital:** a confirmed registration and an approved prescription. They wait in a queue and are sent again until the hospital has them, without making doubles. A prescription that is taken back is marked cancelled there.
- **From the hospital:** allergies, earlier visits, notes, medicines, reports and stock. Aadhi reads them when someone asks and does not keep them.
- **Same patient or not:** if the hospital already has the mobile number, reception or the doctor chooses. Aadhi never joins two records by itself.
- **Brief:** before the doctor sees the patient, Aadhi shows what is on record with dates and sources, and says what is missing. It is read aloud only on request.
- **Conversation:** under **Visits**, staff talk with Aadhi beside the patient's page. It opens the next patient, answers follow-up questions ("who gave them?", "anything else?"), and writes the doctor's own words into the notes, medicines and advice. If a medicine has no instructions, it asks for them. By voice it keeps listening after each answer until the microphone is tapped or nobody speaks twice. It never approves, sends or marks anything by itself: those need a tap.
- **Questions:** staff type or speak under **Visits**. Answers are built from the records and set phrases in five languages. A connected AI model only works out what was asked. It gets the question with this patient's name taken out, never a record. Questions about what to give or what is wrong go back to the doctor.

Set `AADHI_HOSPITAL_URL` and `AADHI_HOSPITAL_TOKEN` on the server. An organisation cannot type in an address. A real hospital needs its own address, sign-in, patient numbers and field mapping, agreed with its IT team, and its own connection for each organisation. That is not built yet.

To try it, register with mobile number `9876500001` (Meena Sample) or `9876500002` (Arjun Sample, no allergy on record).

## Device health and updates

The heartbeat (`POST /v1/devices/me/heartbeat`) may include `version_code`, `battery_percent` and `charging`. They are shown under Devices.

To publish an app update, put the signed APK in a folder on the server, add `release.json`, and set `AADHI_UPDATES_DIR` to the folder. Copy the APK first and change `release.json` last. Never keep the signing key on the server.

```json
{"file": "aadhi-device-2.apk", "version_code": 2, "version_name": "0.2.0"}
```

Devices ask `GET /v1/devices/me/update?version_code=N`, then download `/v1/devices/me/update/file`. Both are refused during an exam.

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
| `{"type":"start","mode":"talk"}` | First message. May carry `language`, one of the codes in `languages` in the config. Use `"listen"` during a form, to get words without a reply |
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

## Conversation and forms

In a conversation, Aadhi offers the form a person seems to want. With an AI model connected, a form can also be filled in from one free answer (`POST /v1/forms/{id}/fill`). The device then asks only for required answers that are missing, and the person checks everything before it is saved.

- Permission comes first. What someone says for a form is sent to the model only after they agree.
- A phone number, reference number, number or year that the person did not say is thrown away. Other answers are checked by the same rules as typed ones.
- Emergency, crisis and secret-sharing words never reach the model.

## Languages

The hospital starting points come in English, Hindi, Tamil, Telugu and Kannada. People choose on the first screen, and the device returns to the main language when they finish. Any role can offer more under its **Languages** tab. A language appears on the device only when every text of the role is translated.

- Questions and choices are stored in the main language, so staff read one kind of record. What people type or say stays as they gave it. The permission text is stored in the language they saw.
- Danger words are checked in all five languages every time, in their own script and in English letters.
- Answers come from the text under **Content**, so add a text for each language.
- `GET /v1/devices/me/config` has `languages` (code to name) and, in the role, `translations`. A personal device changes its language with `PUT /v1/devices/me/language` and `{"language":"ta-IN"}`.

## Put it online

`deploy/docker-compose.yml` runs a pinned version of this repository behind Caddy, which gets the certificate itself. Set `AADHI_HOST`, `AADHI_COMMIT` (a full commit hash) and `AADHI_SIGNUP_CODE`. With `AADHI_TEST_SITE=1` every page says that it is a test site.

## Rules the server enforces

- Nothing is remembered or sent until the user confirms. An approval works once, for five minutes, on the device that asked.
- Crisis, emergency and secret-sharing messages get a fixed reply, never reach the model, and their words are not stored.
- AI output is untrusted. Unknown proposals, past reminder times and unlisted fields are dropped.
- Organisations are isolated. A shared device has no personal memory or reminders.
- Companion tokens cannot open the workspace. A lost device can be disconnected at once.
- Conversations are deleted after 30 days, the next time someone in that space starts a conversation.

## What a role can contain

- **Collect details:** by touch, typing or a spoken conversation that asks, listens and goes on by itself; questions with typed answers (text, list, mobile number, date, number, or a reference number from another device), permission text and a closing message.
- **Answer questions:** only from the text under Content.
- **Practice and timed exams:** from a question bank uploaded as CSV. Answers stay on the server until the exam ends, and Aadhi gives no help during it.

A device with a role gets no personal memory or reminders. Its screen clears after a set time. Records are deleted after the number of days the business sets, when the role is next used or its records are opened.

## Aadhi device

A new device asks `POST /v1/devices/claims` for six digits and shows them. Someone signed in types them under **You** (personal) or in a role's **Devices** tab, checks the model and agrees. The device asks `POST /v1/devices/claims/collect` every 3 seconds until it gets its token. The digits last 10 minutes and guessing is limited. `/config` also gives up to three `suggestions` for a personal device's home screen: the area's own in English, the time and the date in Hindi, Tamil, Telugu and Kannada. Those two are answered in all five languages, on any device, without an AI model.

The long way: The user creates a setup code under You. The device sends it to `POST /v1/devices/register` and receives its own token. Then it uses `/config`, `/heartbeat`, `/v1/sessions`, `/v1/sessions/{id}/turns`, `/v1/memories` and `/v1/actions/{id}/confirm`.

## Not done yet

- The doctor dictates or types notes and medicines. Aadhi does not listen to the talk between doctor and patient.
- Dictation uses the browser's speech service, which may send the sound to its maker. Medicine names can be misheard, so the doctor checks them on the screen before approving.
- Printing works from the staff web app, not from the device's own app. A printed prescription still needs the doctor's signature.
- Aadhi does not check a doctor's registration number, or medicines against allergies.
- Visit notices reach people only while Aadhi is open.
- Emergency alerts need Aadhi open on a staff screen. There is no SMS, call or closed-app notification, so they must not replace a hospital's own emergency process.
- Every release goes to all devices at once.
- Reminders alert only while the app is open. Closed-app alerts need push notifications.
- Voice uses the browser's own speech service, which varies by browser and language.
- Requests go to the organisation's inbox in Aadhi, not to an outside hospital, school or shop system.
- No email verification, password reset, per-address rate limiting, billing or parental consent. All are needed before a public launch.
- Only the practice hospital can be connected. Scanned reports and images are not read.
- Live voice is tested only against a stand-in for the speech service, not with a real account, real speech or measured delays.
- With natural voice, the sound goes to the speech service. Tell people so in the consent text, and check the service's data terms before using it with patients.
- **A native speaker must check every Hindi, Tamil, Telugu and Kannada text before real patients use it**, above all the permission text, the emergency replies in `services/companion/language.py` and the danger words. No native speaker has checked them yet.
- Danger words cover common phrases. They can miss unusual wording, dialects and spelling, so they never replace a person at the desk.
- Exam and practice screens, and the setup screens for the business, are in English.
- The sample content is for demonstration and needs replacing with approved content.
