# Architecture

For the developer and the security reviewer. Before: the
[documentation index](README.md). Next: [Data model](data-model.md) and
[Webhooks](webhooks.md).

## Components

```mermaid
flowchart LR
    caller([Caller]) <--> provider[VoiceTel or Twilio]
    provider -- "signed webhooks (HTTPS)" --> odoo[Odoo + voiceml_connector]
    odoo -- "REST API (voiceml SDK)" --> provider
    browser([Browser phone]) <-- "provider's RTC SDK (WSS + WebRTC audio)" --> provider
    browser -- "access token, tickets, transfer, hold on Twilio (RPC)" --> odoo
    provider <-- "ConversationRelay (WSS)" --> relay[voiceml_relay]
    relay -- "JSON-2 API, bearer key" --> odoo
    relay -- "chat completions (HTTPS)" --> llm[Language model]
    odoo -- "recorded-call analysis (HTTPS)" --> llm
    odoo --- db[(PostgreSQL)]
```

| Component              | Role                                                                                                                     | State it keeps                                            |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------- |
| `voiceml_connector`    | Configuration, call routing webhooks, call log, recordings, SMS, the browser phone, agent definitions, the agent's tools | Everything, in the Odoo database                          |
| `voiceml_crm`          | Optional add-on (needs `crm`): links calls to leads and opportunities                                                    | Nothing of its own; it adds computed fields to `crm.lead` |
| `voiceml_relay`        | The WebSocket endpoint for AI agent calls; talks to the language model                                                   | Nothing beyond the sessions it is running                 |
| `voiceml_twilio_phone` | Optional add-on: Twilio's Voice JavaScript SDK for the browser phone on a Twilio company                                 | Nothing                                                   |
| Provider               | Telephony, the browser phone's signalling and media, speech-to-text and text-to-speech                                   | Numbers, recordings, call records                         |
| Language model         | Any OpenAI-compatible `/chat/completions` endpoint; recorded-call analysis also needs `/audio/transcriptions`            | None                                                      |

## Design rules

These rules explain most of the code's shape.

1. **One contract.** The code uses only what Twilio documents: TwiML verbs and
   attributes, REST parameters, webhook parameters, ConversationRelay messages. A
   difference between providers is a value in the
   [provider profile](provider-profiles.md), not a branch in the call paths. The browser
   phone follows the same rule: the browser runs the provider's own RTC SDK, the VoiceML
   RTC SDK or Twilio's Voice JavaScript SDK, which share the `Device`/`Call` API and the
   access-token format, so the panel, the token, the tickets and the server code are one
   implementation, and only the SDK file differs. See [Browser phone](browser-phone.md).
2. **Signature first.** Every webhook checks `X-Twilio-Signature` before it reads
   anything else, and answers an empty 403 on any doubt. No setting turns this off. The
   relay does the same for the WebSocket handshake, by asking Odoo.
3. **Odoo is the source of truth for a call.** Odoo creates the `voiceml.call` record
   before it returns `<Connect>`. The relay learns everything about the call by sending
   the Call SID to Odoo. No call data travels in markup.
4. **Secrets stay put.** The account's API key never leaves Odoo. The language model key
   is handed to the relay only for a live session, and is sent to the model API by the
   recorded-call analysis job. The relay's Odoo key lives only in the relay's
   environment. The browser phone's signing key never leaves Odoo either: it signs
   one-hour access tokens for one user, and a single-use dial ticket names a call
   without carrying anything the browser could reuse. The browser never receives a
   password; its access token carries no call data, and the panel's authenticated
   requests return only the signed-in user's own call, held-call, queue, message and
   recent-call data.
5. **Least privilege.** Webhooks run as a technical user that holds one group and is
   scoped to one company. The relay authenticates as a second technical user that has no
   model access at all and can only call five guarded methods.
6. **Markup is built, never concatenated.** TwiML is produced with `xml.etree`
   (`tools/markup.py`). Stored templates render in a Jinja sandbox; stored Python runs
   through Odoo's `safe_eval`.
7. **Every input is hostile.** SIDs match strict patterns, phone numbers must be E.164,
   statuses come from allow-lists, form values are length-capped, and unknown fields are
   ignored.
8. **Endpoints are as sensitive as keys.** Only a system administrator can change where
   the keys are sent: the provider, the API host, the LLM base URL and the relay URL.

## Inside `voiceml_connector`

