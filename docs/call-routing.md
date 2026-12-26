# Call routing

For the administrator designing a number's route, and the developer tracing a call.
Before: [Configuration](configuration.md). Next: [Webhook reference](webhooks.md) and
[Data model](data-model.md).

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
    B -- queue --> Q[Log the call, then Enqueue]
    B -- none or unknown number --> F[Say sorry, Hangup]
```

A number has at most one destination. When the number has **Create a Record From Calls**
on, the call is also linked to a new record of the number's target model, whatever the
destination; see [Records from calls](#records-from-calls).

A call into a SIP domain or from a BYOC trunk reaches Odoo only when the domain's
**Voice URL** points at `/voiceml/webhook/sip` (set by **Route Calls to Odoo**);
otherwise the provider asks the URL entered on the domain or trunk directly. Calls to a
user ring their preferred SIP extension alongside their phone and browser, with VoiceTel
and with Twilio. See [SIP](sip.md#domains).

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
- No `callerId` is set, so the called party sees the provider's default caller ID. A
  [call to a colleague](#to-a-colleague) from the browser phone, which has no number of
  its own, sets `callerId` to the caller's caller ID.
- With **Ring Browser Phone**, in a company whose browser phone is set up, Odoo adds a
  `<Client>` leg with the user's browser identity before the `<Number>`. Screening uses
  the same `url` on both legs, and the first to answer takes the call. Without a VoiceML
  Phone, only the browser rings. Without either destination Odoo returns the voicemail
  document. This is the same on both providers; see
  [Browser phone](browser-phone.md#calls-to-a-user).
- While the user's **Do Not Disturb Until** is in the future, Odoo returns the voicemail
  document at once, after the business-hours check below, and nothing rings.
- A user who is archived, is not an internal user or no longer belongs to the number's
  company is not rung: the caller hears "Sorry, this number cannot take calls right
  now." and `<Hangup/>`, and the call is not logged.

### Do Not Disturb

A user whose **Do Not Disturb Until** is in the future cannot be rung, on any route:

| Route                                                                         | While Do Not Disturb is in force                                                  |
| ----------------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| A number routed to the user, a menu option that dials them                    | The user's voicemail; a closed number's business hours come first                 |
| A ring group                                                                  | The user is left out; with no other member who can be rung, the group's voicemail |
| A transfer to them from the browser phone, or a call to them from a colleague | Refused with "This colleague cannot take a call right now."                       |
| An agent's handoff to them                                                    | Refused, as for a target who cannot be rung                                       |
| Their browser phone                                                           | Not rung                                                                          |

A time in the past is no longer in force. The user sets it in their preferences, or for
an hour from the browser phone; see [Browser phone](browser-phone.md#do-not-disturb).

### Business hours

When the number has **Answer Within Hours** on, the schedule is checked before anything
else in the user branch, in the number's timezone:

- Each weekday has an opening and a closing hour. Equal hours mean closed all day.
- A day whose closing hour is earlier than its opening hour closes after midnight: it is
  open from the opening hour to midnight, and the next morning up to the closing hour.
- A **holiday** replaces the weekday's hours for its date, taken in the number's
  timezone: closed all day, or open between its own hours. A date has one holiday. A
  holiday without hours has no evening that runs past midnight. The evening before a
  holiday still owns the early hours it runs into: a Dec 24 open 18:00-02:00 answers at
  01:00 on a closed Dec 25.
- Outside the schedule the answer is `<Say>` with the **Message When Closed** and
  `<Hangup/>`, or the user's voicemail document when **When Closed** is set to
  voicemail.
- Because the schedule comes first, a closed number plays its message even when its user
  has no VoiceML Phone.

The schedule applies only to a number's **Ring User**, and to a queue's **Fallback
User** when a queue on that number falls back. It is not checked for apps, agents, ring
groups, menus, a transfer from an agent, or a transfer or a colleague's call from the
browser phone.

### To a menu

Odoo logs the call, then answers with `<Gather numDigits="1">`: the welcome message plus
"Press N for ..." per option, in the company's
[spoken language](configuration.md#spoken-language). The gather waits for the menu's
**Gather Timeout** (1 to 30 seconds, default 5) and posts the key to
`/voiceml/webhook/menu/<menu_id>`. After it comes a `<Redirect>` to
`/voiceml/webhook/menu/<menu_id>/silent/<n>`, which the provider follows only when no
key was pressed.

![A menu with its greeting and four options](images/menu.png)

| Key pressed                                                                                   | Odoo answers                                                                                                                                                |
| --------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| An option that dials a user                                                                   | The same document as a call to that user (screening, ring timeout, voicemail). The user becomes the call's user.                                            |
| An option that dials a number                                                                 | `<Dial><Number>` to that number, with the provider's default caller ID. Busy, unanswered or failed: "Sorry, that number did not answer." and the menu again |
| An option that opens a menu                                                                   | That menu's `<Gather>`                                                                                                                                      |
| An option that hangs up                                                                       | `<Hangup/>`                                                                                                                                                 |
| An option whose submenu belongs to another company                                            | "Sorry, this option is not available." and `<Hangup/>`                                                                                                      |
| An option whose user is archived, is not an internal user or no longer belongs to the company | "Sorry, this option is not available." and `<Hangup/>`                                                                                                      |
| A key with no option, or an option whose user was deleted (no longer announced)               | The invalid message, then the menu again                                                                                                                    |
| No key before the timeout                                                                     | The menu again; after the third time, "Goodbye." and `<Hangup/>`                                                                                            |

Each key can be used once in a menu, and an option's user and submenu must belong to the
menu's company; both are checked when the menu is saved. A menu that an option opens
cannot be deleted, and a menu or an app cannot move to another company while a number
answers with it. A user reached through a menu owns the call from then on: it is in
their call list, and a voicemail left for them notifies them. The number's **Record User
Calls** and business hours do not apply to a user reached through a menu.

### To a ring group

A number can ring several users at once, ten at most. Odoo logs the call and records the
group's members on it, then dials, in one `<Dial>`, a `<Client>` for each member with
**Ring Browser Phone**, a `<Sip>` for a preferred extension and a `<Number>` for each
member with a VoiceML Phone (each with their own screening), for the group's **Rings
For** seconds (5 to 600, default 20). Both providers ring at most ten of these at once,
whatever their kind, and refuse more: every member who can be rung gets a first leg
(browser phone, else extension, else phone), and their other legs fill what room is
left. A member in Do Not Disturb, or with nothing to ring, is not rung. The first to
answer takes the call. When nobody answers, or no member can be rung, the caller hears
the group's voicemail greeting and leaves one message.

![The form of a number that rings a group of three users](images/number-routing.png)

Because the members are stored on the call, each of them can read the call and play its
voicemail, and each is notified of the voicemail, also a member who was not rung (in Do
Not Disturb, or with nothing to ring).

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

- The prompt names the contact matched to the parent call, or the caller's number (on an
  internal call, the user who called; on a call Odoo placed, the party called), or "an
  unknown number".
- Any other key, or ten seconds without a key, ends the user's leg with `<Hangup>`.
- An empty `<Response>` ends the screening document, and the provider connects the call.

### When the dial ends

When `<Dial>` finishes, the provider posts to its `action`,
`/voiceml/webhook/dial/<user_id>`. The same action serves a `<Dial>` to the user's
phone, to their browser (`<Client>`) or to both, a user reached through a menu, a
transfer from an agent, and a transfer to a colleague or a call to a colleague from the
browser phone. On an [internal call](#to-a-colleague) it also writes `DialCallStatus`
and `DialCallDuration` to the call, which has no leg events of its own.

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
  the Recording SID on the call, schedules the download and notifies the first that
  applies:
  1. the user the call was transferred to, by an agent or from the browser phone;
  2. the colleague an internal call rang;
  3. the user the call was for;
  4. every member of the ring group.

  It answers `204`.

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
      url="wss://relay.example.com/ws/1?t=…"
      language="en-US"
      welcomeGreeting="Hello, you are speaking with an AI assistant. How can I help you?"
      dtmfDetection="true"
      applicationReconnect="true"
    />
  </Connect>
</Response>
```

