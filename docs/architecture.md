# Architecture

## Components

```mermaid
flowchart LR
    caller([Caller]) <--> provider[VoiceML or Twilio]
    provider -- "signed webhooks (HTTPS)" --> odoo[Odoo + voiceml_connector]
    odoo -- "REST API (voiceml SDK)" --> provider
    provider <-- "ConversationRelay (WSS)" --> relay[voiceml_relay]
    relay -- "JSON-2 API, bearer key" --> odoo
    relay -- "chat completions (HTTPS)" --> llm[Language model]
    odoo --- db[(PostgreSQL)]
```

| Component           | Role                                                                                                  | State it keeps                            |
| ------------------- | ----------------------------------------------------------------------------------------------------- | ----------------------------------------- |
| `voiceml_connector` | Configuration, call routing webhooks, call log, recordings, SMS, agent definitions, the agent's tools | Everything, in the Odoo database          |
| `voiceml_relay`     | The WebSocket endpoint for AI agent calls; talks to the language model                                | Nothing beyond the sessions it is running |
| Provider            | Telephony, speech-to-text and text-to-speech                                                          | Numbers, recordings, call records         |
| Language model      | Any OpenAI-compatible `/chat/completions` endpoint                                                    | None                                      |

## Design rules

These rules explain most of the code's shape.

1. **One contract.** The code uses only what Twilio documents: TwiML verbs and
   attributes, REST parameters, webhook parameters, ConversationRelay messages. There is
   no provider-specific branch anywhere. A difference between providers is a value in
   the [provider profile](provider-profiles.md).
2. **Signature first.** Every webhook checks `X-Twilio-Signature` before it reads
   anything else, and answers an empty 403 on any doubt. No setting turns this off. The
   relay does the same for the WebSocket handshake, by asking Odoo.
3. **Odoo is the source of truth for a call.** Odoo creates the `voiceml.call` record
   before it returns `<Connect>`. The relay learns everything about the call by sending
   the Call SID to Odoo. No call data travels in markup.
4. **Secrets stay put.** The account's API key never leaves Odoo. The language model key
   is handed to the relay only for a live session. The relay's Odoo key lives only in
   the relay's environment.
5. **Least privilege.** Webhooks run as a technical user that holds one group and is
   scoped to one company. The relay authenticates as a second technical user that has no
   model access at all and can only call four guarded methods.
6. **Markup is built, never concatenated.** TwiML is produced with `xml.etree`
   (`tools/markup.py`). Stored templates render in a Jinja sandbox; stored Python runs
   through Odoo's `safe_eval`.
7. **Every input is hostile.** SIDs match strict patterns, phone numbers must be E.164,
   statuses come from allow-lists, form values are length-capped, and unknown fields are
   ignored.

## Inside `voiceml_connector`

```
voiceml_connector/
├── controllers/main.py        every HTTP route: the webhook decorator, voice,
│                              recording, caller-ID, audio, SMS, menu, SIP and AMD routes
├── models/
│   ├── res_company.py         settings, signature check, sync, balance
│   ├── res_config_settings.py the Settings screen
│   ├── res_users.py           per-user phone, ring timeout, screening, greeting
│   ├── res_partner.py         AI-call consent, outbound agent calls
│   ├── voiceml_number.py      numbers, routing, inbound SMS
│   ├── voiceml_app.py         call-flow apps
│   ├── voiceml_caller_id.py   caller IDs and verification
│   ├── voiceml_call.py        the call log, recordings, prices, click-to-call
│   ├── voiceml_agent.py       agents, tool definitions, <Connect> markup
│   ├── voiceml_menu.py        spoken menus and their options
│   ├── voiceml_sip.py         SIP domains, credential lists, credentials
│   ├── voiceml_relay.py       the four methods the relay may call, and the tools
│   ├── voiceml_target_mixin.py  "create a record of this model with these defaults"
│   └── sms.py                 SMS provider hook, tracker, composer field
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

### The webhook decorator

`controllers/main.py` defines `webhook(path)`. Every provider-facing route uses it, so
they all behave the same way:

1. The route accepts `POST` only, without CSRF, without a session cookie, as a public
   route.
2. It reads `AccountSid`, checks its format and finds the company
   (`res.company._voiceml_from_account_sid`).
3. It rebuilds the URL the provider signed: `company.get_base_url()` + path + raw query
   string. A base URL that is not `https://` is refused.
4. It checks the signature over the URL and every form field
   (`voiceml.webhooks.validate_request`, constant time). Any failure returns `403` with
   an empty body.
5. It switches to the webhook technical user, limited to that company.
6. It hands the handler a cleaned parameter dictionary: at most 100 fields, names
   matching `^[A-Za-z][A-Za-z0-9]{0,40}$`, values cut at 1,600 characters.
7. A handler returning bytes answers `text/xml`; returning nothing answers `204`.

### The REST client

`tools/client.py` is the only place a `voiceml.Client` is created: `https://<API host>`,
a 15 second timeout, used as a context manager. SDK exceptions become `UserError`s with
messages that say what to do and never contain credentials; the original exception stays
reachable as `__cause__`. Tests replace the module-level `HTTP_CLIENT` with an
`httpx.Client` on a mock transport.

### Scheduled jobs

| Job                                        | Interval                                       | What it does                                                                                  |
| ------------------------------------------ | ---------------------------------------------- | --------------------------------------------------------------------------------------------- |
| VoiceML: download recordings and voicemail | Hourly, and at once after a recording callback | Downloads up to 20 pending recordings into attachments                                        |
| VoiceML: read call prices                  | Every 5 minutes                                | For companies with **Fetch Call Prices** on: reads the price of up to 50 completed calls each |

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
- Numbers, apps, caller IDs, agents and calls carry `company_id` and a multi-company
  record rule.
- A webhook finds its company from `AccountSid` and can only see that company's records.
- The relay URL embeds the company id (`/ws/<company_id>`), and Odoo checks that the
  signed URL is exactly that company's configured relay URL.
- The two technical users belong to every company; this is kept true when the module is
  installed and whenever a company is created.