```
voiceml_connector/
├── controllers/
│   ├── main.py                the webhook decorator and the voice, recording,
│   │                          transcription, caller-ID, audio, SMS, menu and AMD routes
│   └── phone.py               the browser phone's routes: app, status, dial, message,
│                              hold, held, park, unparked, queue wait/left/agent/
│                              answered/agent-left/fallback, conference,
│                              conference-recording, transfer, transferred, joined,
│                              recording
├── models/
│   ├── res_company.py         settings, signature check, sync, balance, loading the
│   │                          SIP configuration and the extensions, the browser
│   │                          phone's settings and access token, signed MMS media URLs
│   ├── res_config_settings.py the Settings screen
│   ├── res_users.py           per-user phone, ring timeout, screening, greeting,
│   │                          the browser phone's registration and number format,
│   │                          the colleagues a call can be transferred to, the
│   │                          panel's conversations by text and texts sent from it,
│   │                          the number card, calls logged by hand, call activities
│   ├── res_partner.py         AI-call consent, outbound agent calls
│   ├── voiceml_number.py      numbers, routing, business hours, inbound SMS and
│   │                          the notice of a new text to the browser phones
│   ├── voiceml_holiday.py     a date on which a number's weekday schedule does not apply
│   ├── voiceml_app.py         call-flow apps
│   ├── voiceml_caller_id.py   caller IDs and verification
│   ├── voiceml_call.py        the call log, recordings, prices, click-to-call
│   ├── voiceml_call_recording.py  the browser phone's recordings of a call
│   ├── voiceml_queue.py       company queues, provider capacity, fallback and pickup
│   ├── voiceml_queue_call.py  waiting callers, agent links and timeout dequeue
│   ├── voiceml_conference.py  controlled rooms, invites, participant state and cleanup
│   ├── voiceml_conference_participant.py  a room leg and its provider correlation label
│   ├── voiceml_phone.py       the browser phone's calls: tickets, the hold queue,
│   │                          resume and transfer, who transferred a call, parking
│   │                          slots, voiceml.phone.call
│   ├── voiceml_recording_analysis.py  transcripts and summaries of recorded calls
│   ├── voiceml_agent.py       agents, tool definitions, <Connect> markup
│   ├── voiceml_menu.py        spoken menus and their options
│   ├── voiceml_relay.py       the five methods the relay may call, and the tools
│   ├── voiceml_target_mixin.py  "create a record of this model with these defaults"
│   ├── voiceml_sync_mixin.py  records that mirror a resource of the provider's account
│   ├── voiceml_sip.py         SIP domains and the lists they accept
│   ├── voiceml_sip_credential.py  credential lists, credentials and extensions
│   ├── voiceml_sip_ip.py      IP access lists and their addresses
│   ├── voiceml_sip_trunk.py   IP records and their domains, connection policies and
│   │                          their targets, BYOC trunks
│   ├── voiceml_sip_sync.py    the SIP sync report
│   ├── voiceml_sms_read.py    how far each user has read each conversation
│   ├── mail_message.py        a text's number, for the browser phone's conversations
│   ├── ir_attachment.py       MMS snapshots: their SMS, and their cleanup once detached
│   └── sms.py                 SMS provider hook, tracker, receipt reconciliation,
│                              a sent text tagged with its number
├── wizards/
│   ├── sms_composer.py        Send From in the SMS composer
│   ├── sip_credential.py      New Credential, and the dialog that shows a password once
│   └── sip_extension.py       New Extension
├── migrations/                upgrade steps for existing databases
├── tools/
│   ├── client.py              the one place a REST client is made
│   ├── profile.py             loads and validates the provider profile
│   ├── markup.py              E() and response(): the TwiML builder
│   ├── jsonschema.py          the JSON Schema subset the module uses
│   ├── media.py               scoped media downloads and MIME validation
│   ├── audio.py               bounded authenticated downloads of recording audio
│   ├── spoken.py              the company's spoken language and translated prompts
│   └── sms_api.py             the SMS sender
├── data/                      provider profile + schema, technical users, crons, tools
├── security/                  groups, and access rights with their domains
├── views/                     settings, menus, forms, lists
├── static/src/phone_field/    the handler of Odoo's Call buttons, and one for lists
├── static/src/webphone/       the browser phone panel and the SDK loader; card.esm.js
│                              the number card, activities.esm.js the Activities tab,
│                              tabs.esm.js the phone shared between the browser's tabs
└── static/lib/voiceml-rtc/    the VoiceML RTC SDK browser bundle, unmodified
                               (MIT with Commons Clause; sip.js 0.21.2 inside, MIT)
```