`?t=` is the call's own secret (`relay_binding`): the relay passes it back to Odoo when
the session starts, and Odoo refuses a session whose secret is not the call's.

`voice` is added when the agent has one. `url` and `dtmfDetection` are always sent;
every other attribute is sent only when the [provider profile](provider-profiles.md)
allows it. `applicationReconnect="true"` asks the provider to reconnect a dropped
ConversationRelay socket within the same call. `interruptible` and `speechTimeout` are
sent when `relay_attributes` honours them; `ttsProvider` and `transcriptionProvider` are
sent when the profile is `per_call`, as both default profiles are. If the agent is
archived, the company has no Relay URL, or the call cannot be logged, the caller hears
"Sorry, this call cannot be connected."

What happens during the session is described in [AI voice agents](ai-agents.md).

### When the agent session ends

The provider posts to the `<Connect>` action, `/voiceml/webhook/agent/<agent_id>/done`,
with `HandoffData` set to whatever the relay sent in its `end` message.

```mermaid
flowchart TD
    A[POST /voiceml/webhook/agent/3/done] --> B{HandoffData}
    B -- "action transfer, user_id N,<br/>N is a handoff target with a phone<br/>or the browser phone" --> C[Dial that user, with screening and voicemail]
    B -- "action hangup, missing,<br/>malformed or not allowed" --> D[Say goodbye, Hangup]
```

