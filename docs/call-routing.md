# Call routing

This page follows each kind of call from the first webhook to the last. The exact inputs
and outputs of every route are in the [Webhook reference](webhooks.md).

All examples use `https://odoo.example.com` as Odoo's base URL.

## Inbound call to a number

The provider calls the number's Voice URL, `/voiceml/webhook/number`. Odoo looks up the
number by the `To` parameter within the company and branches on its destination.

```mermaid
flowchart TD
    A[POST /voiceml/webhook/number] --> B{Destination}
    B -- user --> H{Within business hours?}
    H -- yes --> C[Log the call, then Dial the user]
    H -- no --> I[Closed message, or the user's voicemail]
    B -- app --> D[Render the app]
    B -- agent --> E[Log the call, then Connect to the relay]
    B -- menu --> G[Log the call, then Gather a key]
    B -- ring group --> J[Log the call with its members, then Dial them all]
    B -- none or unknown number --> F[Say sorry, Hangup]
```

A number has at most one destination. When the number has **Create a Record From Calls**
on, the call is also linked to a new record of the number's target model, whatever the
destination; see [Records from calls](#records-from-calls).

### To a user

Odoo logs the call (inbound, with the user) and answers:

```xml
<?xml version='1.0' encoding='utf-8' ?>
<Response>
  <Dial timeout="20" action="https://odoo.example.com/voiceml/webhook/dial/7">
    <Number
      url="https://odoo.example.com/voiceml/webhook/screen/7"
    >+15551234567</Number>
  </Dial>
</Response>
```

When the number has **Record User Calls** on, the `<Dial>` also carries
`record="record-from-answer"` and a `recordingStatusCallback` pointing at
`/voiceml/webhook/recording`.

- `timeout` is the user's ring timeout.
- `<Number url>` is present only when the user has **Screen Calls** on.
- No `callerId` is set, so the user sees the original caller's number.
- With **Ring VoiceML Browser**, Odoo adds a `<Sip>` destination for the user's mapped
  extension in this company. Screening uses the same `url` on both legs. Without a
  VoiceML Phone, only the extension rings. Without either destination Odoo returns the
  voicemail document.
- On a Twilio company with the `voiceml_twilio_inbound` add-on, a user with **Ring
  Twilio Browser** is also dialled as `<Client>` with their identity, or only that way
  without a VoiceML Phone. Screening carries the same `url` on both. See
  [Twilio browser phone](twilio-browser-phone.md).

### Business hours

When the number has **Answer Within Hours** on, the schedule is checked before anything
else in the user branch, in the number's timezone:

- Each weekday has an opening and a closing hour. Equal hours mean closed all day.
- A day whose closing hour is earlier than its opening hour closes after midnight: it is
  open from the opening hour to midnight, and the next morning up to the closing hour.
- A **holiday** replaces the weekday's hours for its date, taken in the number's
  timezone: closed all day, or open between its own hours. A date has one holiday. A
  holiday without hours has no evening that runs past midnight.
- Outside the schedule the answer is `<Say>` with the **Message When Closed** and
  `<Hangup/>`, or the user's voicemail document when **When Closed** is set to
  voicemail.
- Because the schedule comes first, a closed number plays its message even when its user
  has no VoiceML Phone.

The schedule applies only to a number's **Ring User**. It is not checked for apps,
agents, ring groups, menus, or a transfer from an agent.

### To a menu

Odoo logs the call, then answers with `<Gather numDigits="1">`: the welcome message plus
"Press N for ..." per option. The gather waits for the menu's **Gather Timeout** (1 to
30 seconds, default 5) and posts the key to `/voiceml/webhook/menu/<menu_id>`.

| Key pressed                                        | Odoo answers                                                                                                     |
| -------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| An option that dials a user                        | The same document as a call to that user (screening, ring timeout, voicemail). The user becomes the call's user. |
| An option that dials a number                      | `<Dial><Number>` to that number                                                                                  |
| An option that opens a menu                        | That menu's `<Gather>`                                                                                           |
| An option that hangs up                            | `<Hangup/>`                                                                                                      |
| An option whose submenu belongs to another company | "Sorry, this option is not available." and `<Hangup/>`                                                           |
| A key with no option                               | The invalid message, then the menu again                                                                         |

Each key can be used once in a menu, and an option's user and submenu must belong to the
menu's company; both are checked when the menu is saved. A user reached through a menu
owns the call from then on: it is in their call list, and a voicemail left for them
notifies them. The number's **Record User Calls** and business hours do not apply to a
user reached through a menu.

### To an extension (SIP)