The VoiceML RTC SDK is loaded on demand when the phone registers, not in the asset
bundle. The optional add-on `voiceml_twilio_phone` holds the bundled Twilio Voice
JavaScript SDK, its loader, and one legacy route, `/voiceml/webhook/twilio/app`, which
answers TwiML Apps that still point at the address used before 19.0.2.0.0. It adds no
settings of its own; it extends `res.company` only to register the `twilio` SDK. See
[Browser phone](browser-phone.md).

### The webhook decorator

`controllers/main.py` defines `webhook(path)`. Every provider-facing route uses it, so
they all behave the same way:

1. The route accepts `POST` only, without CSRF, without a session cookie, as a public
   route. Odoo answers another method with `405`.
2. It reads `AccountSid`, checks its format and finds the company
   (`res.company._voiceml_from_account_sid`).
3. It rebuilds the URL the provider signed: `company.get_base_url()` + path + raw query
   string. A base URL that is not `https://` is refused.
4. It checks the signature over the URL and every form field
   (`voiceml.webhooks.validate_request`, constant time). Any failure returns `403` with
   an empty body.
5. It switches to the webhook technical user, limited to that company.
6. It hands the handler a cleaned parameter dictionary: at most 100 fields, names
   matching `^[A-Za-z][A-Za-z0-9]{0,40}$`, values cut at 1,600 characters
   (`TranscriptionText` at 20,000).
7. A handler returning bytes answers `text/xml`; returning nothing answers `204`. An
   error the handler does not catch becomes Odoo's `500`. Queue lock contention and
   temporary inbound-media failures answer `503` so the provider retries rather than
   acting on a stale row or a partial route.

### The REST client

`tools/client.py` is the only place a `voiceml.Client` is created: `https://<API host>`,
a 15 second timeout, used as a context manager. SDK exceptions become `UserError`s with
messages that say what to do and never contain credentials; the original exception stays
reachable as `__cause__`. Tests replace the module-level `HTTP_CLIENT` with an
`httpx.Client` on a mock transport.

`tools/media.py` uses that client for inbound media, but accepts only the configured
host and exact current account/message/media path. Every redirect is checked before it
is followed, and the raw response stream is capped at the message's remaining byte
budget. Downloads finish before any contact or target record is created; temporary
failures use the webhook's `503` retry path. The same module's MIME allow-list validates
outbound MMS attachments. The composer and browser panel queue `sms.sms` rows with those
attachments and defer their send; `controllers/main.py`'s public `/voiceml/media/...`
route verifies the company-signed expiry token and serves the linked binary file to the
provider.

### Scheduled jobs