- `HandoffData` must be a JSON object with `action` (`transfer` or `hangup`) and, for a
  transfer, an integer `user_id`. Unknown keys make it invalid.
- A transfer is honoured only to a user who is one of that agent's handoff targets,
  belongs to the company, can be rung there (a VoiceML Phone or **Ring Browser Phone**)
  and is not in Do Not Disturb. Anything else is treated as a hang-up.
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

A user with a **VoiceML Phone** can also choose, in the browser phone's panel, to place
their calls from that phone; see
[Calls from your phone](browser-phone.md#calls-from-your-phone). The browser phone then
does not take the **Call** button's number, so the button places this callback, and the
panel places the numbers dialled in it the same way
(`voiceml.call.action_click_to_call`).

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

The browser phone runs the provider's RTC SDK in the web client, the same way on both
providers. Every call it places goes through the company's TwiML App, whose Voice URL is
this Odoo, so Odoo authorises each call before it starts and the provider dials the
destination. See [Browser phone](browser-phone.md).

```mermaid
sequenceDiagram
    participant B as Browser
    participant O as Odoo
    participant P as Provider
    participant D as Destination
    B->>O: voiceml_dial_number(number)
    O-->>B: E.164 number
    B->>O: action_browser_call(number, lead)
    O-->>B: single-use ticket
    B->>P: device.connect(To, Ticket)
    P->>O: POST /voiceml/webhook/phone/app (Ticket, From=client:identity)
    O-->>P: Dial callerId answerOnBridge, Number statusCallback
    P->>D: rings the destination
    P->>O: POST /voiceml/webhook/phone/status (initiated, completed)
    P->>O: POST /voiceml/webhook/phone/dial (DialCallStatus)
```

1. The phone asks Odoo for the number to dial (`res.users.voiceml_dial_number`): a phone
   number is returned in E.164 form, formatted from the company's country; anything else
   is refused. The panel dials phone numbers, and colleagues by name; see
   [To a colleague](#to-a-colleague).
2. If the request came from the **Call** button and the number was refused, the phone is
   not ready, or the user places their calls from their own phone, the button falls back
   to the callback above.
3. `voiceml.call.action_browser_call` checks the user, the caller ID and the record the
   call was placed from, and answers with a ticket that lives two minutes.
4. The provider asks `/voiceml/webhook/phone/app`. Odoo answers from the ticket alone
   and hangs up unless the ticket is fresh and unused and the request comes from the
   ticket's user. The number the browser sent is ignored.
5. The leg to the destination is logged as an outbound call of the user when the
   provider first reports it, with the caller ID as **From**. Its status and duration
   follow the provider's events to the end of the leg, also when it was held or
   transferred; the `<Dial>` action finishes the record should an event have gone
   missing.

### To a colleague

The same on both providers. The user picks a colleague in the panel, and the browser
places an internal call.

```mermaid
sequenceDiagram
    participant B as Browser
    participant O as Odoo
    participant P as Provider
    participant U as Colleague
    B->>O: action_browser_call(False, False, colleague)
    O-->>B: single-use ticket
    B->>P: device.connect(To=colleague, Ticket)
    P->>O: POST /voiceml/webhook/phone/app (Ticket, From=client:identity)
    O-->>P: the colleague's Dial, callerId
    P->>U: rings their browser phone and VoiceML Phone
    P->>O: POST /voiceml/webhook/dial/<colleague> (DialCallStatus)
    P->>O: POST /voiceml/webhook/call-status (the browser leg's status)
```

1. `action_browser_call` refuses a colleague who is not an active internal user of the
   company with the VoiceML User group, who is the user, who cannot be rung there, or
   whose Do Not Disturb is in force: "This colleague cannot take a call right now."
2. The browser sends `To=colleague`: the platform routes the call by the token's
   application, and Odoo reads the ticket alone.
3. Odoo logs the call once, as an **Internal** call under the browser leg's Call SID,
   with the user as **User** and the colleague as **Colleague**, and no number or
   contact.
4. It answers with the same document as a call to the colleague (see
   [To a user](#to-a-user)), with `callerId` the caller's caller ID: the user's own
   validated one or the company's default. The colleague's screening, ring timeout,
   voicemail and missed-call notice apply; business hours and **Record User Calls** do
   not. Under the company's **Always** recording policy the `<Dial>` records the call,
   with the callback `/voiceml/webhook/phone/recording/<id>`; see
   [Recording](browser-phone.md#recording).
5. The status and duration come from the `<Dial>` action and from the TwiML App's status
   callback to `/voiceml/webhook/call-status`, which **Route Browser Calls to Odoo**
   sets.

A voicemail left on an internal call is the colleague's. Both users may read the call.

### Hold and resume

The panel holds a call in one of two ways, chosen by the SDK of the call.

**On VoiceML, in the call.** The VoiceML RTC SDK (from 0.4.1) offers `call.hold()`. The
panel uses it: the SDK sends a re-INVITE whose media is `sendonly`, the browser stops
sending audio, and the other party may hear the platform's hold music. The same browser
call stays up, and resuming sends a re-INVITE with `sendrecv`. A change the platform
refuses leaves the call as it was. Odoo's server is not involved, and no route below is
used. The panel may keep the held call aside as a second line while the user takes or
places another call; see [Browser phone](browser-phone.md#two-lines).

**On Twilio, in a hold queue.** Twilio's Voice SDK has no hold, and the same applies to
any SDK without `call.hold()`. Odoo puts **the other party's leg** in a queue named
after the user's browser identity, with a REST call update, and the browser leg ends.
Resuming is a new call from the browser that dials that queue.

```mermaid
sequenceDiagram
    participant B as Browser
    participant O as Odoo
    participant P as Provider
    participant R as Other party
    B->>O: action_browser_hold(browser leg)
    O->>P: POST /Calls/other leg, Twiml=Enqueue identity
    P-->>B: the browser leg ends
    loop about every 20 seconds
        P->>O: POST /voiceml/webhook/phone/hold/5
        O-->>P: Say "Please hold.", Pause 20
        P-->>R: "Please hold."
    end
    B->>O: action_browser_resume(5)
    O-->>B: resume ticket
    B->>P: device.connect(Ticket)
    P->>O: POST /voiceml/webhook/phone/app
    O-->>P: Dial, Queue identity
    P-->>R: bridged back to the browser
```

- **Which leg.** On an outbound call, the leg Odoo dialled. On an inbound call, the
  caller's leg, after Odoo has checked with the provider that the browser leg is a live
  child call to this user's identity. A user controls only their own calls.
- **End.** **End** in the panel completes the held party's call through the REST API.
- **Too long.** After 15 minutes the wait URL answers `<Leave/>`, and the queue's
  action, `/voiceml/webhook/phone/held/<id>`, decides what follows: a caller (inbound)
  reaches the user's voicemail; a party Odoo called (outbound) hears "The call has
  ended. Goodbye."
- **Hang-up.** A party who hangs up while on hold is cleared from the panel, through the
  queue's action or `/voiceml/webhook/call-status`.
- One call can be in the hold queue per user and company. The user may place another
  call meanwhile.

### Blind transfer

The same on both providers. On a live call (held in the call or not) or on the call in
the hold queue, the user sends the other party on to a phone number typed in the panel
(**Transfer**) or to a colleague picked in the dial field's search or from a list
(**Transfer to a colleague**). Odoo redirects the other party's leg with a REST call
update to `/voiceml/webhook/phone/transfer/<id>`, whose query names the colleague or the
number, and the provider asks Odoo there what to do. The browser leg ends.

```mermaid
sequenceDiagram
    participant B as Browser
    participant O as Odoo
    participant P as Provider
    participant R as Other party
    B->>O: action_browser_transfer(number or colleague)
    O->>P: POST /Calls/other leg, Url=/voiceml/webhook/phone/transfer/5
    P-->>B: the browser leg ends
    P->>O: POST /voiceml/webhook/phone/transfer/5
    O-->>P: Dial the colleague, or Dial Number
    P-->>R: rings the new party
```

- **Only the transferred party.** The transfer route answers only for the other party's
  leg; any other request gets `<Hangup/>`.
- **To a colleague.** The answer is the same document as a call to that user (see
  [To a user](#to-a-user)): their browser phone and VoiceML Phone together, their
  screening and ring timeout, and the `<Dial>` action `/voiceml/webhook/dial/<user_id>`,
  which gives a missed-call notice and their voicemail when they do not answer. The
  number's business hours do not apply. A colleague whose Do Not Disturb is in force is
  refused before the provider is asked.
- **To a number.** The answer is
  `<Dial action="/voiceml/webhook/phone/transferred/<id>"><Number>`: on an outbound call
  with the caller ID the call was placed with, on an inbound call with the caller's own
  number. When the number is busy, does not answer, fails or is not bridged, the action
  says "The person you were transferred to is not available." Then a caller (inbound)
  reaches the voicemail of the user who transferred them; a party Odoo called (outbound)
  hears "Goodbye." and the call ends. Otherwise the action answers `<Hangup/>`.
- **Recording.** When the call came in on a number with **Record User Calls** on, the
  new `<Dial>` carries `record="record-from-answer"` and a `recordingStatusCallback` to
  `/voiceml/webhook/recording?part=transfer`. That part is stored as the call's
  **Recording After Transfer**, apart from the recording made before the transfer.
- **The call log.** The call gets **Transferred By**, and **Transferred To** or
  **Transferred To Number**; the contact's chatter gets "Call transferred by _user_ to
  _colleague or number_." The transferred leg of an outbound call is still logged to its
  end.

### Attended transfer

The same on both providers. **Consult** holds the call on screen as for a second line
(in the call on VoiceML, in the hold queue on Twilio) and calls a number or a colleague
from the browser. **Transfer** in the "On hold" banner then joins the call on hold to
the connected call on screen. Odoo moves the other party of each with a REST call update
carrying a document of its own (`Twiml`), the consulted party first, into a conference
of two with a random name:
`<Dial><Conference beep="false" waitUrl="" startConferenceOnEnter="true" endConferenceOnExit="true" maxParticipants="2">`.
The browser leaves both calls.

```mermaid
sequenceDiagram
    participant B as Browser
    participant O as Odoo
    participant P as Provider
    B->>O: action_browser_join(call on screen, call on hold)
    O->>P: POST /Calls/consulted party's leg, Twiml=Dial Conference
    O->>P: POST /Calls/caller's leg, Twiml=the same Dial Conference
    P-->>B: both browser legs end
```

- **Failure.** When the first update is refused, nothing has changed. When the second is
  refused, the consulted party hears "The transfer could not be completed." and is hung
  up, and the caller stays on hold with the user.
- **No transfer.** When the consultation ends without a transfer, the panel takes the
  caller off hold: the other line in the call on VoiceML, a resume from the hold queue
  on Twilio.
- **Recording.** When the caller's call came in on a number with **Record User Calls**
  on, the conference carries `record="record-from-start"` and a
  `recordingStatusCallback` to `/voiceml/webhook/phone/joined/<id>`, which stores the
  recording as the call's **Recording After Transfer**. Otherwise the room is not
  recorded.
- **The call log.** As for a blind transfer: **Transferred By**, and **Transferred To**,
  the colleague consulted, or **Transferred To Number**, and the chatter note.

The panel's side is described in [Browser phone](browser-phone.md#attended-transfer).

### Conferencing

The same on both providers. **Start a conference** moves the current other party into a
private room by REST `Twiml`, then the host rejoins with a new single-use ticket. The
room has a random name, no beep, `waitUrl=""`, `startConferenceOnEnter=true` and at most
ten participants. The host's leg has `endConferenceOnExit=true`; guests have it false.

```mermaid
sequenceDiagram
    participant B as Browser
    participant O as Odoo
    participant P as Provider
    B->>O: action_browser_conference(call_sid)
    O->>P: POST /Calls/other party, Twiml=Dial Conference
    O-->>B: host ticket and room snapshot
    B->>O: TwiML App with the host ticket
    O-->>B: Dial Conference, endConferenceOnExit=true
    B->>O: invite, remove or leave
    O->>P: Participants REST or Conference end
    P-->>O: signed join, leave, mute, hold and end events
```

Number and phone invites use Create Participant. Browser-capable colleagues receive an
expiring single-use invitation instead of an unauthenticated client call to the TwiML
App. Signed `/voiceml/webhook/phone/conference/<id>` events reconcile participants and
finish the room on host leave; a guest leave closes only that guest's row. A one-minute
cron ends a room whose host never confirms a join after five minutes. Room recording,
when required, reports to `/voiceml/webhook/phone/conference-recording/<id>` and is
stored as the host call's **Conference Recording**, apart from its **Recording After
Transfer**. See [Browser phone](browser-phone.md#conferencing).

### Inbound queues

The same on both providers. A number with a **Queue** destination logs the inbound call
and answers `<Enqueue>` with signed wait and action URLs. The provider queue is found or
created on first use, with the queue's **Max Size**. `CurrentSize` and Odoo's waiting
entries both enforce full; no reachable agent, an inactive queue, a timeout or a
provider error takes the optional fallback user or a goodbye. A caller who hangs up
(abandon) is simply let go. The browser panel numbers the callers as the provider counts
them: a caller already ringing an agent has left the queue and shows no number.

```mermaid
sequenceDiagram
    participant C as Caller
    participant P as Provider
    participant O as Odoo
    participant A as Agent browser
    C->>P: call the queued number
    P->>O: /voiceml/webhook/number
    O->>P: create or update Queue, then Enqueue waitUrl action
    P->>O: wait URL while the caller waits
    A->>O: action_browser_queue_pick_up(entry) — claim
    A->>O: action_browser_queue_dequeue(entry)
    O->>P: dequeue_member(this caller, signed agent URL)
    P->>O: fetch /queue/agent/entry
    O-->>P: Dial Client for the selected agent
    P-->>A: incoming call; agent answers
    P-->>O: bridged, hangup, leave or redirected event
    O-->>C: fallback user or goodbye when wait cannot continue
```

Pickup is call-specific: `dequeue_member` names the selected caller's SID and the agent
document returns `<Dial><Client>` for that agent, never a shared `<Dial><Queue>`. Claim
and dequeue are separate RPCs, so the claim's row lock is released before provider HTTP.
The first agent wins; same-agent retry uses the dequeue RPC and is idempotent at the
provider. The answered webhook and inbound-control check link the entry to the agent's
browser row and assign the call log, even with recording off. `/queue/agent-left`
handles `DialCallStatus` and `DialBridged`, including no-answer fallback; a caller who
hangs up while the agent rings is let go. Hold, park and conference redirects preserve
their control sessions; a redirect alone does not finish the call.

A one-minute cron reads provider call status, removes ended legs, and uses
`dequeue_member` for waiting callers whose timeout action was lost, with the signed
`/voiceml/webhook/queue/fallback/<id>` destination. It does not hold the entry lock
across provider HTTP and leaves ringing legs to the provider Dial action. Initial number
webhooks and fallback callbacks replay their exact stored TwiML, so retries do not
duplicate entries or side effects. A member 404 is distinguished from a missing call leg
and preserves any fallback whose dequeue response was lost. See
[Browser phone](browser-phone.md#inbound-queues).

### Call parking

The same on both providers. During a connected call the user parks the other party in
one of the company's slots (six by default, **Call Parking** in the settings), and any
VoiceML user of the company picks it up from their own browser phone. Odoo moves **the
other party's leg** with a REST call update into the slot's queue,
`odoo_<database hash>_<company id>_park_<slot>`, and the browser leg ends. A pick-up is
a new call from the taker's browser that dials that queue, as a resume from the hold
queue does.

```mermaid
sequenceDiagram
    participant A as Browser of the user who parks
    participant T as Browser of the taker
    participant O as Odoo
    participant P as Provider
    participant R as Other party
    A->>O: action_browser_park(browser leg, slot 2)
    O->>P: POST /Calls/other leg, Twiml=Enqueue park_2
    P-->>A: the browser leg ends
    loop about every 20 seconds
        P->>O: POST /voiceml/webhook/phone/park/5
        O-->>P: Say "Please hold.", Pause 20
    end
    T->>O: action_browser_pick_up(2)
    O-->>T: pick-up ticket
    T->>P: device.connect(Ticket)
    P->>O: POST /voiceml/webhook/phone/app
    O-->>P: Dial, Queue park_2
    P-->>R: bridged to the taker's browser
```

- **One call per slot.** A slot that holds a call refuses another ("Slot _N_ is
  taken."), also when two users park at the same moment.
- **The first to pick up wins.** While another user's pick-up ticket may still be used
  (two minutes), a pick-up is refused: "Someone else is picking up this call."
- **The taker's call.** Once bridged, the call is the taker's: the call log entry's user
  becomes the taker, and the taker's panel holds, transfers or parks it again. The
  contact's chatter gets "Call parked by _user_ in slot _N_." and, when someone other
  than that user picks it up, "Parked call picked up by _user_."
- **Too long.** After three minutes the wait URL answers `<Leave/>`, and the slot's
  action, `/voiceml/webhook/phone/unparked/<id>`, answers the same document as a call to
  the user who parked it (see [To a user](#to-a-user)): their browser phone and VoiceML
  Phone, screening, ring timeout and voicemail, or their voicemail at once under Do Not
  Disturb.
- **Hang-up.** A party who hangs up while parked frees the slot, through the slot's
  action or `/voiceml/webhook/call-status`.

The panel's side is described in [Browser phone](browser-phone.md#call-parking).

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
- The TwiML App's status callback, set by **Route Browser Calls to Odoo**, posts the
  browser legs' own status here. It ends an [internal call](#to-a-colleague), logged
  under the browser leg; for a call to a number, whose log entry is the dialled leg, the
  browser leg's status is ignored.
- **A final status that never landed.** A provider may report a final status before Odoo
  has logged the call (a click-to-call that fails at once), or a callback may be lost.
  Every ten minutes a job reads the status of calls that still have no final status 15
  minutes after they were logged, from the provider, and applies it as a callback would,
  with the provider's end time. A call is read at most every 30 minutes, and for a day;
  50 per company and run.

## Records from calls

A call can be linked to one business record of its number's **Target Model**.

- **Automatically.** With **Create a Record From Calls** on, every inbound call to the
  number creates a record, for every destination: user, app, agent, ring group, menu or
  queue.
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

A call has four kinds of audio of its own, and its browser recordings:

| Audio                        | Recording status callback                                                                                                     | File                                       |
| ---------------------------- | ----------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------ |
| Recording                    | `/voiceml/webhook/recording`, for agent calls and for user calls recorded with **Record User Calls**                          | `recording-<Call SID>.wav`                 |
| Voicemail                    | `/voiceml/webhook/voicemail`                                                                                                  | `voicemail-<Call SID>.wav`                 |
| **Recording After Transfer** | `/voiceml/webhook/recording?part=transfer` after a blind transfer, `/voiceml/webhook/phone/joined/<id>` after an attended one | `transfer_recording-<Call SID>.wav`        |
| **Conference Recording**     | `/voiceml/webhook/phone/conference-recording/<id>`, on the host's call                                                        | `conference_recording-<Call SID>.wav`      |
| **Browser Recordings**       | `/voiceml/webhook/phone/recording/<id>`, one row per recording started from the panel or under **Always**                     | `recording-<Call SID>-<Recording SID>.wav` |

1. The callback stores the Recording SID and triggers the download job at once.
2. The job fetches the audio through the SDK and attaches it to the call.
3. A failed download is tried again on the next runs, five times in all. After that, or
   when the provider says the file is gone, or when the file is larger than
   `voiceml_connector.max_recording_bytes`, that audio is marked as skipped. For the
   call's own four kinds the form then shows **Listen**, which plays it from the
   provider through `/voiceml/audio/<call id>/<kind>` for users who can read the call.

Each kind is handled independently: each has its own retry count and its own skipped
mark, so a voicemail that cannot be fetched does not hold back the recording. **Listen**
plays the first of the four that is missing.

A `voiceml_connector.max_recording_bytes` that is not a positive number is ignored: the
default of 50 MB applies and a warning is logged.

Odoo records agent calls (when the agent has **Record Calls** on), calls routed to a
user (when the number has **Record User Calls** on), voicemail, browser phone calls
under the company's recording policy, and the part of a recorded call after a transfer.
A conference room is recorded when the host's call came in on a number with **Record
User Calls** on, or under **Always**. The stored recording of a user call can then be
transcribed and summarised; see
[Recorded-call analysis](configuration.md#11-recorded-call-analysis).

## Caller ID verification

1. **Verify by Call** asks the provider to call the external number and returns a
   validation code, shown on the form.
2. The person answering enters the code on the phone.
3. The provider posts the result to `/voiceml/webhook/caller-id?caller_id=<id>`.
   `VerificationStatus=success` with a valid `OutgoingCallerIdSid` marks the entry
   validated; `failed`, or `success` without a valid SID, marks it failed. Any other
   status is ignored. Only an entry that is waiting for a result can change.
