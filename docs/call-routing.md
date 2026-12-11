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
    B -- user --> C[Log the call, then Dial the user]
    B -- app --> D[Render the app]
    B -- agent --> E[Log the call, then Connect to the relay]
    B -- none or unknown number --> F[Say sorry, Hangup]
```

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
- A user with no VoiceML Phone gets the voicemail document straight away.

### To a menu

A menu answers with `<Gather>`: the welcome message plus "Press N for ..." per option,
and re-prompts (with the invalid message) on a bad key. A key dials a user, dials a
number, opens a submenu or hangs up.

### To an extension (SIP)

A SIP call to `sip:<extension>@<domain>` reaches the domain's voice URL
(`/voiceml/webhook/sip`). Odoo finds the credential with that username and domain and
rings its user's extension with `<Dial><Sip>`, with the user's ring timeout and
voicemail fallback. An unknown extension hangs up. The domain must have **Route Calls**
pushed for its SIP calls to reach Odoo.

### To a ring group

A number can ring several users at once. Odoo dials one `<Number>` per member (each with
their own screening) and the first to answer takes the call; when nobody answers the
caller hears the group's voicemail greeting and leaves one message.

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
`/voiceml/webhook/dial/<user_id>`.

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

The same route receives two requests:

- The `<Record>` **action**, when the caller stops: Odoo answers "Thank you, goodbye."
  and hangs up.
- The **recording status callback**: when `RecordingStatus` is `completed`, Odoo stores
  the Recording SID on the call, schedules the download and notifies the user the call
  was for. It answers `204`.

### To an app

Odoo renders the app with the request's parameters and returns the result. An app route
creates no call record itself; the call is logged when its status callback arrives.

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

`voice` is added when the agent has one. `interruptible`, `speechTimeout`, `ttsProvider`
and `transcriptionProvider` are added only when the
[provider profile](provider-profiles.md) allows them. If the agent is archived, the
company has no Relay URL, or the call cannot be logged, the caller hears "Sorry, this
call cannot be connected."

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

## Click-to-call

The user presses **Call** on a phone field. Odoo places one outbound call to the
**user's own phone**, from a company number, with inline markup.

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
- The `From` of the first leg is the company's first number that is not ignored. The
  caller ID shown to the destination is the user's Outgoing Caller ID, or the company
  default.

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

## Recordings

1. A recording status callback (`/voiceml/webhook/recording` for agent calls,
   `/voiceml/webhook/voicemail` for voicemail) stores the Recording SID and triggers the
   download job at once.
2. The job fetches the audio through the SDK and attaches it to the call as
   `recording-<Call SID>.wav` or `voicemail-<Call SID>.wav`.
3. A failed download is tried again on the next runs, five times in all. After that, or
   when the provider says the file is gone, or when the file is larger than
   `voiceml_connector.max_recording_bytes`, the call is marked and the form shows
   **Listen**, which streams the audio from the provider through
   `/voiceml/audio/<call id>/<kind>` for users who can read the call.

Only agent calls (when **Record Calls** is on) and voicemail are recorded. Ordinary
calls between a caller and a user are not.

## Caller ID verification

1. **Verify by Call** asks the provider to call the external number and returns a
   validation code, shown on the form.
2. The person answering enters the code on the phone.
3. The provider posts the result to `/voiceml/webhook/caller-id?caller_id=<id>`.
   `VerificationStatus=success` with a valid `OutgoingCallerIdSid` marks the entry
   validated; anything else marks it failed. Only an entry that is waiting for a result
   can change.