A SIP call to `sip:<extension>@<domain>` reaches the domain's voice URL
(`/voiceml/webhook/sip`). Odoo finds the credential with that username and domain and
rings its user's extension with `<Dial><Sip>`, with the user's ring timeout and
voicemail fallback. The `<Dial>` action is the same `/voiceml/webhook/dial/<user_id>` as
for a call to the user's phone. A `To` address that carries a port or parameters
(`sip:101@sip.example.com:5060;transport=tls`) is accepted. An unknown extension, or one
without a user, hangs up. The domain must have **Route Calls** pushed for its SIP calls
to reach Odoo.

Direct SIP calls do not require **Ring VoiceML Browser**.

### To a ring group

A number can ring several users at once, ten at most. Odoo logs the call and records the
group's members on it, then dials one `<Number>` per member who has a VoiceML Phone
(each with their own screening) for the group's **Rings For** seconds (5 to 600, default
20). The first to answer takes the call. When nobody answers, or no member has a phone,
the caller hears the group's voicemail greeting and leaves one message.

Because the members are stored on the call, each of them can read the call and play its
voicemail, and each is notified of the voicemail.

### Screening

When the user picks up, the provider fetches the `<Number url>` on the user's leg before
it bridges the two parties.

```mermaid
sequenceDiagram
    participant C as Caller
    participant P as Provider
    participant O as Odoo
    participant U as User's phone
    P->>U: rings
    U-->>P: answers
    P->>O: POST /voiceml/webhook/screen/7 (no Digits)
    O-->>P: Gather 1 digit: "Call from Jane Doe. Press 1 to accept."
    U->>P: presses 1
    P->>O: POST /voiceml/webhook/screen/7 (Digits=1)
    O-->>P: empty Response
    P-->>C: bridged to the user
```

- The prompt names the contact matched to the parent call, or the caller's number, or
  "an unknown number".
- Any other key, or ten seconds without a key, ends the user's leg with `<Hangup>`.
- An empty `<Response>` ends the screening document, and the provider connects the call.

### When the dial ends

When `<Dial>` finishes, the provider posts to its `action`,
`/voiceml/webhook/dial/<user_id>`. The same action serves a `<Dial><Number>` to the
user's phone, a `<Dial><Sip>` to their extension, a user reached through a menu and a
transfer from an agent.

| Result                                                          | Odoo answers         |
| --------------------------------------------------------------- | -------------------- |
| `DialCallStatus` is `no-answer`, `busy` or `failed`             | The user's voicemail |
| `DialBridged` is `false` (answered, but screening was declined) | The user's voicemail |
| anything else                                                   | `<Hangup>`           |

### Voicemail

```xml
<Response>
  <Say>Please leave a message after the tone.</Say>
  <Record
    maxLength="120"
    action="https://odoo.example.com/voiceml/webhook/voicemail"
    recordingStatusCallback="https://odoo.example.com/voiceml/webhook/voicemail"
  />
</Response>
```

When the company has **Transcribe Voicemail** on, `<Record>` also carries
`transcribe="true"` and a `transcribeCallback` pointing at
`/voiceml/webhook/transcription`. The provider posts the text there when the
transcription is completed, and Odoo stores it on the call as the voicemail transcript;
the first transcription of a call wins.

The same route receives two requests:

- The `<Record>` **action**, when the caller stops: Odoo answers "Thank you, goodbye."
  and hangs up.
- The **recording status callback**: when `RecordingStatus` is `completed`, Odoo stores
  the Recording SID on the call, schedules the download and notifies the user the call
  was for, or every member of the ring group. It answers `204`.

### To an app

Odoo renders the app with the request's parameters and returns the result. An app route
creates no call record itself; the call is logged when its status callback arrives. The
exception is a number with **Create a Record From Calls** on: the call is then logged at
once, so that the record can be linked to it.

### To an agent

Odoo logs the call with the agent, then answers:

```xml
<Response>
  <Connect action="https://odoo.example.com/voiceml/webhook/agent/3/done">
    <ConversationRelay
      url="wss://relay.example.com/ws/1"
      language="en-US"
      welcomeGreeting="Hello, you are speaking with an AI assistant. How can I help you?"
      dtmfDetection="true"
    />
  </Connect>
</Response>
```

`voice` is added when the agent has one. `url` and `dtmfDetection` are always sent;
every other attribute is sent only when the [provider profile](provider-profiles.md)
allows it, which for `interruptible`, `speechTimeout`, `ttsProvider` and
`transcriptionProvider` means the Twilio profile. If the agent is archived, the company
has no Relay URL, or the call cannot be logged, the caller hears "Sorry, this call
cannot be connected."

