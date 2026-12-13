# Architecture

## Components

```mermaid
flowchart LR
    caller([Caller]) <--> provider[VoiceML or Twilio]
    provider -- "signed webhooks (HTTPS)" --> odoo[Odoo + voiceml_connector]
    odoo -- "REST API (voiceml SDK)" --> provider
    browser([Browser phone]) <-- "SIP over WebSocket (WSS)" --> provider
    provider <-- "ConversationRelay (WSS)" --> relay[voiceml_relay]
    relay -- "JSON-2 API, bearer key" --> odoo
    relay -- "chat completions (HTTPS)" --> llm[Language model]
    odoo -- "recorded-call analysis (HTTPS)" --> llm
    odoo --- db[(PostgreSQL)]
```

| Component                | Role                                                                                                                     | State it keeps                                            |
| ------------------------ | ------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------- |
| `voiceml_connector`      | Configuration, call routing webhooks, call log, recordings, SMS, the browser phone, agent definitions, the agent's tools | Everything, in the Odoo database                          |
| `voiceml_crm`            | Optional add-on (needs `crm`): links calls to leads and opportunities                                                    | Nothing of its own; it adds computed fields to `crm.lead` |
| `voiceml_relay`          | The WebSocket endpoint for AI agent calls; talks to the language model                                                   | Nothing beyond the sessions it is running                 |
| `voiceml_twilio_phone`   | Optional add-on: the browser phone on a Twilio company, on the Voice JavaScript SDK, and calls placed from the browser   | Dial tickets, until the provider reports the call         |
| `voiceml_twilio_inbound` | Optional add-on: calls to a user ring the user's browser on Twilio                                                       | Nothing                                                   |
| Provider                 | Telephony, SIP registration, speech-to-text and text-to-speech                                                           | Numbers, recordings, call records                         |
| Language model           | Any OpenAI-compatible `/chat/completions` endpoint; recorded-call analysis also needs `/audio/transcriptions`            | None                                                      |

## Design rules

These rules explain most of the code's shape.

1. **One contract.** The code uses only what Twilio documents: TwiML verbs and
   attributes, REST parameters, webhook parameters, ConversationRelay messages. A
   difference between providers is a value in the
   [provider profile](provider-profiles.md), not a branch in the call paths. The one
   exception is the browser phone: its SIP transport logs a call on the VoiceML provider
   only, and on Twilio two optional add-ons carry it on Twilio's Voice JavaScript SDK
   and log the call from Twilio's own events. See
   [Twilio browser phone](twilio-browser-phone.md).
2. **Signature first.** Every webhook checks `X-Twilio-Signature` before it reads
   anything else, and answers an empty 403 on any doubt. No setting turns this off. The
   relay does the same for the WebSocket handshake, by asking Odoo.
3. **Odoo is the source of truth for a call.** Odoo creates the `voiceml.call` record
   before it returns `<Connect>`. The relay learns everything about the call by sending
   the Call SID to Odoo. No call data travels in markup.
4. **Secrets stay put.** The account's API key never leaves Odoo. The language model key
   is handed to the relay only for a live session, and is sent to the model API by the
   recorded-call analysis job. The relay's Odoo key lives only in the relay's
   environment. An extension's SIP password is sent only to the browser of the user who
   owns the extension. With the Twilio add-ons, the signing key never leaves Odoo
   either: it signs five-minute access tokens, and a dial ticket names a call without
   carrying anything the browser could reuse.
