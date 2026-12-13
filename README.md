# 📞 VoiceML Connector for Odoo

**A free, community-driven telephony connector for Odoo 19: inbound call routing, a WebRTC browser phone, click-to-call, call logging, recordings and voicemail, SMS, CRM linking, and AI voice agents on VoiceTel VoiceML.**

This repository connects Odoo 19.0 Community to [VoiceML](https://voiceml.voicetel.com), VoiceTel's Twilio-compatible voice and messaging platform. Calls to your numbers ring a user, a ring group, a spoken menu, a call-flow app or an AI voice agent; every call, recording, voicemail, transcript and text message is logged in Odoo against the contact. The code is written only to Twilio's documented TwiML, REST API and ConversationRelay contract, so the same modules and the same relay run unchanged against Twilio when the provider is switched in the settings. The browser phone is the one place where Twilio needs something of its own: two optional add-ons register it with Twilio's Voice JavaScript SDK.

![Odoo](https://img.shields.io/badge/Odoo-19.0%20Community-875A7B)
![Python](https://img.shields.io/badge/relay-python%20%E2%89%A53.10-blue)
![License](https://img.shields.io/badge/license-MIT%20%2B%20Commons%20Clause-green)
![Tests](https://img.shields.io/badge/tests-200%20Odoo%20%2B%20104%20relay-brightgreen)
![Calling](https://img.shields.io/badge/calling-PSTN%20%2B%20SIP%20%2F%20WebRTC-blue)
![Messaging](https://img.shields.io/badge/messaging-SMS-blue)
![Providers](https://img.shields.io/badge/providers-VoiceML%20%7C%20Twilio-blue)

> **Status:** version 19.0.1.2.0. The Odoo modules and the relay are covered by automated tests that run against mock providers, under both provider profiles. Verification against live VoiceML and Twilio accounts is in progress and is required before a production rollout. See [Current limitations](#current-limitations) and [Verification](#verification).

## 📚 Table of Contents

- [🏗️ How it works](#how-it-works)
- [📦 Components](#components)
- [✨ Features](#features)
- [🚧 Current limitations](#current-limitations)
- [📋 Requirements](#requirements)
- [🏁 Quickstart: local development](#quickstart-local-development)
- [🧩 Install into an existing Odoo](#install-into-an-existing-odoo)
- [⚙️ Configure the connector](#configure-the-connector)
- [🤖 Deploy the relay for AI agents](#deploy-the-relay)
- [📞 Use the connector in Odoo](#use-the-connector-in-odoo)
- [🛡️ Security model](#security-model)
- [🧪 Verification](#verification)
- [🔧 Troubleshooting](#troubleshooting)
- [🗂️ Repository layout](#repository-layout)
- [📖 Documentation](#documentation)
- [🛠️ Development roadmap](#development-roadmap)
- [🤝 Contributing](#contributing)
- [📜 Third-party notices](#third-party-notices)
- [⚖️ License](#license)

<a id="how-it-works"></a>

## 🏗️ How it works

There are three integration planes, and the code keeps them apart:

```text
                       Caller (PSTN)                    Odoo user's browser
                            │                                   │
                            ▼                                   │ SIP over WSS + WebRTC audio
                 ┌─────────────────────┐                        │ (sip.js browser phone)
                 │  VoiceML or Twilio  │◄───────────────────────┘
                 └──┬───────────▲───┬──┘
   signed webhooks  │           │   │  ConversationRelay (WSS)
   (HTTPS, TwiML    │   REST API│   │  X-Twilio-Signature on the handshake
    in the answer)  │  (voiceml │   │
                    ▼     SDK)  │   ▼
        ┌───────────────────────┴┐  ┌──────────────────┐   chat completions   ┌────────────────┐
        │  Odoo 19.0             │  │  voiceml_relay   │─────────────────────►│ Language model │
        │   voiceml_connector    │◄─┤  (asyncio,       │   (HTTPS, streaming) │ (OpenAI-       │
        │   voiceml_crm          │  │   stateless)     │                      │  compatible)   │
        └───────────┬────────────┘  └──────────────────┘                      └────────────────┘
                    │      ▲  JSON-2 API, bearer key of a technical user
                    ▼      └─ four guarded methods: verify, start, tool, finish
               PostgreSQL
```

- **Webhook plane:** the provider calls Odoo for every routing decision and status change. Each webhook validates `X-Twilio-Signature` before it reads anything else and answers an empty `403` on any doubt. No setting turns this off. Odoo answers with TwiML built with `xml.etree`, never by string concatenation.
- **REST plane:** Odoo calls the provider through the official [`voiceml` Python SDK](https://github.com/voicetel/voiceml-python-sdk) to sync the account, push routing URLs, place calls, download recordings, read prices and send SMS. Every request has a timeout.
- **Media plane for people:** a user is reached on their own phone (with optional call screening), or on the browser phone, which registers a per-user SIP credential over secure WebSocket and carries WebRTC audio directly between the browser and the provider.
- **AI agent plane:** a call to an agent is handed to `<Connect><ConversationRelay>`. The relay validates the handshake signature through Odoo, streams a language model's reply as speech tokens, and runs the agent's tools through Odoo. Odoo creates the call record before it returns `<Connect>`, and the relay learns everything about the call from the Call SID; no call data travels in markup.
- **One contract, two providers:** there is no provider-specific branch in the connector or the relay. Every difference between VoiceML and Twilio is a value in one file, the [provider profile](docs/provider-profiles.md); what only Twilio offers, its browser phone transport, is in two optional add-ons.

The full description, with sequence diagrams, is in [`docs/architecture.md`](docs/architecture.md) and [`docs/call-routing.md`](docs/call-routing.md).

<a id="components"></a>

## 📦 Components

| Component | What it is | Needed for |
| --- | --- | --- |
| [`voiceml_connector`](voiceml_connector/) | Odoo 19.0 module: settings, routing webhooks, call log, recordings, SMS, browser phone, agent definitions and the agent's tools | Everything |
| [`voiceml_crm`](voiceml_crm/) | Optional Odoo add-on: call history, callback dialing and call summaries on CRM leads and opportunities | Odoo CRM users |
| [`voiceml_relay`](voiceml_relay/) | Standalone Python service: the WebSocket endpoint for ConversationRelay | AI voice agents only |
| [`voiceml_twilio_phone`](voiceml_twilio_phone/) | Optional Odoo add-on: the browser phone on Twilio, registered with the Voice JavaScript SDK, and calls placed from the browser | A browser phone on a Twilio company |
| [`voiceml_twilio_inbound`](voiceml_twilio_inbound/) | Optional Odoo add-on on top of the previous one: calls to a user ring the user's browser | Incoming calls in the browser on Twilio |

Calls, the browser phone, click-to-call, voicemail and SMS work without the relay.

<a id="features"></a>

## ✨ Features

### Inbound call routing

- Each number routes to one destination: a **user**, a **ring group**, a **spoken menu**, an **app** or an **AI agent**.
- **Call screening:** the user hears who is calling and presses 1 to accept, so a mobile's own voicemail never takes the call.
- **Ring groups** ring up to ten members at once; the first to answer takes the call, and every member can see the call and its voicemail.
- **Spoken menus** built in Odoo: a welcome message and one option per key (dial a user, dial a number, open a submenu, hang up).
- **Business hours:** a weekly schedule per number, including hours that run past midnight, and holidays that close a date or give it its own hours; outside the schedule, a closed message or voicemail.
- **Apps** for custom call flows: a sandboxed Jinja markup template, a `safe_eval` Python snippet, or a `voiceml_route_*` model method in your own module.
- **Voicemail** per user and per ring group, with a custom greeting, a notification, and optional transcription by the provider.

### Browser phone and click-to-call

- A **sip.js browser phone** in the Odoo web client for every user mapped to a SIP credential: dial, answer, reject, mute, hold, DTMF, blind transfer, contact search and favourites.
- SIP domains, credential lists and credentials are **synced from the account**; administrators route a domain's calls to Odoo and rotate passwords from Odoo.
- Inbound SIP calls to `sip:<extension>@<domain>` ring the mapped user's browser phone, with voicemail fallback.
- Enable **Ring VoiceML Browser** on a user to ring that extension for calls to their assigned number, alone or alongside their forwarding phone.
- A **Call button on every phone field.** With a registered browser phone it dials from the browser, in E.164 form; otherwise it rings the user's own phone first and then dials the number with the user's caller ID.
- **Caller IDs:** account numbers, plus external numbers verified by a call.
- **On a Twilio company**, two optional add-ons register the same phone panel with Twilio's Voice JavaScript SDK: calls from the browser are authorised by Odoo before they start and logged from Twilio's own call events, and a user can have calls to their number ring the browser next to their phone. See [Twilio browser phone](docs/twilio-browser-phone.md).

### Call log, recordings and transcripts

- Every call is a `voiceml.call` record: direction, numbers, contact, user, status, duration and price, with a one-line note in the contact's chatter when it ends and a notification for missed calls.
- **Recordings and voicemail** are downloaded into Odoo attachments by a scheduled job, with a live playback fallback while the provider still holds the file.
- **Optional transcription and summary of recorded calls** through an OpenAI-compatible `/audio/transcriptions` and `/chat/completions` endpoint.
- **Record linking:** a call can create or link a business record of the number's target model, automatically or with a button.
- **Call prices and account balance** read from the provider.

### CRM add-on

- Call history and call count on leads and opportunities, respecting company and call-owner rules.
- **Call via Callback** from a lead links the call to that exact record, even when several leads share a number.
- An unlinked call links itself when the other party matches exactly one open lead or opportunity; an ambiguous match stays unlinked.
- **Create CRM Lead** from a call, call status and duration in the lead's chatter, and the latest call summary on the lead.

### SMS

- Outbound through Odoo's standard SMS framework (composer, templates, mass SMS) with delivery receipts, a scheduled job that picks up receipts that were missed, and Odoo's own resend flow.
- A per-company switch, so the module coexists with other SMS providers, including Odoo's `sms_twilio`.
- Inbound messages are validated, deduplicated on `MessageSid`, and threaded to the record that last texted that number, to a configured target model, or to the contact.

### AI voice agents

- An agent answers a number or calls a contact, speaks through the provider's speech services, and reasons through any OpenAI-compatible chat completions endpoint.
- A **fixed list of nine tools**, enabled per agent: `find_contact`, `update_contact`, `create_record`, `schedule_callback`, `log_note`, `transfer`, `end_call`, `press_keys` and `switch_language`. Arguments are schema-validated twice, in the relay and again in Odoo, and a tool can only touch the caller's own contact and the agent's configured scope.
- **Transfers to a person** from a list of handoff targets, with screening and voicemail.
- **Outbound agent calls are consent-gated:** refused unless the contact has recorded, unrevoked AI-call consent and the time is inside the agent's calling window. Answering machines are detected and hung up on.
- Limits on turns, call duration and idle time; interruption handling; transcript, summary and outcome stored on the call.
- The welcome greeting must disclose that the caller is speaking with an AI.

### Security and operations

- Signature validation first on every webhook and every relay handshake, failing closed.
- Four groups (User, Administrator, Webhook, Relay), access rights and multi-company record rules on every model; two technical users with the minimum they need.
- API keys restricted to system administrators and never logged; only system administrators can change where those keys are sent (provider, API host, model URL, relay URL).
- Multi-company: one provider account per company, every record scoped to its company.

<a id="current-limitations"></a>

## 🚧 Current limitations

Read these before deploying. The full list is in [`docs/limitations.md`](docs/limitations.md).

- **Live verification is not complete.** The suites run against mock providers and a mocked SIP stack. Behaviour that the providers' published documentation does not settle is marked *unverified live* in the documentation.
- **SIP is for the browser phone only.** Desk-phone provisioning, SIP trunking and BYOC are not managed here.
- **No attended transfer, conferencing, queues or call parking.**
- **Holidays do not recur.** Business hours are a weekly schedule plus single dates; a holiday is not repeated every year. They apply to calls routed to a user.
- **SMS is text only when sending.** Inbound media is kept as links and is never fetched. No WhatsApp, RCS or fax.
- **Spoken system prompts are English** (voicemail, screening, goodbye).
- **Click-to-call by callback logs the user's leg**, not whether the destination answered.
- **Browser calls are logged after the fact.** On VoiceML a call from the SIP browser phone is logged for an international-format number once the provider confirms it. On Twilio a call from the browser is logged from Twilio's call events when the leg to the destination starts.
- **Hold and blind transfer are not available on a Twilio browser call**; both are SIP requests.
- **One language model per company**, not per agent.
- **Caller ID is not identity.** An agent matches the caller's contact by number, which can be forged; `update_contact` therefore refuses contacts that have an Odoo login and a company's own contact.
- **Under the VoiceML profile**, `press_keys`, `switch_language`, per-agent speech providers, `interruptible` and `speechTimeout` are not available.
- **The relay keeps no spool.** If Odoo stays unreachable for about a minute and a half after a call, that call's transcript is lost.
- **No retention policy.** Recordings, transcripts and summaries are kept until deleted. With recorded-call analysis switched on, recordings of calls from the last seven days are sent to the configured model API.
- **The relay's API key is minted from an Odoo shell.** There is no button yet.

<a id="requirements"></a>

## 📋 Requirements

### Odoo

- Odoo **19.0 Community** on PostgreSQL, with the standard modules `base`, `mail`, `phone_validation`, `rpc`, `sms` and `web` (and `crm` for the CRM add-on).
- The [`voiceml`](https://github.com/voicetel/voiceml-python-sdk) Python package in Odoo's environment; **0.9.5** is the tested version. It brings `httpx`; `phonenumbers` comes with Odoo's `phone_validation`.
- A public `https://` URL for Odoo, with `web.base.url` set to it and frozen. Webhooks are signed against that URL.

### Provider

- A VoiceML or Twilio account: Account SID and API key (on Twilio, the Auth Token).
- At least one phone number on the account.
- For the browser phone on VoiceML: a SIP domain with registration enabled, one SIP credential per user, browser microphone permission, and outbound secure WebSocket access to the domain (TCP port 8443).
- For the browser phone on Twilio: the two optional add-ons, a Twilio API key pair and a TwiML App on the account. Twilio does not take the SIP registration from a browser.

### AI agents

- `voiceml_relay` (Python **3.10 or newer**) reachable on a public `wss://` URL behind a TLS-terminating proxy that preserves the `Host` header and the path.
- An OpenAI-compatible chat completions endpoint, its model name and its key.

<a id="quickstart-local-development"></a>

## 🏁 Quickstart: local development

### 1. Start the stack

```bash
git clone https://github.com/voicetel/voiceml-odoo-connect.git
cd voiceml-odoo-connect
docker compose up --build
```

`compose.yaml` starts PostgreSQL 16, Odoo 19.0 with the `voiceml` package, and the relay. Odoo listens on `http://localhost:8069` with the repository mounted as an addons path. The relay listens on port 8765 and exits at start until it has an API key (step 3).

This file is for development only: it publishes both ports on `127.0.0.1`, uses a fixed database password and has no TLS.

### 2. Install the modules

Create a database, open **Apps**, update the Apps list and install **VoiceML Connector** (and **VoiceML CRM** if you use CRM).

### 3. Give the relay its key

Only needed for AI agents. In an Odoo shell (`docker compose exec odoo odoo shell -d <database>`):

```python
relay = env.ref("voiceml_connector.user_voiceml_relay")
key = env(user=relay.id, su=True)["res.users.apikeys"]._generate(
    scope="rpc", name="relay", expiration_date=None
)
env.cr.commit()
print(key)
```

Then start the relay with it:

```bash
RELAY_ODOO_DB=<database> RELAY_ODOO_API_KEY=<key> docker compose up -d relay
```

### 4. Make it reachable

Webhooks need a public `https://` URL, so a local stack receives calls only through a tunnel or a reverse proxy. Point `web.base.url` at that address and set `web.base.url.freeze` to `True`.

<a id="install-into-an-existing-odoo"></a>

## 🧩 Install into an existing Odoo

1. Put `voiceml_connector` (and optionally `voiceml_crm`, `voiceml_twilio_phone` and `voiceml_twilio_inbound`) on Odoo's addons path.
2. Install the SDK in the environment Odoo runs in:

   ```bash
   pip install voiceml==0.9.5
   ```

   On the official `odoo:19.0` image Debian's `typing_extensions` is too old; [`docker/odoo/Dockerfile`](docker/odoo/Dockerfile) shows the working install.

3. Set the system parameter `web.base.url` to the public `https://` address, create `web.base.url.freeze` with value `True`, and run Odoo behind a TLS-terminating proxy with `proxy_mode = True`. The proxy must pass the path and query string through unchanged.
4. Update the Apps list and install **VoiceML Connector** (and the add-ons you want).

Installing creates four groups, two technical users, the scheduled jobs and the list of agent tools. Upgrade with `-u voiceml_connector,voiceml_crm`; the upgrade applies the module's migrations. Details and uninstalling are in [`docs/installation.md`](docs/installation.md).

<a id="configure-the-connector"></a>

## ⚙️ Configure the connector

Everything is configured per company. This is the order that works on a new installation; each step is described in [`docs/configuration.md`](docs/configuration.md).

| Step | Where | What |
| --- | --- | --- |
| 1. Account | **Settings › VoiceML** | Provider (VoiceML or Twilio), API host, Account SID, API key |
| 2. Sync | **Sync Account** button | Pulls numbers, caller IDs, apps and SIP resources from the account |
| 3. Users | **My Preferences › VoiceML** | Each user's phone (E.164), ring timeout, screening, caller ID, voicemail greeting |
| 4. Numbers | **VoiceML › Configuration › Numbers** | One destination per number; saving pushes the voice, status and SMS URLs to the provider |
| 5. Browser phone | **VoiceML › Configuration › Extensions** | Map a synced SIP credential to a user and a domain, press **Route Calls** on the domain, and **Rotate Password** |
| 5b. Twilio browser phone | **Settings › VoiceML › Account**, then the user's form | On a Twilio company: Twilio Browser Transport, an API key pair and a TwiML App SID, **Route Browser Calls to Odoo**; **Ring Twilio Browser** on each user who should be rung in the browser |
| 6. SMS | **Settings › VoiceML › SMS** | Send SMS via VoiceML, default sending number |
| 7. AI agents | **Settings › VoiceML › AI Voice Agent**, then **Agents** | Relay URL, model endpoint and key; then each agent's prompt, greeting, tools, handoff targets and calling window |

| Group | Can |
| --- | --- |
| VoiceML / User | Use click-to-call and the browser phone, see their own calls, set their own phone and greeting, place AI calls |
| VoiceML / Administrator | The above for all users, plus numbers, apps, menus, caller IDs, extensions and agents |
| Settings (system administrator) | Everything, plus the API key and the language model key |

<a id="deploy-the-relay"></a>

## 🤖 Deploy the relay for AI agents

```bash
docker build -t voiceml-relay voiceml_relay
docker run -d --name voiceml-relay --stop-timeout 120 -p 127.0.0.1:8765:8765 \
  -e RELAY_BIND=0.0.0.0:8765 \
  -e RELAY_ODOO_URL=https://odoo.example.com \
  -e RELAY_ODOO_DB=production \
  -e RELAY_ODOO_API_KEY=... \
  voiceml-relay
```

Or without Docker: `pip install ./voiceml_relay`, then run `voiceml-relay` with the same variables.

| Variable | Default | Meaning |
| --- | --- | --- |
| `RELAY_BIND` | `127.0.0.1:8765` | `host:port` to listen on; IPv6 as `[::1]:8765` |
| `RELAY_ODOO_URL` | required | Origin of the Odoo instance: scheme and host, no path |
| `RELAY_ODOO_DB` | empty | Odoo database name; needed when Odoo serves more than one |
| `RELAY_ODOO_API_KEY` | required | API key of the relay technical user |
| `RELAY_MAX_SESSIONS` | `100` | Concurrent sessions, counting handshakes being verified; further handshakes get `503` |
| `RELAY_IDLE_TIMEOUT` | `60` | Seconds without input before the agent ends the call |
| `RELAY_MAX_FRAME_BYTES` | `65536` | Largest WebSocket frame accepted |
| `RELAY_TIMEOUT` | `20` | Seconds allowed for each network phase of a request to Odoo or to the language model; a turn is also bounded by the call's limits |

The relay speaks plain WebSocket: put it behind a proxy that terminates TLS and serves it as `wss://`. The handshake signature covers `wss://<Host header><path>`, and Odoo compares it character for character with `<Relay URL>/ws/<company id>`, so the proxy must preserve the `Host` header, must not rewrite the path, and must serve the relay at the root of its host (path prefixes are not supported). The language model's URL, model and key are not relay settings; Odoo sends them for each session.

```bash
curl -i https://relay.example.com/health        # 200, body "ok"
curl -i https://relay.example.com/ws/1          # 403: no valid signature
```

An nginx example, the session lifecycle and the message reference are in [`docs/relay.md`](docs/relay.md) and [`docs/installation.md`](docs/installation.md#deploy-the-relay).

<a id="use-the-connector-in-odoo"></a>

## 📞 Use the connector in Odoo

- **Receive a call:** your phone or browser phone rings. With screening on you hear who is calling and press 1 to accept. A missed call goes to your voicemail and notifies you.
- **Make a call:** click **Call** next to any phone number, or dial from the browser phone's keypad.
- **See your calls:** **VoiceML › Calls** lists your calls with their recordings, voicemail, transcripts and summaries. Administrators see everyone's.
- **Text a contact:** use Odoo's normal SMS actions; replies arrive in the same record's chatter.
- **Call a contact with an AI agent:** press **AI Call** on a contact that has recorded consent, then **Call the Contact** on the agent. The same model method can be used from an automation.
- **Work from CRM:** open **VoiceML Calls** on a lead or opportunity, or use **Call via Callback**.

The day-to-day guide is [`docs/user-guide.md`](docs/user-guide.md).

<a id="security-model"></a>

## 🛡️ Security model

| Party | Reaches | How it is authenticated |
| --- | --- | --- |
| Provider | `/voiceml/webhook/*` and the relay's `/ws/` | `X-Twilio-Signature` (HMAC-SHA1 with the account's API key), checked first, failing closed |
| Caller | Nothing directly | Not authenticated. Speech, key presses and SMS text are data; caller ID can be forged |
| Language model | Nothing directly | Its output is untrusted and validated before any effect |
| Relay | Four methods on `voiceml.call` | An API key of a technical user that has no other model access |
| Odoo users | The Odoo interface | Odoo sign-in, groups and multi-company record rules |

- The account's API key never leaves Odoo: the relay asks Odoo to verify handshake signatures.
- The language model key is handed to the relay only for a live session. The relay's Odoo key lives only in the relay's environment.
- Stored markup templates render in a Jinja sandbox; stored Python runs only through Odoo's `safe_eval`.
- SIDs match strict patterns, phone numbers must be E.164, statuses come from allow-lists, and form values are length-capped.

The complete model, including every elevation of rights, is in [`docs/security.md`](docs/security.md).

<a id="verification"></a>

## 🧪 Verification

### Automated checks

```bash
# 1. Lint and formatting for every component
pre-commit run --all-files

# 2. Odoo tests (Odoo 19.0 + PostgreSQL + Chrome, in Docker)
docker network create vml-test
docker run -d --name vml-db --network vml-test \
  -e POSTGRES_USER=odoo -e POSTGRES_PASSWORD=odoo -e POSTGRES_DB=postgres postgres:16
docker build -t voiceml-odoo:test docker/odoo
docker build -t voiceml-odoo:chrome docker/odoo-test
docker run --rm --network vml-test \
  -e HOST=vml-db -e USER=odoo -e PASSWORD=odoo \
  -e VOICEML_TEST_PROVIDER=voiceml \
  -v "$PWD":/mnt/extra-addons:ro voiceml-odoo:chrome \
  odoo -d test -i voiceml_connector,voiceml_crm,voiceml_twilio_phone,voiceml_twilio_inbound \
       --test-enable \
       --test-tags /voiceml_connector,/voiceml_crm,/voiceml_twilio_phone,/voiceml_twilio_inbound \
       --stop-after-init

# 3. Relay tests and types
cd voiceml_relay && pip install -e '.[test]' && pytest --cov && mypy
```

Run step 2 a second time with `VOICEML_TEST_PROVIDER=twilio`: the variable selects the provider profile the whole suite runs under. The relay suite runs every test once per profile on its own.

No test touches the network. The SDK runs through an `httpx.MockTransport`, webhook tests sign real HTTP requests with the SDK's own signature function, and the relay tests start a real server on a loopback port against a fake Odoo and a fake language model. The Odoo suite covers the routing matrix, signature failures, sandbox escape attempts, consent and calling-window refusals, the relay methods, SMS in both directions, access rights for every group, query counts on the hot routes, and, with the Twilio add-ons installed, the browser phone on Twilio in a real browser. The relay suite covers the handshake, full conversations with tool calls, interruptions, key presses, transfers, every limit, an Odoo outage, and malformed and oversized frames.

### Required live checks

Before a production rollout, verify against a real account, with real numbers you own:

- account sync, and every routing path: user, ring group, menu, app, agent, and a SIP call to an extension;
- screening accepted and declined, voicemail, voicemail transcription, and recording download;
- browser phone registration, two-way audio, hold, DTMF and transfer;
- click-to-call from the browser and by callback, and caller-ID verification;
- with the Twilio add-ons: a browser call that is answered, a caller reaching the browser through a number routed to a user, and the note on a CRM record;
- SMS in both directions with delivery receipts;
- an inbound agent call using each tool, a transfer to a person, an outbound agent call with consent and one refused without it;
- a tampered webhook and a tampered relay handshake, both rejected.

<a id="troubleshooting"></a>

## 🔧 Troubleshooting

| Symptom | What to check |
| --- | --- |
| Every webhook answers `403` | `web.base.url` must be exactly the public `https://` address the provider calls; the proxy must not change the path or query string; the API key must be the one the provider signs with (on Twilio, the Auth Token); the request's `AccountSid` must be the company's |
| A webhook answers `404` | The module is not installed in the database that received the request; check `dbfilter` |
| Saving a number fails | The base URL is not `https://`, the account credentials are wrong, or more than one destination is set |
| "Sorry, this number cannot take calls right now." | The number has no destination |
| The user's phone does not ring | The user has no **VoiceML Phone**, or the number is routed elsewhere |
| The browser phone never shows **Ready**, or shows **Sign-in refused** | The extension's user and domain mapping, SIP registration enabled on the domain, the password (an administrator presses **Rotate Password**, then the user presses **Retry**), and secure WebSocket access to the domain from the browser (port 8443 on VoiceML, 443 on Twilio) |
| On Twilio, the phone shows **Offline**, or **No phone extension** | The Twilio Browser Transport switch, the API key pair and the TwiML App SID. Without a token the panel is unconfigured and **Call** is a click-to-call by callback. See [Twilio browser phone](docs/twilio-browser-phone.md) |
| On Twilio, every call from the browser ends at once | **Route Browser Calls to Odoo** was not pressed, so the TwiML App's Voice URL does not point at this Odoo. Check too that the user has a validated caller ID of the company, or that the company has a default one |
| A recording never appears | The **VoiceML: download recordings and voicemail** scheduled job, the size limit `voiceml_connector.max_recording_bytes`, and whether the provider still holds the file |
| SMS stays Pending | **Send SMS via VoiceML**, the default SMS number, and whether status callbacks reach Odoo |
| The caller hears the greeting, then the call drops | The relay is unreachable on its `wss://` URL, the proxy rewrites `Host` or the path, or the company's **Relay URL** differs from the public one |
| The relay answers `503` on `/ws/<id>` | It cannot reach Odoo, or its session cap is reached |
| The relay exits at start | A missing or invalid environment variable; the message names every problem |
| An outbound agent call is refused | The contact's consent fields, the agent's calling window, or the account setup |

The symptom-by-symptom guide is [`docs/troubleshooting.md`](docs/troubleshooting.md).

<a id="repository-layout"></a>

## 🗂️ Repository layout

```text
voiceml_connector/            The Odoo module
  controllers/main.py         Every HTTP route: the webhook decorator and all handlers
  models/                     Settings, numbers, apps, menus, caller IDs, SIP, calls,
                              recordings and analysis, agents, relay methods, SMS
  tools/                      REST client factory, provider profile loader, TwiML builder,
                              JSON Schema subset, SMS sender
  data/                       Provider profile and its schema, technical users, jobs, tools
  security/                   Groups, access rights, record rules
  views/                      Settings, menus, forms, lists
  static/src/phone_field/     The Call button on phone fields
  static/src/webphone/        The sip.js browser phone
  static/lib/sip.js/          Vendored sip.js and its licence
  migrations/                 Upgrade scripts
  tests/                      Odoo test suite

voiceml_crm/                  Optional CRM add-on (leads and opportunities)

voiceml_twilio_phone/         Optional add-on: the browser phone on Twilio (transport, outbound calls)
voiceml_twilio_inbound/       Optional add-on: calls to a user ring the browser on Twilio

voiceml_relay/                The relay service (a separate Python package)
  src/voiceml_relay/
    server.py                 WebSocket endpoint: handshake check, session cap, /health
    session.py                One live call: setup, turns, tools, limits, finish
    llm.py                    Streaming chat completions and the call summary
    odoo.py                   JSON-2 client for the four Odoo methods
    config.py                 Environment variables and structured logging
  tests/                      Relay test suite
  Dockerfile

docker/odoo/                  Odoo 19.0 image with the voiceml package
docker/odoo-test/             The same, plus Chrome for the browser test
compose.yaml                  PostgreSQL + Odoo + relay for local development
docs/                         Architecture, installation, configuration and reference guides
.github/workflows/            Lint, Odoo test (both provider profiles) and relay test workflows
```

<a id="documentation"></a>

## 📖 Documentation

| You want to | Read |
| --- | --- |
| Understand how the pieces fit | [Architecture](docs/architecture.md) |
| Install Odoo, the modules and the relay | [Installation and deployment](docs/installation.md) |
| Set up the account, users, numbers and agents | [Configuration](docs/configuration.md) |
| Use it day to day | [User guide](docs/user-guide.md) |
| Know what happens on each call path | [Call routing](docs/call-routing.md) |
| Look up a webhook's inputs and outputs | [Webhook reference](docs/webhooks.md) |
| Configure or extend the AI voice agent | [AI voice agents](docs/ai-agents.md) |
| Run and operate the relay | [The relay service](docs/relay.md) |
| Send and receive SMS | [SMS](docs/sms.md) |
| Use calls on leads and opportunities | [VoiceML CRM](voiceml_crm/README.md) |
| Use the browser phone on a Twilio company | [Twilio browser phone](docs/twilio-browser-phone.md) |
| Look up a model or field | [Data model](docs/data-model.md) |
| Review who can do what | [Security model](docs/security.md) |
| Switch between VoiceML and Twilio | [Provider profiles](docs/provider-profiles.md) |
| Work on the code | [Development](docs/development.md) |
| Fix something that does not work | [Troubleshooting](docs/troubleshooting.md) |
| Know what it does not do | [Known limitations](docs/limitations.md) |
| Compare it with Oduist Connect | [Side-by-side comparison](docs/comparison.md) |

<a id="development-roadmap"></a>

## 🛠️ Development roadmap

1. Complete live verification against a real VoiceML account and a real Twilio account, and record every difference between the two as a provider-profile value.
2. Add a settings button that mints the relay's API key.
3. Close the gaps listed under [Current limitations](#current-limitations) as live provider behaviour is captured.

<a id="contributing"></a>

## 🤝 Contributing

This connector is **free to use and community driven**: no licence fee, no licence key, no trial period and no licence server. Issues and pull requests are welcome. Three things to keep in mind:

1. **The contract is Twilio's documentation.** Use only documented TwiML verbs and attributes, REST parameters, webhook parameters and ConversationRelay messages. A difference between providers goes in the provider profile, never in an `if`.
2. **Run all three checks** in [Verification](#verification) before proposing a change, under both provider profiles. Fix what a linter reports instead of suppressing it, and keep tests off the network.
3. **Commit messages** follow the OCA form: `[ADD] voiceml_connector: summary`, also `[IMP]` and `[FIX]`.

Conventions, test fixtures and extension points (a call flow, an agent tool, a webhook, a provider difference) are in [`docs/development.md`](docs/development.md).

<a id="third-party-notices"></a>

## 📜 Third-party notices

[sip.js](https://github.com/onsip/SIP.js) (MIT) is vendored for the SIP browser phone and the [Twilio Voice JavaScript SDK](https://github.com/twilio/twilio-voice.js) (Apache-2.0, with BSD and MIT parts) for the Twilio one. Odoo, the `voiceml` SDK and the relay's Python dependencies are installed from package indexes and keep their own licences; see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). Odoo is a trademark of Odoo S.A. and Twilio is a trademark of Twilio Inc.; neither endorses VoiceML or VoiceTel.

Primary development and production infrastructure: [VoiceTel Communications](https://voicetel.com).

<a id="license"></a>

## ⚖️ License

This project is licensed under the [MIT License with the Commons Clause License Condition](LICENSE): you may use, copy, modify and distribute it freely, but you may not Sell it — including offering it to third parties, for a fee, as a hosted or supported product or service whose value derives substantially from this software. Third-party components remain under their own terms; see [Third-party notices](#third-party-notices).

The Odoo manifests declare `Other proprietary` because Odoo's licence list has no entry for MIT with the Commons Clause; the `LICENSE` file is the licence that applies.
