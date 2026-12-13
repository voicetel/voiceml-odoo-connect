# VoiceML Connector documentation

This repository holds three components that work together, and two optional add-ons for
a company whose provider is Twilio:

- **`voiceml_connector`**: an Odoo 19.0 Community module. It routes calls to your
  numbers, logs calls, stores recordings and voicemail, sends and receives SMS, places
  click-to-call and AI-agent calls, runs the browser phone, and holds all configuration.
- **`voiceml_crm`**: an optional Odoo add-on that depends on `crm` and
  `voiceml_connector`. It links calls to leads and opportunities.
- **`voiceml_relay`**: a small Python service. It is the WebSocket endpoint that
  `<Connect><ConversationRelay>` connects to when a call reaches an AI voice agent. It
  streams a language model's replies and runs the agent's tools through Odoo.
- **`voiceml_twilio_phone`** (optional): the browser phone on a Twilio company, placed
  on Twilio's Voice JavaScript SDK, and the calls its users place from the browser.
- **`voiceml_twilio_inbound`** (optional, needs the previous one): calls to a user ring
  that user's browser next to their phone.

All three are written to Twilio's documented TwiML, REST API and ConversationRelay
contract, so the same code runs against VoiceTel VoiceML and against Twilio. The only
place the two providers differ in the connector and the relay is one file, the
[provider profile](provider-profiles.md). What only Twilio offers, its browser phone
transport, is in the two add-ons; see [Twilio browser phone](twilio-browser-phone.md).

## Where to start

| You want to                                   | Read                                            |
| --------------------------------------------- | ----------------------------------------------- |
| Understand how the pieces fit                 | [Architecture](architecture.md)                 |
| Install Odoo, the modules and the relay       | [Installation and deployment](installation.md)  |
| Set up the account, users, numbers and agents | [Configuration](configuration.md)               |
| Use it day to day                             | [User guide](user-guide.md)                     |
| Use calls on leads and opportunities          | [VoiceML CRM](../voiceml_crm/README.md)         |
| Use the browser phone on a Twilio company     | [Twilio browser phone](twilio-browser-phone.md) |
| Know what happens on each call path           | [Call routing](call-routing.md)                 |
| Look up a webhook's inputs and outputs        | [Webhook reference](webhooks.md)                |
| Configure or extend the AI voice agent        | [AI voice agents](ai-agents.md)                 |
| Run and operate the relay                     | [The relay service](relay.md)                   |
| Send and receive SMS                          | [SMS](sms.md)                                   |
| Look up a model or field                      | [Data model](data-model.md)                     |
| Review who can do what                        | [Security model](security.md)                   |
| Switch between VoiceML and Twilio             | [Provider profiles](provider-profiles.md)       |
| Work on the code                              | [Development](development.md)                   |
| Fix something that does not work              | [Troubleshooting](troubleshooting.md)           |
| Know what it does not do                      | [Known limitations](limitations.md)             |
| Compare it with Oduist Connect                | [Side-by-side comparison](comparison.md)        |

## What it does

- **Inbound calls.** Each number routes to one destination: a user (rung on their own
  phone, with optional call screening and voicemail), a ring group, a spoken menu, an
  app (a markup template, a Python snippet or a model method), or an AI agent.
- **Browser phone.** A user mapped to a VoiceML SIP credential gets a phone icon in the
  web client that registers over WebSocket and dials, answers, mutes, holds and resumes,
  sends DTMF and transfers. It searches contacts and keeps favourites. SIP calls to the
  user's extension ring it. On a Twilio company the two optional add-ons register the
  same phone icon with Twilio's Voice JavaScript SDK; a user opted in by an
  administrator also has calls to their number ring the browser.
- **Click-to-call.** Every phone field gets a Call button. With a registered browser
  phone it dials from the browser. Otherwise it rings the user's own phone first, then
  dials the number with the user's caller ID.
- **Business hours.** A number routed to a user can answer only inside a weekly schedule
  and its holidays, each one date; outside it, play a message or go to voicemail.
- **Call log.** Every call is a `voiceml.call` record with direction, numbers, contact,
  user, status, duration and price, and a one-line note on the contact when it ends. A
  missed call notifies the user.
- **Recordings, voicemail and transcription.** Audio is downloaded into Odoo attachments
  by a scheduled job, with a live fallback; ordinary calls to a user can be recorded,
  and voicemail can be transcribed (US English).
- **Recorded-call analysis.** Optionally, each stored recording of an ordinary call is
  transcribed and summarised through the company's model API, and both are kept on the
  call.
- **Record linking.** A call can create or link a business record of a number's target
  model, automatically or with the **Create Record** button.
- **CRM.** With the optional `voiceml_crm` add-on: call history and the latest
  recorded-call summary on a lead or opportunity, **Call via Callback**, automatic
  linking of a call to the one open lead with that number, and **Create CRM Lead** on a
  call.
- **SMS.** Outbound through Odoo's standard SMS framework with delivery receipts;
  inbound threaded to the conversation that last texted that number.
- **AI voice agents.** An agent answers a number or calls a contact, talks through a
  language model, and can use a fixed list of tools (look up or update the caller's
  contact, create a record, schedule a callback, log a note, transfer to a person, end
  the call, press keys, switch language).
- **Caller IDs.** Account numbers and external numbers verified by a call.
- **Multi-company.** Every setting and record belongs to a company; one account is
  linked to one company.

## What it deliberately leaves out

- **No SIP beyond the browser phone.** SIP domains, credential lists and credentials are
  synced from VoiceML to drive the browser phone; desk-phone provisioning, SIP trunking
  and BYOC are not managed here.
- **No queues or call parking**, no attended transfer or conferencing, and no WhatsApp,
  RCS or fax.

See [Known limitations](limitations.md) for the full list.

## Requirements at a glance

- Odoo 19.0 Community (PostgreSQL), with the modules `base`, `mail`, `phone_validation`,
  `rpc`, `sms` and `web` (all standard). The CRM add-on also needs `crm`.
- The Python packages `voiceml` (0.9.5 is the tested version), `phonenumbers` and
  `httpx` in Odoo's environment.
- A VoiceML or Twilio account: Account SID and API key (for Twilio, the Auth Token).
- For the browser phone on VoiceML: a SIP domain with registration enabled on the
  provider, and browser microphone permission.
- For the browser phone on Twilio: the two optional add-ons, a Twilio API key pair and a
  TwiML App on the account.
- A public `https://` URL for Odoo. Webhooks are signed against it.
- For AI agents: the relay reachable on a public `wss://` URL, and an OpenAI-compatible
  chat completions endpoint.
- For recorded-call analysis: a model API that offers both `/audio/transcriptions` and
  `/chat/completions`. The relay is not needed for it.

## Free and community driven

The software is free to use: no licence fee, no licence key, no trial period and no
licence server. It is developed in the open, and issues and pull requests are welcome.

## Licence

MIT with the Commons Clause licence condition: you may use, modify and share the
software, but not sell it. See `LICENSE` at the repository root and in each component.
Third-party packages are listed in `THIRD_PARTY_NOTICES.md`.
