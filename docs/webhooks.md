# Webhook reference

For the developer reading or extending a route. Before: [Call routing](call-routing.md).
Next: [Data model](data-model.md) or [Browser phone](browser-phone.md).

Every route the module exposes, with the parameters it reads and what it answers.
Parameter names are the ones Twilio documents for the corresponding request.

## Common behaviour

All routes under `/voiceml/webhook/` share these rules (see
[Architecture](architecture.md#the-webhook-decorator)):

| Rule                    | Detail                                                                                                                                                                                                                                                                   |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Method                  | `POST` only, `application/x-www-form-urlencoded`. Another method is answered `405` by Odoo.                                                                                                                                                                              |
| Request body            | At most 64 KiB (65,536 bytes); a larger body is answered `413` before the signature check.                                                                                                                                                                               |
| Authentication          | `X-Twilio-Signature`, checked before anything else                                                                                                                                                                                                                       |
| Company                 | Found from `AccountSid`                                                                                                                                                                                                                                                  |
| Signed URL              | `<company base URL><path>[?<query string>]`; the base URL must be `https://`                                                                                                                                                                                             |
| On any other failure    | `403`, empty body. This covers an unknown account, a missing or wrong signature, and a non-https base URL.                                                                                                                                                               |
| Success                 | `200` with `Content-Type: text/xml` when the route returns TwiML, otherwise `204`                                                                                                                                                                                        |
| Handler error           | An error a handler does not catch is answered `500` by Odoo, with the traceback in the server log                                                                                                                                                                        |
| Lock contention         | A queue row or agent row that cannot be locked and re-read is answered `503`, so the provider retries instead of acting on stale state                                                                                                                                   |
| Concurrent call log     | A call another request logged and committed while this one ran (a status callback racing the number webhook) is not visible to it: the number, SIP and status routes then run again from the start in a fresh transaction (Odoo's retry), instead of dropping the status |
| Temporary media failure | An inbound medium that cannot be downloaded completely is answered `503` before routing records are created, so the provider retries                                                                                                                                     |
| Parameters              | At most 100 fields; names must match `^[A-Za-z][A-Za-z0-9]{0,40}$`; values are cut at 1,600 characters, except `TranscriptionText`, which is kept up to 20,000                                                                                                           |
| Runs as                 | The webhook technical user, limited to the company                                                                                                                                                                                                                       |
| Spoken language         | Built-in prompts are in the company's [spoken language](configuration.md#spoken-language); each `<Say>` then carries `language` (for example `fr-FR`), left out in English. The examples below show the English text.                                                    |
| Field values            | Characters XML 1.0 cannot carry are removed                                                                                                                                                                                                                              |

## Routes at a glance

| Route                                                               | Purpose                                                                |
| ------------------------------------------------------------------- | ---------------------------------------------------------------------- |
| `POST /voiceml/webhook/number`                                      | Voice URL of a number                                                  |
| `POST /voiceml/webhook/sip`                                         | Voice URL of a SIP domain for calls placed by an extension             |
| `POST /voiceml/webhook/app/<app_id>`                                | A call-flow app, called directly                                       |
| `POST /voiceml/webhook/screen/<user_id>`                            | Call screening; the second step of a screened click-to-call            |
| `POST /voiceml/webhook/dial/<user_id>`                              | `<Dial>` action of a call to a user                                    |
| `POST /voiceml/webhook/phone/app`                                   | The browser phone's TwiML App Voice URL                                |
| `POST /voiceml/webhook/phone/status`                                | Events of the leg a browser call dialled                               |
| `POST /voiceml/webhook/phone/dial`                                  | `<Dial>` action of a browser leg                                       |
| `POST /voiceml/webhook/phone/message/<id>`                          | A message a browser sends during a call with a colleague               |
| `POST /voiceml/webhook/phone/hold/<id>`                             | Wait URL of the browser phone's hold queue (hold on Twilio)            |
| `POST /voiceml/webhook/phone/held/<id>`                             | Action of the hold queue, when the party leaves it (hold on Twilio)    |
| `POST /voiceml/webhook/phone/park/<id>`                             | Wait URL of a parking slot                                             |
| `POST /voiceml/webhook/phone/unparked/<id>`                         | Action of a parking slot, when the party leaves it                     |
| `POST /voiceml/webhook/phone/transfer/<id>`                         | What a party transferred from the browser phone does                   |
| `POST /voiceml/webhook/phone/transferred/<id>`                      | `<Dial>` action of a transfer to a number                              |
| `POST /voiceml/webhook/phone/joined/<id>`                           | Recording callback of an attended transfer's room                      |
| `POST /voiceml/webhook/phone/conference/<id>`                       | Conference and participant events                                      |
| `POST /voiceml/webhook/queue/wait/<id>`                             | Wait URL of an inbound queue entry                                     |
| `POST /voiceml/webhook/queue/left/<id>`                             | Action when a caller leaves an inbound queue                           |
| `POST /voiceml/webhook/queue/fallback/<id>`                         | Signed fallback destination used by the timeout cron                   |
| `POST /voiceml/webhook/queue/agent/<id>`                            | Document that rings the selected agent for a dequeued caller           |
| `POST /voiceml/webhook/queue/answered/<id>`                         | Answered callback that links the agent row and call log                |
| `POST /voiceml/webhook/queue/agent-left/<id>`                       | Dial action of the selected agent's Client leg                         |
| `POST /voiceml/webhook/phone/conference-recording/<id>`             | Recording callback of a conference room                                |
| `POST /voiceml/webhook/phone/recording/<id>`                        | Recording callback of a browser call's recordings                      |
| `POST /voiceml/webhook/twilio/app`                                  | With `voiceml_twilio_phone`: the TwiML App's address before 19.0.2.0.0 |
| `POST /voiceml/webhook/ring/dial/<number_id>`                       | `<Dial>` action of a ring group                                        |
| `POST /voiceml/webhook/menu/<menu_id>`                              | A spoken menu and its key presses                                      |
| `POST /voiceml/webhook/menu/<menu_id>/dialed`                       | `<Dial>` action of a menu option that dials a number                   |
| `POST /voiceml/webhook/menu/<menu_id>/silent/<attempt>`             | A caller who pressed nothing: the menu again, then goodbye             |
| `POST /voiceml/webhook/agent/<agent_id>/done`                       | `<Connect>` action of an agent call                                    |
| `POST /voiceml/webhook/voicemail`                                   | `<Record>` action and recording callback of voicemail                  |
| `POST /voiceml/webhook/recording`                                   | Recording callback of agent calls and recorded user calls              |
| `POST /voiceml/webhook/transcription`                               | Transcription callback of voicemail                                    |
| `POST /voiceml/webhook/call-status`                                 | Call status callback                                                   |
| `POST /voiceml/webhook/amd`                                         | Answering machine detection callback                                   |
| `POST /voiceml/webhook/caller-id`                                   | Caller ID verification callback                                        |
| `POST /voiceml/webhook/sms`                                         | SMS URL of a number                                                    |
| `POST /voiceml/webhook/sms-status/<uuid>`                           | Delivery callback of one message                                       |
| `GET`/`HEAD /voiceml/media/<company_id>/<sms_uuid>/<attachment_id>` | Signed media URL of an outbound MMS attachment                         |
| `GET /voiceml/audio/<call_id>/<kind>`                               | Plays a recording for a signed-in user                                 |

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

| Destination | Answer                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| ----------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| User        | `<Dial timeout action>` with `<Client [url]>` for a user rung in the browser and `<Number [url]>` for the user's phone, or the voicemail document when the user has neither or is in Do Not Disturb. Outside the number's business hours: `<Say>` the closed message and `<Hangup/>`, or the voicemail document. A user who is archived, is not an internal user or no longer belongs to the company: `<Say>Sorry, this number cannot take calls right now.</Say><Hangup/>`, and the call is not logged. |
| App         | The app's rendered document                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| Agent       | `<Connect action><ConversationRelay …/></Connect>`                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| Menu        | `<Gather numDigits="1" timeout action><Say>…</Say></Gather>`                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| Ring group  | `<Dial timeout action>` with, per member, a `<Client [url]>` for **Ring Browser Phone** and a `<Number [url]>` for their phone, or the group's voicemail document when no member can be rung                                                                                                                                                                                                                                                                                                             |
| Queue       | `<Enqueue waitUrl waitUrlMethod action method>` with the queue's wait and leave routes. A retry of the same call replays the stored document. A full or inactive queue, no agent who can be rung, or a provider error: the fallback, which is the same document as a call to the queue's **Fallback User**, or `<Say>No agent is available right now. Please try again later.</Say><Hangup/>`                                                                                                            |
| None        | `<Say>Sorry, this number cannot take calls right now.</Say><Hangup/>`                                                                                                                                                                                                                                                                                                                                                                                                                                    |

With **Record User Calls** on, the user branch adds `record="record-from-answer"` and
`recordingStatusCallback` to the `<Dial>`. With **Create a Record From Calls** on, every
branch also logs the call and links a new record of the number's target model to it. The
ring-group branch stores the group's members on the call.

### `POST /voiceml/webhook/sip`

The Voice URL of a SIP domain. `From` must be the SIP address of a **registered**
extension with an assigned user in the same company; `To` can be an E.164 phone number,
another extension's SIP address, or a colleague's browser identity. `CallSid` identifies
the outbound call. The route checks the caller's domain and validated caller ID, logs
the call with that user and the destination contact, and answers with the corresponding
`<Number>`, `<Sip>` or colleague `<Dial>`. Unknown, unregistered or unassigned callers,
unknown domains and invalid destinations get `<Hangup/>` without a call log. Recording
and status callbacks use the company's signed URLs.

### `POST /voiceml/webhook/app/<app_id>`

Renders an app directly. The app must belong to the company; otherwise the answer is
`<Hangup/>`. All request parameters are passed to the app as `params`. An app that fails
or answers more than 64 KB is answered `<Hangup/>`; a database conflict (serialization
failure, deadlock, lock not available) is not caught, so Odoo runs the request again.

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

The `<Dial>` action of every call to one user, from a number, from a menu option, from
an agent transfer, or from a browser phone user's transfer to a colleague or call to a
colleague, whether it rang the user's phone (`<Number>`), their browser phone
(`<Client>`) or both.

| Reads                           | Answer                                                                                                                                    |
| ------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| `DialCallStatus`, `DialBridged` | `no-answer`, `busy`, `failed`, or `DialBridged=false`: the voicemail document, if the user belongs to the company. Otherwise `<Hangup/>`. |
| `CallSid`, `DialCallDuration`   | On an internal call (logged under this `CallSid`), the dial's status and duration are written to the call                                 |

On `no-answer`, `busy` or `failed`, Odoo also notifies the user of the missed call. A
declined screening (`DialBridged=false`) is not a miss.

### `POST /voiceml/webhook/voicemail`

Both the `<Record>` action and its recording status callback.

| Request                              | Effect                                                                                                                                                                                                            | Answer                                    |
| ------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------- |
| Has `RecordingStatus=completed`      | Stores `RecordingSid` as the call's voicemail, schedules the download, notifies the user the call was transferred to, else the colleague an internal call rang, else the call's user, else its ring-group members | `204`                                     |
| Has `RecordingStatus`, another value | None                                                                                                                                                                                                              | `204`                                     |
| No `RecordingStatus`                 | None                                                                                                                                                                                                              | `<Say>Thank you, goodbye.</Say><Hangup/>` |

Reads `CallSid`, `RecordingSid`, `RecordingStatus`.

### `POST /voiceml/webhook/recording`

Recording status callback for agent calls (the agent's **Record Calls**) and for calls
routed to a user (the number's **Record User Calls**). On `RecordingStatus=completed` it
stores `RecordingSid` as the call's recording and schedules the download. Answers `204`.
With the query `?part=transfer`, which the browser phone's transfer of a recorded call
adds to the callback, the recording is stored as the call's **Recording After Transfer**
instead. A call keeps the first recording of each kind; later ones are ignored.

### `POST /voiceml/webhook/transcription`

The `transcribeCallback` of a voicemail `<Record>`, used when the company has
**Transcribe Voicemail** on.

| Reads                 | Use                                                                |
| --------------------- | ------------------------------------------------------------------ |
| `TranscriptionStatus` | Only `completed` is processed                                      |
| `CallSid`             | Finds the call                                                     |
| `TranscriptionText`   | Stored as the call's voicemail transcript, up to 20,000 characters |

Answers `204`. A call keeps its first transcription; later ones are ignored.

### `POST /voiceml/webhook/call-status`

| Reads                     | Use                                                                        |
| ------------------------- | -------------------------------------------------------------------------- |
| `CallSid`                 | Must match the Call SID pattern                                            |
| `ParentCallSid`           | When the leg SID is unknown, finds the parent call instead                 |
| `CallStatus`              | Must be one of the nine known statuses                                     |
| `CallDuration`            | Stored on a final status (digits only, fewer than seven)                   |
| `Direction`, `To`, `From` | Used to create the record for an unknown inbound call to a company number  |
| `AnsweredBy`              | On an agent call, a value starting with `machine` or `fax` ends the call   |
| `DialCallStatus`          | Present when the route is the `<Dial action>` of a SIP number or extension |

Answers `204`, except as the `<Dial action>` of a SIP number or extension (the request
carries `DialCallStatus`): then `<Response><Hangup/></Response>`, so a caller still on
the line is hung up cleanly. An empty answer there would be a document error (12100),
and the provider would play its application error. If `CallSid` is unknown,
`ParentCallSid` locates the original call so a leg's status updates that call. See
[Call status](call-routing.md#call-status). A final status also clears a browser phone
call whose other party this leg was, held or not.

It is also the status callback of the browser phone's TwiML App (`POST`), which **Route
Browser Calls to Odoo** sets: it receives the browser legs' own status. An internal
call, logged under the browser leg, gets its final status and duration from it; the
browser leg of a call to a number is not a logged call, and its status is ignored.

### `POST /voiceml/webhook/amd`

The answering machine detection callback of an outbound agent call
(`AsyncAmdStatusCallback`).

| Reads        | Use                                                                           |
| ------------ | ----------------------------------------------------------------------------- |
| `CallSid`    | Finds the call; only agent calls are affected                                 |
| `AnsweredBy` | A value starting with `machine`, or `fax`, sets the outcome and ends the call |

Answers `204`.

### `POST /voiceml/webhook/menu/<menu_id>`

Renders a menu. On the first request (no `Digits`) it answers the `<Gather>`; with
`Digits` it answers that option's destination, or re-prompts with the invalid message
when the key is unknown. A menu of another company answers `<Hangup/>`.

| Option                                                                                             | Answer                                                                            |
| -------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| Dial a User                                                                                        | The same document as an inbound call to that user; the user is stored on the call |
| Dial a User, but the user is archived, is not an internal user or no longer belongs to the company | `<Say>Sorry, this option is not available.</Say><Hangup/>`                        |
| Dial a Number                                                                                      | `<Dial action="/voiceml/webhook/menu/<menu_id>/dialed"><Number>…</Number></Dial>` |
| Go to a Menu                                                                                       | That menu's `<Gather>`                                                            |
| Go to a Menu, but the menu belongs to another company                                              | `<Say>Sorry, this option is not available.</Say><Hangup/>`                        |
| Hang up                                                                                            | `<Hangup/>`                                                                       |

Reads `Digits` and `CallSid`.

### `POST /voiceml/webhook/menu/<menu_id>/dialed`

The `<Dial>` action of a menu option that dials a number.

| Reads                           | Answer                                                                                                                                 |
| ------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| `DialCallStatus`, `DialBridged` | `no-answer`, `busy`, `failed`, or `DialBridged=false`: "Sorry, that number did not answer." and the menu again. Otherwise `<Hangup/>`. |

A menu of another company answers `<Hangup/>`.

### `POST /voiceml/webhook/menu/<menu_id>/silent/<attempt>`

A caller pressed nothing before the `<Gather>` timeout. `attempt` starts at 1: the menu
is played again for attempts 1 and 2, and attempt 3 answers "Goodbye." and `<Hangup/>`.
A menu of another company answers `<Hangup/>`.

### `POST /voiceml/webhook/ring/dial/<number_id>`

The `<Dial>` action of a ring group.

| Reads                           | Answer                                                                                               |
| ------------------------------- | ---------------------------------------------------------------------------------------------------- |
| `DialCallStatus`, `DialBridged` | `no-answer`, `busy`, `failed`, or `DialBridged=false`: the group's voicemail. Otherwise `<Hangup/>`. |

A number of another company answers `<Hangup/>`.

### `POST /voiceml/webhook/agent/<agent_id>/done`

The `<Connect>` action of an agent call.

| Reads           | Use                                                                                                                                    |
| --------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| `CallSid`       | Finds the call                                                                                                                         |
| `SessionStatus` | `failed` records the outcome `error`, unless it already has an outcome other than `disconnected`; a `disconnected` outcome is replaced |
| `ErrorCode`     | Logged with a failed session                                                                                                           |
| `HandoffData`   | JSON; see below                                                                                                                        |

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

| Result                                                                    | Answer                                                                      |
| ------------------------------------------------------------------------- | --------------------------------------------------------------------------- |
| The agent is unknown or archived, or the call is not a call of this agent | `<Say>Thank you for calling, goodbye.</Say><Hangup/>`; nothing else is read |
| Valid transfer to one of the agent's handoff targets                      | The same document as an inbound call to that user                           |
| Anything else                                                             | `<Say>Thank you for calling, goodbye.</Say><Hangup/>`                       |

### `POST /voiceml/webhook/caller-id?caller_id=<id>`

Status callback of a caller ID verification.

| Reads                 | Use                                                                        |
| --------------------- | -------------------------------------------------------------------------- |
| `caller_id` (query)   | The caller ID record; it must be waiting for a result                      |
| `VerificationStatus`  | Only `success` and `failed` are processed; any other value changes nothing |
| `OutgoingCallerIdSid` | Stored on success; must match the phone number SID pattern                 |

Answers `204`.

### Browser phone routes

Twenty routes carry the calls of the browser phone, on both providers:

| Route                                                   | Reads                                                                                                                | Answer                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| ------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `POST /voiceml/webhook/phone/app`                       | `Ticket`, `CallSid`, `From`                                                                                          | For a dial ticket, `<Dial callerId answerOnBridge action><Number statusCallback statusCallbackEvent>`; for an internal ticket, the same document as a call to the colleague, with `callerId`, after logging the internal call; for a resume or pick-up ticket, `<Dial action><Queue>`; for a conference host's or guest's ticket, the room's `<Dial><Conference>`, with `endConferenceOnExit="true"` for the host; for the ticket of a phone check, `<Pause/><Say>This is a test call from Odoo. …</Say><Pause/><Hangup/>`; otherwise `<Hangup/>`. Under **Always**, the dial, internal and resume documents also carry `record="record-from-answer"` and `recordingStatusCallback` |
| `POST /voiceml/webhook/phone/status`                    | `ParentCallSid`, `CallSid`, `CallStatus`, `From`, `To`                                                               | `204`, after the dialled leg is logged and its status updated                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `POST /voiceml/webhook/phone/dial`                      | `CallSid`, `DialCallStatus`, `DialCallSid`, `DialCallDuration`                                                       | An empty `<Response/>`: the browser leg ends. Finishes the log entry should an event have gone missing                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `POST /voiceml/webhook/phone/message/<id>`              | `CallSid`, `Content`                                                                                                 | Nothing. For the leg the messages were opened for, during its call, a valid message is delivered to the other browser's leg through the REST API; if that fails, the sender's browser is told. Anything else is ignored. Nothing is stored                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `POST /voiceml/webhook/phone/hold/<id>`                 | `CallSid`, `QueueTime`                                                                                               | `<Say>Please hold.</Say><Pause length="20"/>` while the call is on hold; `<Leave/>` after 15 minutes or for a call that is not                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `POST /voiceml/webhook/phone/held/<id>`                 | `CallSid`, `QueueResult`                                                                                             | After a hold that ran out (`leave`): the user's voicemail for a caller, "The call has ended. Goodbye." for a party Odoo called. Otherwise `<Hangup/>`. A redirect (`redirected`, `redirected-from-bridged`) changes nothing: an empty document. `bridged` leaves the call's state alone too                                                                                                                                                                                                                                                                                                                                                                                         |
| `POST /voiceml/webhook/phone/park/<id>`                 | `CallSid`, `QueueTime`                                                                                               | `<Say>Please hold.</Say><Pause length="20"/>` while the call is parked; `<Leave/>` after three minutes, for another leg, or for a call that has ended. A call not yet seen as parked is told to hold for its first 30 seconds in the queue                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `POST /voiceml/webhook/phone/unparked/<id>`             | `CallSid`, `QueueResult`                                                                                             | Only for the parked party's leg. A call still parked is ended and its slot freed; after a park that ran out (`leave`), the same document as a call to the user who parked it. Otherwise `<Hangup/>`. A redirect (`redirected`, `redirected-from-bridged`) changes nothing: an empty document. `bridged` leaves the call's state alone too                                                                                                                                                                                                                                                                                                                                           |
| `POST /voiceml/webhook/phone/transfer/<id>`             | `CallSid`; the query's `user` or `number`, marked by `t`                                                             | Only for the transferred party's leg: to a colleague, the same document as a call to that user; to a number, `<Dial [callerId] action [record recordingStatusCallback]><Number>`. Otherwise `<Hangup/>`                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `POST /voiceml/webhook/phone/transferred/<id>`          | `CallSid`, `DialCallStatus`, `DialBridged`                                                                           | `no-answer`, `busy`, `failed` or `DialBridged=false`: "The person you were transferred to is not available.", then the transferring user's voicemail for a caller, or "Goodbye." and `<Hangup/>` for a party Odoo called. Otherwise `<Hangup/>`                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `POST /voiceml/webhook/phone/joined/<id>`               | `RecordingSid`, `RecordingStatus`                                                                                    | `204`. On `completed`, for a browser call of the company with a call log entry: stores `RecordingSid` as that call's **Recording After Transfer** (once) and schedules the download. Otherwise ignored                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `POST /voiceml/webhook/phone/conference/<id>`           | `ConferenceSid`, `FriendlyName`, `StatusCallbackEvent`, `CallSid`, `ParticipantLabel`, `CallStatus`, `Muted`, `Hold` | An empty `<Response/>`; `204` for a room that is not the company's. Reconciles the provider SID and participant state, updates the call log, and finishes the room on host leave or conference end; other rooms and companies are ignored                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `POST /voiceml/webhook/phone/conference-recording/<id>` | `RecordingSid`, `RecordingStatus`                                                                                    | `204`. On `completed`, stores the room recording as the host call's **Conference Recording** and schedules the download                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `POST /voiceml/webhook/queue/wait/<id>`                 | `CallSid`, `QueueTime`                                                                                               | `<Say>Please hold.</Say><Pause length="20"/>`, with position when available; `<Leave/>` when a waiting caller times out or for another leg; ringing/active polls hold for the provider Dial result                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `POST /voiceml/webhook/queue/left/<id>`                 | `CallSid`, `QueueResult`, `CallStatus`                                                                               | Updates the entry and call log; timeout/error takes the fallback, hangup marks abandon, and a bridged call finishes with the agent                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `POST /voiceml/webhook/queue/fallback/<id>`             | `CallSid`                                                                                                            | Returns the stored fallback document, or creates it once for a timed-out entry; retries replay the exact TwiML without new side effects, including after another callback made the entry terminal                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `POST /voiceml/webhook/queue/agent/<id>`                | `CallSid`                                                                                                            | Returns `<Dial><Client>` for the selected agent and this exact caller, with the remaining wait as timeout; replay uses the stored document                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `POST /voiceml/webhook/queue/answered/<id>`             | `CallSid`, `ParentCallSid`                                                                                           | Links the answered agent row and assigns the call log through the normal inbound-control check, even with recording off; a late duplicate for a terminal entry is acknowledged without changing it                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `POST /voiceml/webhook/queue/agent-left/<id>`           | `CallSid`, `DialCallStatus`, `DialBridged`, `DialCallDuration`                                                       | Handles answer and final status separately from QueueResult; no-answer takes fallback, a caller who hung up while the agent rang is let go (abandoned), and hold/park/conference redirects are preserved                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `POST /voiceml/webhook/phone/recording/<id>`            | `CallSid`, `RecordingSid`, `RecordingStatus`, `RecordingDuration`                                                    | `204`. Only for a leg of this browser call (its browser leg or first browser leg) with a call log entry: notes the recording (a recording Odoo did not start is the company's, made by the `<Dial>` under **Always**), writes its status and duration, and on `completed` schedules the download. Otherwise ignored                                                                                                                                                                                                                                                                                                                                                                 |

The ticket is single-use, lives two minutes, and is accepted only from
`client:<identity>` of the user it was issued to; the number the browser sent is
ignored. The two hold routes serve the hold queue, which a Twilio company uses; the
VoiceML RTC SDK holds a call in the call itself and no webhook is involved. The two
parking routes serve [call parking](browser-phone.md#call-parking) on both providers:
Odoo moves the other party into the slot's queue with a REST call update (`Twiml`,
`<Enqueue waitUrl action>`), and a pick-up ticket at the TwiML App bridges it with
`<Dial><Queue>`. The two transfer routes serve a blind transfer on both providers: Odoo
redirects the other party's leg to the transfer route with a REST call update (`Url`,
`Method=POST`). A transfer to a number presents the call's caller ID on an outbound
call, and lets the caller's number through on an inbound one; on an inbound call to a
number with **Record User Calls** on it records from answer, with the callback
`/voiceml/webhook/recording?part=transfer`. An attended transfer needs no transfer
route: Odoo gives both other parties a `<Dial><Conference>` document directly (`Twiml`),
and the room of a call that **Record User Calls** records reports its recording to
`/voiceml/webhook/phone/joined/<id>`; see
[Attended transfer](browser-phone.md#attended-transfer). A controlled conference uses
the same direct `<Dial><Conference>` documents, with up to ten participants. Its signed
conference route reconciles join, leave, mute, hold and call-status events; a host leave
or conference end finishes the room. Its recording route stores the room recording as
the host call's **Conference Recording**. See
[Conferencing](browser-phone.md#conferencing). The recording route serves the browser
phone's own recordings, started from the panel or by the company's **Always** policy
(see [Recording](browser-phone.md#recording)): the TwiML App's `<Dial>` carries
`record="record-from-answer"` and this callback under **Always**, and Odoo passes it as
`RecordingStatusCallback` when it starts a recording through the REST API. With the
`voiceml_twilio_phone` add-on, `/voiceml/webhook/twilio/app` answers like
`/voiceml/webhook/phone/app`, for a TwiML App still routed to its address before
19.0.2.0.0. They follow the common rules above. Inbound queues add signed wait, leave
and fallback routes: `/voiceml/webhook/queue/wait/<id>` reports position and timeout,
`/voiceml/webhook/queue/left/<id>` handles abandon, bridge, control redirects and
fallback outcomes, `/voiceml/webhook/queue/agent/<id>` rings the selected agent for the
exact dequeued caller, `/voiceml/webhook/queue/answered/<id>` links the answered agent
and call log, `/voiceml/webhook/queue/agent-left/<id>` handles the Dial action shape,
and `/voiceml/webhook/queue/fallback/<id>` is the destination used by the timeout cron.
Initial and fallback retries replay stored TwiML. See
[Inbound queues](browser-phone.md#inbound-queues).

## Messaging routes

### `POST /voiceml/webhook/sms`

The SMS URL of every managed number.

| Reads                                                     | Use                                                                                          |
| --------------------------------------------------------- | -------------------------------------------------------------------------------------------- |
| `MessageSid`                                              | Deduplication; must match the Message SID pattern                                            |
| `From`                                                    | Must be E.164; matched to a contact                                                          |
| `To`                                                      | The receiving number                                                                         |
| `Body`                                                    | Posted as escaped plain text                                                                 |
| `NumMedia`, `MediaUrl0`…`MediaUrl9`, `MediaContentType0`… | At most ten scoped downloads totalling 5 MB, posted as attachments; other links remain links |

Answers an empty `<Response/>`. A message that fails validation is dropped silently,
with the same answer. Two deliveries of the same message at the same moment are
serialised, so the message is posted once. The posted message is tagged with the
sender's number for the browser phone's conversations, and the company's VoiceML users
get the bus notification `voiceml_phone/sms` with that number; see
[Messages](browser-phone.md#a-new-text). Media is downloaded before any contact or
target record is created. A temporary download failure answers `503` for provider retry;
a committed message's retry is deduplicated and does not download or attach it again.

### `POST /voiceml/webhook/sms-status/<uuid>`

Per-message delivery callback. `<uuid>` is the 32-character hexadecimal identifier of
the Odoo SMS.

| Reads                            | Use                                                              |
| -------------------------------- | ---------------------------------------------------------------- |
| `MessageStatus` (or `SmsStatus`) | Mapped to Odoo's SMS state                                       |
| `MessageSid` (or `SmsSid`)       | Binds an early tracker's first SID, or must equal its stored SID |
| `ErrorCode`, `ErrorMessage`      | Mapped to a failure type on `failed` or `undelivered`            |

The callback is applied only when the uuid and company match one tracker and its stored
SID is empty or equals `MessageSid`. The tracker's company is stored when it is created,
so a callback arriving before the create-message response can bind the SID; repeat and
backwards statuses do not overwrite a delivered notification. Answers `204`. Status
mapping is in [SMS](sms.md#delivery-receipts).

### `GET`/`HEAD /voiceml/media/<company_id>/<sms_uuid>/<attachment_id>`

The signed public media URL sent to the provider for an outbound MMS attachment. It is
not session-authenticated: the HMAC-SHA256 `token` is bound to the company, SMS uuid,
attachment id and `expires` timestamp (one hour), using the company's API key. The route
serves only that existing binary attachment, with `nosniff`, a sanitized filename and
its normalised content type. Missing, mismatched, tampered or expired tokens answer
`404`. `HEAD` returns the headers without the body.

## User-facing route

### `GET /voiceml/audio/<call_id>/<recording|voicemail|transfer_recording|conference_recording>`

Plays a recording from the provider for a signed-in user: the call's recording, its
voicemail, the part recorded after a browser phone transfer, or the host call's
conference recording. Odoo fetches the whole file from the provider and then sends it;
it does not stream it through.

| Condition                                                       | Answer                                                |
| --------------------------------------------------------------- | ----------------------------------------------------- |
| The call does not exist, or has no such audio                   | `404`                                                 |
| The user may not read the call                                  | `403`                                                 |
| The provider no longer has the file                             | `410`, "This recording is gone from the provider."    |
| Any other provider error                                        | `502`, "The provider did not deliver this recording." |
| The file is larger than `voiceml_connector.max_recording_bytes` | `413`, "This recording is too large to play here."    |
| Otherwise                                                       | `200`, `audio/wav`                                    |

The error answers are `text/plain`.

## Relay-facing methods

These are not webhooks. The relay calls them through Odoo's JSON-2 API,
`POST /json/2/voiceml.call/<method>`, with `Authorization: Bearer <key>` and the
arguments as a JSON object. Every method refuses a caller that does not hold the
**VoiceML Relay** group. The relay names its current WebSocket in the request's
`context`, as `voiceml_relay_session`, and a provider-aware relay also sends the stable
`voiceml_relay_provider_session`, `voiceml_relay_connection_type` and
`voiceml_relay_reconnect_attempt`; see
[One logical session, one socket at a time](relay.md#one-logical-session-one-socket-at-a-time).

### `voiceml_relay_verify(company_id, url, signature)` → boolean

True when `url` is exactly `<company relay URL>/ws/<company_id>`, or that with the
call's secret `?t=<64 lowercase hex>`, and `signature` is the valid `X-Twilio-Signature`
for it. The API key never leaves Odoo.

### `voiceml_relay_start(call_sid, company_id)` → object

Refuses unless the call is an agent call of that company that has not ended and has no
final outcome (`disconnected` is not one), the agent is active and the company's
language model settings are complete. Refuses while another session holds the call.
Refuses a session whose secret (context `voiceml_relay_binding`) is not the call's:
"This relay session is not for this call." A call logged before the upgrade to
20.0.2.73.0 is exempt. Starts the recording when the agent records calls; a session that
starts again for the same call does not ask for a second recording. Returns, with
`session`, the id, when one was sent:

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
    "voice_host": "…",
    "relay_attributes": "*",
    "provider_attributes": "per_call",
    "send_digits": true,
    "language_switch": true,
    "recording_beep": false,
    "video_calls": false,
    "sip_devices": false,
    "media_hosts": ["…"]
  }
}
```

`profile` is the company's whole [provider profile](provider-profiles.md). `context` is
empty when the call has no contact. On an inbound call the contact is the one matched to
the caller's number; on an outbound agent call it is the contact the call was placed
for. A reconnect with the same provider session returns its checkpoint as `state`, plus
the last visible `transcript` and `summary` as a fallback for older connectors.

### `voiceml_relay_state(call_sid, state)` → boolean

Checkpoints the current socket's logical provider session. The state contains the model
history, cumulative transcript and summary, turn count, maximum turns and the absolute
call deadline. It is accepted only from the current socket for the same provider
`sessionId`, and is bounded to 500,000 JSON characters. A later reconnect returns this
checkpoint in `voiceml_relay_start`'s `state` field. The relay treats checkpoint failure
as best-effort; the call and its final result delivery continue.

### `voiceml_relay_tool(call_sid, name, args)` → object

Runs one tool for that call. Refuses a call that has ended or has a final outcome, a
session that does not hold the call, a tool that is not enabled on the call's agent or
not allowed by the provider profile, and arguments that do not match the tool's schema.
Results are in [AI voice agents](ai-agents.md#tools). A refusal's message is returned in
the error response, and the relay passes it on to the model.

### `voiceml_relay_finish(call_sid, transcript, summary, outcome)` → true

Stores the transcript (up to 200,000 characters), the summary (up to 10,000) and the
outcome (one of the nine outcome values) on the call. An outcome already recorded by the
provider's callbacks (`machine`, `error`) is kept. It is stored once, from the session
that holds the call; a repeated, late or foreign delivery changes nothing, even when the
first one carried an empty transcript. After a `disconnected` session, a different
logical session's transcript and summary are appended. A reconnect of the same provider
session sends the cumulative conversation and replaces the disconnected checkpoint.

Errors are returned as JSON-2 error responses; the relay treats any non-200 answer as a
refusal.
