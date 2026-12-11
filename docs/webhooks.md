# Webhook reference

Every route the module exposes, with the parameters it reads and what it answers.
Parameter names are the ones Twilio documents for the corresponding request.

## Common behaviour

All routes under `/voiceml/webhook/` share these rules (see
[Architecture](architecture.md#the-webhook-decorator)):

| Rule           | Detail                                                                                                     |
| -------------- | ---------------------------------------------------------------------------------------------------------- |
| Method         | `POST` only, `application/x-www-form-urlencoded`                                                           |
| Authentication | `X-Twilio-Signature`, checked before anything else                                                         |
| Company        | Found from `AccountSid`                                                                                    |
| Signed URL     | `<company base URL><path>[?<query string>]`; the base URL must be `https://`                               |
| On any failure | `403`, empty body. This covers an unknown account, a missing or wrong signature, and a non-https base URL. |
| Success        | `200` with `Content-Type: text/xml` when the route returns TwiML, otherwise `204`                          |
| Parameters     | At most 100 fields; names must match `^[A-Za-z][A-Za-z0-9]{0,40}$`; values are cut at 1,600 characters     |
| Runs as        | The webhook technical user, limited to the company                                                         |

Identifiers are checked against these patterns before use:

| Identifier       | Pattern                        |
| ---------------- | ------------------------------ |
| Account SID      | `^AC[0-9A-Za-z]{32}$`          |
| Call SID         | `^CA[0-9A-Za-z]{32}$`          |
| Recording SID    | `^RE[0-9A-Za-z]{32}$`          |
| Phone number SID | `^PN[0-9A-Za-z]{32}$`          |
| Message SID      | `^(SM\|MM)[0-9A-Za-z]{32}$`    |
| Phone number     | `^\+[1-9][0-9]{6,14}$` (E.164) |

## Voice routes

### `POST /voiceml/webhook/number`

The Voice URL of every managed number.

| Reads     | Use                             |
| --------- | ------------------------------- |
| `To`      | Finds the number in the company |
| `From`    | Logged; matched to a contact    |
| `CallSid` | The call record's identifier    |

| Destination | Answer                                                                                                       |
| ----------- | ------------------------------------------------------------------------------------------------------------ |
| User        | `<Dial timeout action><Number [url]>…</Number></Dial>`, or the voicemail document when the user has no phone |
| App         | The app's rendered document                                                                                  |
| Agent       | `<Connect action><ConversationRelay …/></Connect>`                                                           |
| None        | `<Say>Sorry, this number cannot take calls right now.</Say><Hangup/>`                                        |

With **Record User Calls** on, the user branch adds `record="record-from-answer"` and
`recordingStatusCallback` to the `<Dial>`.

### `POST /voiceml/webhook/app/<app_id>`

Renders an app directly. The app must belong to the company; otherwise the answer is
`<Hangup/>`. All request parameters are passed to the app as `params`.

### `POST /voiceml/webhook/screen/<user_id>`

Serves two purposes: screening an inbound call on the user's leg, and continuing a
screened click-to-call.

| Request                                                     | Answer                                                                                                    |
| ----------------------------------------------------------- | --------------------------------------------------------------------------------------------------------- |
| No `Digits`                                                 | `<Gather numDigits="1" timeout="10" action=…><Say>Call from … Press 1 to accept.</Say></Gather><Hangup/>` |
| `Digits` other than `1`                                     | `<Hangup/>`                                                                                               |
| `Digits=1`, `CallSid` is this user's outbound click-to-call | `<Dial callerId=…><Number>destination</Number></Dial>`                                                    |
| `Digits=1`, otherwise                                       | Empty `<Response/>` (the provider then bridges the call)                                                  |

Reads `ParentCallSid` to name the caller in the prompt.

### `POST /voiceml/webhook/dial/<user_id>`

The `<Dial>` action.

| Reads                           | Answer                                                                                                                                    |
| ------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| `DialCallStatus`, `DialBridged` | `no-answer`, `busy`, `failed`, or `DialBridged=false`: the voicemail document, if the user belongs to the company. Otherwise `<Hangup/>`. |

On `no-answer`, `busy` or `failed`, Odoo also notifies the user of the missed call. A
declined screening (`DialBridged=false`) is not a miss.

### `POST /voiceml/webhook/voicemail`

Both the `<Record>` action and its recording status callback.

| Request                              | Effect                                                                | Answer                                    |
| ------------------------------------ | --------------------------------------------------------------------- | ----------------------------------------- |
| Has `RecordingStatus=completed`      | Stores `RecordingSid` as the call's voicemail, schedules the download | `204`                                     |
| Has `RecordingStatus`, another value | None                                                                  | `204`                                     |
| No `RecordingStatus`                 | None                                                                  | `<Say>Thank you, goodbye.</Say><Hangup/>` |

Reads `CallSid`, `RecordingSid`, `RecordingStatus`.

### `POST /voiceml/webhook/recording`

Recording status callback for agent calls. On `RecordingStatus=completed` it stores
`RecordingSid` as the call's recording and schedules the download. Answers `204`. A call
keeps the first recording of each kind; later ones are ignored.

### `POST /voiceml/webhook/call-status`

| Reads                     | Use                                                                       |
| ------------------------- | ------------------------------------------------------------------------- |
| `CallSid`                 | Must match the Call SID pattern                                           |
| `CallStatus`              | Must be one of the nine known statuses                                    |
| `CallDuration`            | Stored on a final status (digits only, fewer than seven)                  |
| `Direction`, `To`, `From` | Used to create the record for an unknown inbound call to a company number |
| `AnsweredBy`              | On an agent call, a value starting with `machine` or `fax` ends the call  |

Answers `204` always. See [Call status](call-routing.md#call-status).

### `POST /voiceml/webhook/amd`

The answering machine detection callback of an outbound agent call
(`AsyncAmdStatusCallback`).

| Reads        | Use                                                                           |
| ------------ | ----------------------------------------------------------------------------- |
| `CallSid`    | Finds the call; only agent calls are affected                                 |
| `AnsweredBy` | A value starting with `machine`, or `fax`, sets the outcome and ends the call |

Answers `204`.

### `POST /voiceml/webhook/sip`

The voice URL of a SIP domain. `To` is `sip:<username>@<domain>`; Odoo looks up the
credential and rings its user's extension with `<Dial><Sip>`. An unknown or unmapped
extension, or a malformed `To`, hangs up.

### `POST /voiceml/webhook/menu/<menu_id>`

Renders a menu. On the first request (no `Digits`) it answers the `<Gather>`; with
`Digits` it answers that option's destination, or re-prompts with the invalid message
when the key is unknown. A menu of another company answers `<Hangup/>`.

### `POST /voiceml/webhook/ring/dial/<number_id>`

The `<Dial>` action of a ring group.

| Reads                           | Answer                                                                                               |
| ------------------------------- | ---------------------------------------------------------------------------------------------------- |
| `DialCallStatus`, `DialBridged` | `no-answer`, `busy`, `failed`, or `DialBridged=false`: the group's voicemail. Otherwise `<Hangup/>`. |

### `POST /voiceml/webhook/agent/<agent_id>/done`

The `<Connect>` action of an agent call.

| Reads           | Use                                  |
| --------------- | ------------------------------------ |
| `CallSid`       | Finds the call                       |
| `SessionStatus` | `failed` records the outcome `error` |
| `ErrorCode`     | Logged with a failed session         |
| `HandoffData`   | JSON; see below                      |

`HandoffData` schema:

```json
{
  "type": "object",
  "required": ["action"],
  "additionalProperties": false,
  "properties": {
    "action": {"enum": ["transfer", "hangup"]},
    "user_id": {"type": "integer", "minimum": 1}
  }
}
```

| Result                                               | Answer                                                |
| ---------------------------------------------------- | ----------------------------------------------------- |
| Valid transfer to one of the agent's handoff targets | The same document as an inbound call to that user     |
| Anything else                                        | `<Say>Thank you for calling, goodbye.</Say><Hangup/>` |

### `POST /voiceml/webhook/caller-id?caller_id=<id>`

Status callback of a caller ID verification.

| Reads                 | Use                                                        |
| --------------------- | ---------------------------------------------------------- |
| `caller_id` (query)   | The caller ID record; it must be waiting for a result      |
| `VerificationStatus`  | `success` or `failed`                                      |
| `OutgoingCallerIdSid` | Stored on success; must match the phone number SID pattern |

Answers `204`.

## Messaging routes

### `POST /voiceml/webhook/sms`

The SMS URL of every managed number.

| Reads                               | Use                                               |
| ----------------------------------- | ------------------------------------------------- |
| `MessageSid`                        | Deduplication; must match the Message SID pattern |
| `From`                              | Must be E.164; matched to a contact               |
| `To`                                | The receiving number                              |
| `Body`                              | Posted as escaped plain text                      |
| `NumMedia`, `MediaUrl0`…`MediaUrl9` | Up to ten `https://` links, kept as links         |

Answers an empty `<Response/>`. A message that fails validation is dropped silently,
with the same answer.

### `POST /voiceml/webhook/sms-status/<uuid>`

Per-message delivery callback. `<uuid>` is the 32-character hexadecimal identifier of
the Odoo SMS.

| Reads                            | Use                                                   |
| -------------------------------- | ----------------------------------------------------- |
| `MessageStatus` (or `SmsStatus`) | Mapped to Odoo's SMS state                            |
| `MessageSid` (or `SmsSid`)       | Must equal the SID stored when the message was sent   |
| `ErrorCode`, `ErrorMessage`      | Mapped to a failure type on `failed` or `undelivered` |

The callback is applied only when the uuid, the company and the Message SID all match
one tracker. Answers `204`. Status mapping is in [SMS](sms.md#delivery-receipts).

## User-facing route

### `GET /voiceml/audio/<call_id>/<recording|voicemail>`

Streams a recording from the provider for a signed-in user.

| Condition                                     | Answer                                             |
| --------------------------------------------- | -------------------------------------------------- |
| The call does not exist, or has no such audio | `404`                                              |
| The user may not read the call                | `403`                                              |
| The provider no longer has the file           | `410`, "This recording is gone from the provider." |
| Otherwise                                     | `200`, `audio/wav`                                 |

## Relay-facing methods

These are not webhooks. The relay calls them through Odoo's JSON-2 API,
`POST /json/2/voiceml.call/<method>`, with `Authorization: Bearer <key>` and the
arguments as a JSON object. Every method refuses a caller that does not hold the
**VoiceML Relay** group.

### `voiceml_relay_verify(company_id, url, signature)` → boolean

True when `url` is exactly `<company relay URL>/ws/<company_id>` and `signature` is the
valid `X-Twilio-Signature` for it. The API key never leaves Odoo.

### `voiceml_relay_start(call_sid, company_id)` → object

Refuses unless the call is an agent call of that company that has not ended and has no
outcome yet, the agent is active and the company's language model settings are complete.
Starts the recording when the agent records calls. Returns:

```json
{
  "agent": {
    "prompt": "…",
    "greeting": "…",
    "language": "en-US",
    "voice": "",
    "max_duration": 600,
    "max_turns": 30
  },
  "context": {"name": "Jane Doe", "company": "Acme", "open_activities": 2},
  "tools": [{"name": "find_contact", "description": "…", "schema": {}}],
  "llm": {"base_url": "https://…", "model": "…", "key": "…"},
  "profile": {
    "api_host": "…",
    "relay_attributes": "*",
    "provider_attributes": "per_call",
    "send_digits": true,
    "language_switch": true
  }
}
```

`context` is empty when the caller matches no contact.

### `voiceml_relay_tool(call_sid, name, args)` → object

Runs one tool for that call. Refuses a call that has ended or has an outcome, a tool
that is not enabled on the call's agent or not allowed by the provider profile, and
arguments that do not match the tool's schema. Results are in
[AI voice agents](ai-agents.md#tools).

### `voiceml_relay_finish(call_sid, transcript, summary, outcome)` → true

Stores the transcript (up to 200,000 characters), the summary (up to 10,000) and the
outcome (one of the eight outcome values) on the call. An outcome already recorded by
the provider's callbacks (`machine`, `error`) is kept. A repeated delivery for a call
that already has a transcript changes nothing.

Errors are returned as JSON-2 error responses; the relay treats any non-200 answer as a
refusal.