5. **Least privilege.** Webhooks run as a technical user that holds one group and is
   scoped to one company. The relay authenticates as a second technical user that has no
   model access at all and can only call four guarded methods.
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
├── controllers/main.py        every HTTP route: the webhook decorator, voice,
│                              recording, transcription, caller-ID, audio, SMS, menu,
│                              SIP and AMD routes
├── models/
│   ├── res_company.py         settings, signature check, sync, balance
│   ├── res_config_settings.py the Settings screen
│   ├── res_users.py           per-user phone, ring timeout, screening, greeting,
│   │                          the browser phone's registration and number format
│   ├── res_partner.py         AI-call consent, outbound agent calls
│   ├── voiceml_number.py      numbers, routing, business hours, inbound SMS
│   ├── voiceml_holiday.py     a date on which a number's weekday schedule does not apply
│   ├── voiceml_app.py         call-flow apps
│   ├── voiceml_caller_id.py   caller IDs and verification
│   ├── voiceml_call.py        the call log, recordings, prices, click-to-call
│   ├── voiceml_browser_call.py  browser calls waiting for the provider's record
│   ├── voiceml_recording_analysis.py  transcripts and summaries of recorded calls
│   ├── voiceml_agent.py       agents, tool definitions, <Connect> markup
│   ├── voiceml_menu.py        spoken menus and their options
│   ├── voiceml_sip.py         SIP domains, credential lists, credentials
│   ├── voiceml_relay.py       the four methods the relay may call, and the tools
│   ├── voiceml_target_mixin.py  "create a record of this model with these defaults"
│   └── sms.py                 SMS provider hook, tracker, receipt reconciliation
├── wizards/sms_composer.py    Send From in the SMS composer
├── migrations/                upgrade steps for existing databases
├── tools/
│   ├── client.py              the one place a REST client is made
│   ├── profile.py             loads and validates the provider profile
│   ├── markup.py              E() and response(): the TwiML builder
│   ├── jsonschema.py          the JSON Schema subset the module uses
│   └── sms_api.py             the SMS sender
├── data/                      provider profile + schema, technical users, crons, tools
├── security/                  groups, access rights, record rules
├── views/                     settings, menus, forms, lists
├── static/src/phone_field/    the Call button on phone fields
├── static/src/webphone/       the sip.js browser phone
└── static/lib/sip.js/         vendored sip.js (MIT)
```

Two optional add-ons extend the connector without changing any of its files.
`voiceml_twilio_phone` adds settings on the company, the dial-ticket model and three
webhooks, and patches the phone panel; `voiceml_twilio_inbound` adds a per-user setting
and overrides `_dial_user` of the webhook controller. They are described in
[Twilio browser phone](twilio-browser-phone.md).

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
   error the handler does not catch becomes Odoo's `500`.

### The REST client

`tools/client.py` is the only place a `voiceml.Client` is created: `https://<API host>`,
a 15 second timeout, used as a context manager. SDK exceptions become `UserError`s with
messages that say what to do and never contain credentials; the original exception stays
reachable as `__cause__`. Tests replace the module-level `HTTP_CLIENT` with an
`httpx.Client` on a mock transport.

### Scheduled jobs

| Job                                              | Interval                                                   | What it does                                                                                                                                                                                                                    |
| ------------------------------------------------ | ---------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| VoiceML: download recordings and voicemail       | Hourly, and at once after a recording callback             | Downloads the pending recordings and voicemail of up to 20 calls into attachments. When a full batch stored something, the next batch starts at once.                                                                           |
| VoiceML: read call prices                        | Every 5 minutes                                            | For companies with **Fetch Call Prices** on: reads the price of up to 50 completed calls each, fewest polls first. A call is polled at most 12 times; one that ended more than seven days ago is given up.                      |
| VoiceML: confirm browser calls                   | Every 2 minutes, and at once when a browser call is queued | Looks up to 50 queued browser calls up at the provider and logs the ones that have ended. A call the provider does not know is asked for again after 2, 4, 8 … up to 60 minutes, and dropped after two days.                    |
| VoiceML: ask for missing SMS delivery receipts   | Every 10 minutes                                           | Asks the provider for the status of up to 50 sent messages that are still waiting for a receipt and are between 2 minutes and 2 days old. Each message is asked for at most once an hour.                                       |
| VoiceML: transcribe and summarize recorded calls | Every 5 minutes                                            | For companies with **Transcribe and Summarize Recorded Calls** on: processes 2 recorded calls per run; when both slots were used, the next run starts at once. See [Configuration](configuration.md#10-recorded-call-analysis). |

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
├── llm.py          streaming chat completions and the call summary
├── odoo.py         the JSON-2 client for the four Odoo methods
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

## Multi-company

- One provider account (Account SID) belongs to exactly one company; the constraint is
  database-wide.
- Numbers, apps, caller IDs, agents, calls, menus and SIP records carry `company_id` and
  a multi-company record rule.
- A webhook finds its company from `AccountSid` and can only see that company's records.
- The relay URL embeds the company id (`/ws/<company_id>`), and Odoo checks that the
  signed URL is exactly that company's configured relay URL.
- The two technical users belong to every company; this is kept true when the module is
  installed and whenever a company is created.
