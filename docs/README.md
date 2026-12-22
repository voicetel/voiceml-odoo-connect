# VoiceML Connector documentation

This repository holds three components that work together, and one optional add-on for a
company whose provider is Twilio:

- **`voiceml_connector`**: an Odoo 20.0 Community module. It routes calls to your
  numbers, logs calls, stores recordings and voicemail, sends and receives SMS, places
  click-to-call and AI-agent calls, runs the browser phone, and holds all configuration.
- **`voiceml_crm`**: an optional Odoo add-on that depends on `crm` and
  `voiceml_connector`. It links calls to leads and opportunities.
- **`voiceml_relay`**: a small Python service. It is the WebSocket endpoint that
  `<Connect><ConversationRelay>` connects to when a call reaches an AI voice agent. It
  streams a language model's replies and runs the agent's tools through Odoo.
- **`voiceml_twilio_phone`** (optional):
  [Twilio's Voice JavaScript SDK](https://github.com/twilio/twilio-voice.js) for the
  browser phone on a Twilio company, and tells the connector that a Twilio company has a
  browser phone SDK. It holds nothing else; the phone itself is the connector's.

All three are written to Twilio's documented TwiML, REST API and ConversationRelay
contract, so the same code runs against [VoiceTel](https://voicetel.com)
[VoiceML](https://voicetel.com/voiceml/) and against Twilio. The only place the two
providers differ in the connector and the relay is one file, the
[provider profile](provider-profiles.md). The browser phone is one implementation for
both providers too: the browser runs the provider's own RTC SDK (the
[VoiceML RTC SDK](https://github.com/voicetel/voiceml-rtc-sdk) or
[Twilio's Voice JavaScript SDK](https://github.com/twilio/twilio-voice.js)), and only
the SDK file differs; see [Browser phone](browser-phone.md).

## Where to start

| You want to                                   | Read                                           |
| --------------------------------------------- | ---------------------------------------------- |
| Understand how the pieces fit                 | [Architecture](architecture.md)                |
| Get to a first call                           | [Getting started](getting-started.md)          |
| Install Odoo, the modules and the relay       | [Installation and deployment](installation.md) |
| Upgrade to a new release                      | [Upgrading](upgrading.md)                      |
| Set up the account, users, numbers and agents | [Configuration](configuration.md)              |
| Use it day to day                             | [User guide](user-guide.md)                    |
| Use calls on leads and opportunities          | [VoiceML CRM](../voiceml_crm/README.md)        |
| Set up and use the browser phone              | [Browser phone](browser-phone.md)              |
| Manage SIP domains, desk phones and trunks    | [SIP](sip.md)                                  |
| Know what happens on each call path           | [Call routing](call-routing.md)                |
| Look up a webhook's inputs and outputs        | [Webhook reference](webhooks.md)               |
| Configure or extend the AI voice agent        | [AI voice agents](ai-agents.md)                |
| Run and operate the relay                     | [The relay service](relay.md)                  |
| Send and receive SMS                          | [SMS](sms.md)                                  |
| Look up a model or field                      | [Data model](data-model.md)                    |
| Review who can do what                        | [Security model](security.md)                  |
| Switch between VoiceML and Twilio             | [Provider profiles](provider-profiles.md)      |
| Work on the code                              | [Development](development.md)                  |
| Fix something that does not work              | [Troubleshooting](troubleshooting.md)          |
| Know what it does not do                      | [Known limitations](limitations.md)            |
| Compare it with Oduist Connect                | [Side-by-side comparison](comparison.md)       |

Interface text is quoted as Odoo shows it: buttons, labels and menu paths are bold and
keep Odoo's American spelling, while the prose is British.

## What it does

- **Inbound calls.** Each number routes to one destination: a user (rung on their own
  phone, the browser phone or both, with optional call screening and voicemail), a ring
  group, a queue, a spoken menu, an app (a markup template, a Python snippet or a model
  method), or an AI agent.
- **Inbound queues.** A number can route to a company queue. Callers hear their
  position, and agents pick up waiting calls from the browser phone's **Queues** tab; a
  full queue, a timeout or an abandoned call takes the fallback.
- **Browser phone.** On both providers, a phone icon in the web client registers with
  the provider's RTC SDK on a short-lived access token from Odoo, and dials phone
  numbers, answers, rejects, mutes and sends DTMF. It holds and resumes calls: in the
  call itself on VoiceML, and on Twilio through a hold queue that Odoo manages on the
  provider's side. A second call during a call can be answered with the first on hold.
  Odoo makes blind transfers, and attended transfers after a consultation, to a phone
  number or to a colleague, on the provider's side, and the call log records who
  transferred the call and to whom. A controlled conference invites numbers or
  colleagues, shows participant state and ends with the host or with each guest's own
  hang-up. A call can be parked in one of the company's slots for any colleague to pick
  up from their own browser phone; one nobody picks up within three minutes rings the
  user who parked it. It searches colleagues and contacts, calls colleagues by name with
  their status, and keeps favourites. On VoiceML, when the company switches it on, a
  colleague can be called with video. Its **Messages** tab shows the user's texts as
  conversations by number, with unread counts, and sends replies through the company's
  SMS sending. A number card shows a number's contact, its latest calls and texts and
  the contact's records in other apps, and logs a call made elsewhere; the
  **Activities** tab lists the user's call activities to call, reschedule or mark done.
  A user with **Ring Browser Phone** has calls to them ring the browser, alone or next
  to their own phone; **Do Not Disturb** stops anything ringing them for a while.
  Practice mode swaps the phone for a simulated one, with no setup, for training: its
  calls reach nobody and are not logged. During a call the panel shrinks to a mini
  phone, in a window of its own where the browser offers Picture-in-Picture. With
  several Odoo tabs open, one holds the phone and the others show and control its call.
- **Click-to-call.** Odoo's Call buttons call through VoiceML, and lists get one too.
  With a registered browser phone it dials from the browser. Otherwise it rings the
  user's own phone first, then dials the number with the user's caller ID.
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
- **SMS and MMS.** Outbound through Odoo's standard SMS framework with delivery
  receipts, with up to ten pictures or files totalling 5 MB from a sending number that
  supports MMS; inbound threaded to the conversation that last texted that number, its
  pictures and supported files kept as attachments, and shown in the browser phone's
  conversations.
- **SIP.** The account's SIP domains, extensions, credential lists, IP access lists,
  trunking and BYOC are loaded into Odoo and changed from it; **New Extension** gives a
  user a desk phone or softphone line. On VoiceML an extension can be called from the
  panel, a user's preferred extension rings with their phone and browser, and a desk
  phone's calls go through Odoo. See [SIP](sip.md).
- **AI voice agents.** An agent answers a number or calls a contact, talks through a
  language model, and can use a fixed list of tools (look up or update the caller's
  contact, create a record, schedule a callback, log a note, transfer to a person, end
  the call, press keys, switch language).
- **Caller IDs.** Account numbers and external numbers verified by a call.
- **Multi-company.** Every setting and record belongs to a company; one account is
  linked to one company.

## What it deliberately leaves out

- **SIP calling is VoiceML only, and phones are not provisioned.** SIP domains,
  extensions, trunking and BYOC are managed from Odoo on both providers (see
  [SIP](sip.md)); on VoiceML a user's preferred extension rings with their phone and
  browser, and a desk phone's calls go through Odoo. You enter the extension and its
  password in the phone yourself.
- **No WhatsApp, RCS or fax.**

See [Known limitations](limitations.md) for the full list.

## Requirements at a glance

- Odoo 20.0 Community (PostgreSQL 16 or later), with the modules `base`, `bus`, `mail`,
  `phone_validation`, `rpc`, `sms` and `web` (all standard). The CRM add-on also needs
  `crm`.
- The Python packages `voiceml` (0.9.9 or later), `packaging`, `phonenumbers` and
  `httpx` in Odoo's environment.
- A VoiceML or Twilio account: Account SID and API key (for Twilio, the Auth Token).
- For the browser phone: a signing key and a TwiML App on the account (Odoo can create
  the app), and browser microphone permission. On VoiceML the browser needs secure
  WebSocket access to the account's client domain on port 8443 and outbound UDP to the
  platform's media servers, which host no TURN relay. On Twilio, the optional
  `voiceml_twilio_phone` add-on.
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