What happens during the session is described in [AI voice agents](ai-agents.md).

### When the agent session ends

The provider posts to the `<Connect>` action, `/voiceml/webhook/agent/<agent_id>/done`,
with `HandoffData` set to whatever the relay sent in its `end` message.

```mermaid
flowchart TD
    A[POST /voiceml/webhook/agent/3/done] --> B{HandoffData}
    B -- "action transfer, user_id N,<br/>N is a handoff target with a phone" --> C[Dial that user, with screening and voicemail]
    B -- "action hangup, missing,<br/>malformed or not allowed" --> D[Say goodbye, Hangup]
```

- `HandoffData` must be a JSON object with `action` (`transfer` or `hangup`) and, for a
  transfer, an integer `user_id`. Unknown keys make it invalid.
- A transfer is honoured only to a user who is one of that agent's handoff targets,
  belongs to the company and has a VoiceML Phone. Anything else is treated as a hang-up.
- `SessionStatus=failed` sets the call's outcome to `error`, unless an outcome is
  already recorded.
- If the agent is archived or unknown, or the call is not a call of that agent, the
  answer is the goodbye and `<Hangup/>`, whatever `HandoffData` says.
- A transferred call does not go through the number's business hours or recording.

## Click-to-call

The user presses **Call** on a phone field. The button first offers the number to the
user's browser phone. If the phone is registered and can dial the number, the call is
placed from the browser; see
[Calls from the browser phone](#calls-from-the-browser-phone). Otherwise Odoo places a
callback: one outbound call to the **user's own phone**, from a company number, with
inline markup.

```mermaid
sequenceDiagram
    participant U as User
    participant O as Odoo
    participant P as Provider
    participant D as Destination
    U->>O: clicks Call
    O->>P: calls.create(To=user's phone, From=company number, Twiml, StatusCallback)
    O->>O: create voiceml.call (outbound)
    P->>U: rings the user's phone
    U-->>P: answers
    Note over P,U: with screening: "Press 1 to place your call."
    U->>P: presses 1
    P->>O: POST /voiceml/webhook/screen/7 (Digits=1)
    O-->>P: Dial callerId=user's caller ID, Number=destination
    P->>D: rings the destination
```

- Without screening the inline markup is the `<Dial>` itself, so the destination is
  dialled as soon as the user answers.
- The destination is formatted to E.164 with the company's country as the default
  region.
- The `From` of the first leg is the company's first number that is not ignored.
- The caller ID shown to the destination is the user's Outgoing Caller ID, but only
  while it is validated and belongs to the current company. Otherwise it is the
  company's validated default. With neither, the call is refused.

## Calls from the browser phone

The browser phone is a SIP client in the web client. It registers on the user's SIP
domain and places calls itself; Odoo is not in the call path.

1. The phone asks Odoo for the number to dial (`res.users.voiceml_dial_number`): a phone
   number is returned in E.164 form, formatted from the company's country; an extension
   of up to six digits is returned as it is; anything else is refused. An entry
   containing `*` or `#` is dialled as typed without asking.
2. If the request came from the **Call** button and the number was refused, the button
   falls back to the callback above.
3. The phone sends the SIP `INVITE`.
4. For a destination in `+`E.164 form, the phone then tells Odoo the SIP Call-ID
   (`voiceml.call.action_track_browser_call`). Odoo queues the call in
   `voiceml.browser.call`.

A queued call enters the call log only after the provider confirms it:

- Queuing is refused unless the company's provider is VoiceML and the user has an
  extension. On Twilio, and for calls to extensions, nothing is logged.
- A scheduled job asks the provider for the call. A call that has ended, and whose
  account, direction, destination and origin match what was queued, is logged as an
  outbound call of that user with its status and duration. Anything that does not match
  is dropped.
- A call the provider does not know yet is asked for again after 2, 4, 8 … minutes, up
  to 60 minutes between attempts, for up to two days. Then it is dropped.
- A user can have at most 20 calls waiting. A further one is refused with "Too many of
  your browser calls are waiting to be confirmed. Try again in a few minutes."; the call
  itself is not affected.

A blind transfer from the phone is a SIP `REFER`. When the other side accepts it, the
phone ends its own leg; when it refuses, the call continues.

On a Twilio company the browser phone is not a SIP client. With the
`voiceml_twilio_phone` add-on, Odoo authorises each call before it starts, Twilio dials
the destination, and the call is logged from Twilio's call events:
[Twilio browser phone](twilio-browser-phone.md).

## Outbound agent call

A user presses **AI Call** on a contact, or code calls
`partner.voiceml_agent_call(agent)`.

Checks, in order: the user is a VoiceML user and can read the contact and the agent; the
agent is active and belongs to the current company (and the contact is not restricted to
another company); consent is complete and not revoked; the current time is inside the
agent's calling window; the contact has a valid phone number; a caller ID or number and
an `https` base URL exist.

Then Odoo creates the call with:

| Parameter                | Value                                               |
| ------------------------ | --------------------------------------------------- |
| `To`                     | The contact's phone in E.164                        |
| `From`                   | The default caller ID, else the first usable number |
| `Twiml`                  | The agent's `<Connect>` document                    |
| `StatusCallback`         | `/voiceml/webhook/call-status`, `POST`              |
| `StatusCallbackEvent`    | `answered`, `completed`                             |
| `MachineDetection`       | `Enable`                                            |
| `AsyncAmd`               | `true`                                              |
| `AsyncAmdStatusCallback` | `/voiceml/webhook/amd`, `POST`                      |
| `TimeLimit`              | The agent's maximum call duration                   |

The call record is created with the contact the call was placed for, so the agent's
tools act on that contact even if another contact has the same number.

Detection runs in the background while the agent starts. When the provider posts a
verdict whose `AnsweredBy` starts with `machine` or equals `fax`, Odoo sets the outcome
to `machine` and ends the call through the REST API.

## Call status

`/voiceml/webhook/call-status` receives the provider's status callbacks.

- The status only moves forward: `queued` → `initiated` → `ringing` → `in-progress` → a
  final status (`completed`, `busy`, `failed`, `no-answer`, `canceled`). A callback that
  would move it backwards, or repeat it, changes nothing.
- On a final status Odoo stores the end time and `CallDuration`, and adds the one-line
  note to the contact.
- A callback for a Call SID Odoo does not know creates the call only when it is an
  inbound call to one of the company's numbers. Otherwise it is logged and ignored.

## Records from calls

A call can be linked to one business record of its number's **Target Model**.

- **Automatically.** With **Create a Record From Calls** on, every inbound call to the
  number creates a record, for every destination: user, app, agent, ring group or menu.
- **By hand.** **Create Record** on a call creates the record under the user's own
  access rights. The number is the one the call ran on: the called number of an inbound
  call, the presented number of an outbound call.

An inbound call's record is named "Call from _caller_"; an outbound call's, "Call to
_callee_". When the other party matches no contact, a contact is created with the number
as its name and linked to both the call and the record. A call is linked once: **Create
Record** on a linked call opens the linked record.

## Prices

With **Fetch Call Prices** on, a job reads the price of completed calls every five
minutes, 50 per company and run, the least-polled first. The provider prices a call some
time after it ends, so a call is polled until a price arrives, at most 12 times. A call
the provider no longer knows, or one that ended more than seven days ago without a
price, is given up.

## Recordings

1. A recording status callback (`/voiceml/webhook/recording` for agent calls and for
   user calls recorded with **Record User Calls**, `/voiceml/webhook/voicemail` for
   voicemail) stores the Recording SID and triggers the download job at once.
2. The job fetches the audio through the SDK and attaches it to the call as
   `recording-<Call SID>.wav` or `voicemail-<Call SID>.wav`.
3. A failed download is tried again on the next runs, five times in all. After that, or
   when the provider says the file is gone, or when the file is larger than
   `voiceml_connector.max_recording_bytes`, that audio is marked as skipped and the form
   shows **Listen**, which plays it from the provider through
   `/voiceml/audio/<call id>/<kind>` for users who can read the call.

A call's recording and its voicemail are handled independently: each has its own retry
count and its own skipped mark, so a voicemail that cannot be fetched does not hold back
the recording. **Listen** plays whichever of the two is missing.

A `voiceml_connector.max_recording_bytes` that is not a positive number is ignored: the
default of 50 MB applies and a warning is logged.

Agent calls (when the agent has **Record Calls** on), calls routed to a user (when the
number has **Record User Calls** on) and voicemail are recorded. The stored recording of
a user call can then be transcribed and summarised; see
[Recorded-call analysis](configuration.md#10-recorded-call-analysis).

## Caller ID verification

1. **Verify by Call** asks the provider to call the external number and returns a
   validation code, shown on the form.
2. The person answering enters the code on the phone.
3. The provider posts the result to `/voiceml/webhook/caller-id?caller_id=<id>`.
   `VerificationStatus=success` with a valid `OutgoingCallerIdSid` marks the entry
   validated; `failed`, or `success` without a valid SID, marks it failed. Any other
   status is ignored. Only an entry that is waiting for a result can change.