| Job                                                      | Interval                                       | What it does                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| -------------------------------------------------------- | ---------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| VoiceML: download recordings and voicemail               | Hourly, and at once after a recording callback | Downloads the pending recordings, recordings after a transfer, conference recordings and voicemail of up to 20 calls, then the browser phone's recordings, into attachments. When a full batch stored something, the next batch starts at once.                                                                                                                                                                                                                                                    |
| VoiceML: read unfinished call statuses                   | Every 10 minutes                               | For every company with an account: reads from the provider the status of up to 50 calls each that have no final status 15 minutes after they were logged, least recently read first, each at most every 30 minutes, for a day. See [Call status](call-routing.md#call-status).                                                                                                                                                                                                                     |
| VoiceML: read call prices                                | Every 5 minutes                                | For companies with **Fetch Call Prices** on: reads the price of up to 50 completed calls each, fewest polls first. A call is polled at most 12 times; one that ended more than seven days ago is given up.                                                                                                                                                                                                                                                                                         |
| VoiceML: load SIP configurations                         | Hourly                                         | For companies with **SIP Configuration** set to load by itself: makes Odoo's copy the provider's, every hour or once a day. See [SIP](sip.md)                                                                                                                                                                                                                                                                                                                                                      |
| VoiceML: ask for missing SMS delivery receipts           | Every 10 minutes                               | Asks the provider for the status of up to 50 sent messages that are still waiting for a receipt and are between 2 minutes and 2 days old. Each message is asked for at most once an hour.                                                                                                                                                                                                                                                                                                          |
| VoiceML: transcribe and summarize recorded calls         | Every 5 minutes                                | For companies with **Transcribe and Summarize Recorded Calls** on: processes 2 recorded calls per run; when both slots were used, the next run starts at once. See [Configuration](configuration.md#11-recorded-call-analysis).                                                                                                                                                                                                                                                                    |
| VoiceML: end browser conferences whose host did not join | Every minute                                   | Expires the invitations of active rooms and asks the provider for their participants. Ends a room whose host has not joined within five minutes, and hangs up the other legs still connecting or ringing after five minutes.                                                                                                                                                                                                                                                                       |
| VoiceML: redirect queue callers whose wait timed out     | Every minute                                   | Company by company, asks the provider about up to 100 queue entries each: callers waiting or ringing first, then those with an agent, oldest first in each; it closes the entries whose leg has ended and stops for the run when under 30 seconds remain. Sends a caller who waited longer than the queue's **Wait Timeout** to the fallback. Each company's results are saved before the next company is asked; a provider that does not answer is left for the next run after its first failure. |
| VoiceML: clean up expired detached SMS media             | Hourly                                         | Detaches MMS snapshots whose SMS no longer exists, and deletes up to 200 detached snapshots once their one-hour media URL has expired.                                                                                                                                                                                                                                                                                                                                                             |

## Inside `voiceml_crm`

```
voiceml_crm/
├── models/crm_lead.py       the call count, the latest recorded-call summary,
│                            VoiceML Calls and Call via Callback
├── models/voiceml_call.py   automatic lead matching, the chatter note on the lead,
│                            Create CRM Lead, the lead of a browser call
└── views/                   the lead form's button, stat button and tab; the call form
```

The add-on keeps no tables of its own. It links a call to a lead through the call's
`record_model_id` and `record_res_id`, the same link **Create Record** uses.

## Inside `voiceml_relay`

```
voiceml_relay/src/voiceml_relay/
├── __main__.py     entry point: load the configuration, serve until stopped
├── config.py       environment variables and structured JSON logging
├── server.py       the WebSocket endpoint: handshake check, session cap, /health
├── session.py      one live call: setup, turns, tools, limits, finish
├── handshake_limits.py  admission limits for signature checks, before a call slot is taken
├── health.py       the container image's health probe
├── origin.py       whether a URL is an http(s) origin the HTTP client may be given
├── llm.py          streaming chat completions and the call summary
├── odoo.py         the JSON-2 client for the five Odoo methods
└── jsonschema.py   the same schema subset as the connector
```

The relay is one asyncio process. Each accepted WebSocket becomes a `Session` with a
reader task that parses frames and a main loop that handles them one at a time. See
[The relay service](relay.md).

## A call to an AI agent, end to end

```mermaid
sequenceDiagram
    participant C as Caller
    participant P as Provider
    participant O as Odoo
    participant R as Relay
    participant L as Language model
    C->>P: dials the number
    P->>O: POST /voiceml/webhook/number (signed)
    O->>O: create voiceml.call (agent set)
    O-->>P: <Connect><ConversationRelay url=wss://relay/ws/1 .../></Connect>
    P->>R: WebSocket handshake + X-Twilio-Signature
    R->>O: voiceml_relay_verify(company, url, signature)
    O-->>R: true
    P->>R: setup {callSid}
    R->>O: voiceml_relay_start(callSid, company)
    O-->>R: prompt, limits, tools, model settings, profile
    P->>R: prompt {voicePrompt, last: true}
    R->>L: POST /chat/completions (stream)
    L-->>R: text deltas / tool calls
    R-->>P: text tokens
    R->>O: voiceml_relay_tool(callSid, name, args)
    R-->>P: end {handoffData}
    P->>O: POST /voiceml/webhook/agent/1/done (signed)
    O-->>P: <Dial> to a person, or goodbye
    R->>O: voiceml_relay_finish(callSid, transcript, summary, outcome)
```

With `voiceml_relay_start`, `voiceml_relay_tool` and `voiceml_relay_finish` the relay
names the WebSocket session it speaks for, and Odoo lets one session at a time act on a
call; see [One session per call](relay.md#one-logical-session-one-socket-at-a-time).

## Multi-company

- One provider account (Account SID) belongs to exactly one company; the constraint is
  database-wide.
- Numbers, apps, caller IDs, agents, calls, menus, browser phone calls, conferences,
  inbound queues and their entries, SMS read marks, browser recordings and the SIP
  models carry `company_id` and a multi-company record rule; holidays, menu options and
  conference participants have one through their number, menu or room.
- A browser phone identity names the database, the company and the user, so two
  databases on one account never ring each other's users.
- A webhook finds its company from `AccountSid` and can only see that company's records.
- The relay URL embeds the company id (`/ws/<company_id>`), and Odoo checks that the
  signed URL is exactly that company's configured relay URL, optionally with the call's
  secret (`?t=<64 hex>`), which `voiceml_relay_start` checks against the call.
- The two technical users belong to every company; this is kept true when the module is
  installed and whenever a company is created.
