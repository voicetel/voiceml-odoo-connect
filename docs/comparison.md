# VoiceML Connector and Oduist Connect, side by side

Two ways to connect Odoo to a telephony platform. This page sets them next to each other
so you can pick the one that fits.

**VoiceML Connector is free to use and community driven.** There is no licence fee, no
licence key, no trial period, no registration and no licence server. It is developed in
the open; issues and pull requests are welcome.

> **About this comparison.** The Oduist Connect column describes the public repository
> `github.com/oduist/connect_addons_ng`, default branch `19.0`, as read on 2026-12-11,
> using that project's own README, documentation and licence files. The VoiceML
> Connector column describes version 19.0.2.17.0 of this repository, as of 2026-12-20.
> It is a feature-level description. Both projects change; if something here is out of
> date, please open an issue and it will be corrected.

## At a glance

|                             | VoiceML Connector                                                                                                                                | Oduist Connect                                                                               |
| --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------- |
| **Cost of the software**    | **Free**                                                                                                                                         | Paid per module after a 30-day evaluation                                                    |
| **Licence**                 | MIT with the Commons Clause: use, modify and share freely; not for resale                                                                        | Business Source License 1.1; converts to LGPL-3.0-or-later on 2030-07-15                     |
| **Licence key / server**    | None                                                                                                                                             | Per-database instance ID, licence token per module, vendor licence server                    |
| **Development**             | Community driven, in the open                                                                                                                    | Vendor driven (Oduist OÜ)                                                                    |
| **Approach**                | The connector, an optional CRM add-on, an optional add-on carrying Twilio's browser SDK, and one small service, built to one documented contract | A core module plus one module per provider and per business app (27 modules)                 |
| **Telephony providers**     | VoiceML and Twilio, switched by one setting                                                                                                      | Twilio, Telnyx, FreeSWITCH, Asterisk, 3CX, Infobip, Bird, LiveKit                            |
| **VoiceTel VoiceML**        | **Supported, first class**                                                                                                                       | Not shipped; a contributed pull request has been open since October 2026                     |
| **How users take calls**    | On their own phone number, or the browser phone                                                                                                  | Browser softphone, SIP desk phones, or their own phone                                       |
| **AI voice agent**          | Built in, on `<ConversationRelay>`, with any OpenAI-compatible model                                                                             | Add-on modules: ElevenLabs (on Twilio), Telnyx AI Assistants, LiveKit, Pipecat, Dograh       |
| **Multi-company**           | Yes: settings, records and webhooks are scoped per company                                                                                       | One global configuration                                                                     |
| **Webhook signature check** | Always on                                                                                                                                        | On by default; an administrator can switch it off                                            |
| **Odoo**                    | 20.0 Community; 19.0 on its own branch                                                                                                           | Branches for 18.0, 19.0 and 20.0; Community, with Enterprise needed for the Helpdesk modules |
| **Code size**               | About 9,000 lines of Python, JavaScript and XML, not counting tests and the vendored SDK bundles                                                 | About 84,000 lines                                                                           |

## Cost and licensing

|                           | VoiceML Connector                                                                   | Oduist Connect                                                                                            |
| ------------------------- | ----------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------- |
| Price                     | Free                                                                                | A paid licence per module, per Odoo database; prices are published by the vendor                          |
| Evaluation                | Not needed                                                                          | 30 days of production use per module                                                                      |
| After the evaluation      | Nothing changes                                                                     | An unlicensed module stops working: for the core, call logging, routing, messaging and sync               |
| Registration              | None                                                                                | An instance ID is generated per database                                                                  |
| Contact with the vendor   | None. The software talks only to your telephony provider and your model API.        | Contacts the vendor's licence server on install and on demand                                             |
| Use, modify, redistribute | Yes                                                                                 | Source is readable; production use beyond the evaluation needs a commercial licence until the change date |
| Restriction               | You may not sell the software, or a service whose value comes substantially from it | See above                                                                                                 |
| Contributions             | Welcome                                                                             | The vendor maintains the code                                                                             |

Both need a telephony account, and AI agents need a speech and language model somewhere.
Those usage costs are the same kind in either case and are not part of the software's
price.

## Providers

|                                     | VoiceML Connector                                                                   | Oduist Connect                                                       |
| ----------------------------------- | ----------------------------------------------------------------------------------- | -------------------------------------------------------------------- |
| VoiceTel VoiceML                    | Yes                                                                                 | No (open pull request)                                               |
| Twilio                              | Yes                                                                                 | Yes                                                                  |
| Telnyx, Infobip, Bird               | No                                                                                  | Yes                                                                  |
| Self-hosted FreeSWITCH, Asterisk    | No                                                                                  | Yes                                                                  |
| 3CX                                 | No                                                                                  | Yes                                                                  |
| LiveKit (video rooms, SIP)          | No                                                                                  | Yes                                                                  |
| How a provider is added or switched | A setting. Differences live in one profile file, not in branches of the call paths. | A separate module per provider, each with its own menus and settings |
| Several providers in one database   | One per company                                                                     | Yes, with a per-user choice                                          |

## Calls

|                                        | VoiceML Connector                                                                                                                                                                                                                                                                                                                                                                                                                           | Oduist Connect                                                                                           |
| -------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| Route a number to a user               | Yes                                                                                                                                                                                                                                                                                                                                                                                                                                         | Yes                                                                                                      |
| Route a number to a custom call flow   | Yes: markup template, Python snippet or model method                                                                                                                                                                                                                                                                                                                                                                                        | Yes: the same three kinds                                                                                |
| Route a number to an AI agent          | Yes                                                                                                                                                                                                                                                                                                                                                                                                                                         | Yes, with an AI add-on                                                                                   |
| Call screening (press 1 to accept)     | **Yes**, per user                                                                                                                                                                                                                                                                                                                                                                                                                           | Not found                                                                                                |
| Voicemail                              | Yes, per user                                                                                                                                                                                                                                                                                                                                                                                                                               | Yes, per user and per call flow                                                                          |
| Click-to-call from phone fields        | Browser when registered; phone callback otherwise, or by the user's choice, which also places the panel's calls from the user's phone                                                                                                                                                                                                                                                                                                       | Yes, in forms                                                                                            |
| Caller ID per user and company default | Yes                                                                                                                                                                                                                                                                                                                                                                                                                                         | Yes                                                                                                      |
| Verify an external caller ID by call   | Yes                                                                                                                                                                                                                                                                                                                                                                                                                                         | Yes (Twilio)                                                                                             |
| Browser softphone                      | Yes, on the provider's own RTC SDK (VoiceML RTC SDK or Twilio's Voice JavaScript SDK); with several tabs open, one tab holds the phone and its audio, and the others show its call and answer, mute, hold and hang up there                                                                                                                                                                                                                 | **Yes**                                                                                                  |
| SIP domains, credentials, desk phones  | **Yes**: loaded from the account and changed in Odoo, with trunking and BYOC. Desk phones are not provisioned, and Odoo's own calls do not ring them. The browser phone needs none of it                                                                                                                                                                                                                                                    | **Yes**                                                                                                  |
| Extensions                             | Managed, with their user and whether a phone is registered; not dialled from Odoo. The browser phone dials phone numbers, and calls colleagues by name from the panel, with their status (on a call, Do Not Disturb, no phone)                                                                                                                                                                                                              | **Yes**                                                                                                  |
| Visual IVR menus, ring groups          | Ring groups and a spoken menu builder                                                                                                                                                                                                                                                                                                                                                                                                       | **Yes**                                                                                                  |
| Queues, call parking, conferencing     | Inbound queues with agent pickup, call parking and controlled browser-phone conferences, on both providers                                                                                                                                                                                                                                                                                                                                  | Yes, on FreeSWITCH                                                                                       |
| Business hours and holidays            | Weekly schedule per number routed to a user, and holidays on single dates                                                                                                                                                                                                                                                                                                                                                                   | Yes, on FreeSWITCH                                                                                       |
| In-call controls                       | Mute, DTMF, recording by company policy; hold (in the browser on VoiceML, in a queue on Twilio); a second call with the first on hold; blind transfer, and attended transfer after a consultation, to a number or a colleague, and call parking and controlled conferencing, by Odoo through the provider's API; a mini phone during a call, in a window above the others in Chromium-based browsers and in a corner of the page elsewhere  | **In the softphone**                                                                                     |
| Softphone contacts and favorites       | Colleague and Odoo contact search from the dial field (colleagues by name, contacts by name or number), and browser-local favorites of numbers and colleagues                                                                                                                                                                                                                                                                               | Yes                                                                                                      |
| Softphone recent calls                 | The user's latest calls by day, with the outcome from the user's side, call back in one click                                                                                                                                                                                                                                                                                                                                               | Yes                                                                                                      |
| Caller identification in the softphone | The contact's photo and name when one readable contact has the number; open or create the contact during the call. A number card from the caller card, the recent calls, a contact or a conversation: the latest calls and texts with the number, call, text or email, the contact's records in six apps with counts, and a call logged by hand. An **Activities** tab with the user's call activities, called, rescheduled and marked done | Yes                                                                                                      |
| Softphone audio devices and checks     | Microphone choice, and speaker and ringtone choice where the browser can choose an output, kept per browser; a microphone level test and a speaker test tone in the browser; the phone's state and a reconnect button                                                                                                                                                                                                                       | No device choice; a phone checks panel on Telnyx (reconnect, a microphone level test and a speaker test) |
| Record ordinary calls                  | Yes, per number; browser phone calls by a company policy: off, the user's choice (start and stop, several recordings per call) or always                                                                                                                                                                                                                                                                                                    | **Yes**, per user and per call flow                                                                      |
| Recordings stored in Odoo              | Yes, as attachments, with a live fallback (not for browser phone recordings)                                                                                                                                                                                                                                                                                                                                                                | At the provider by default; optional S3 storage                                                          |
| Call prices and account balance        | Yes                                                                                                                                                                                                                                                                                                                                                                                                                                         | Yes (Twilio, Telnyx)                                                                                     |

## AI voice agents

|                                        | VoiceML Connector                                                                                                                                                        | Oduist Connect                                                                              |
| -------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------- |
| Included in the base product           | **Yes**                                                                                                                                                                  | Separate add-on modules                                                                     |
| Technology                             | The provider's `<ConversationRelay>` plus a small relay service                                                                                                          | ElevenLabs Conversational AI, Telnyx AI Assistants, LiveKit Agents, Pipecat, Dograh         |
| Language model                         | **Any OpenAI-compatible endpoint**, including one you host                                                                                                               | Chosen within each vendor's platform                                                        |
| Works on VoiceML                       | **Yes**                                                                                                                                                                  | No                                                                                          |
| Works on Twilio                        | Yes                                                                                                                                                                      | Yes, through ElevenLabs                                                                     |
| Inbound agent calls                    | Yes                                                                                                                                                                      | Yes                                                                                         |
| Outbound agent calls                   | Yes                                                                                                                                                                      | Yes on Telnyx, LiveKit and Dograh                                                           |
| Consent gate for outbound AI calls     | **Yes**: recorded consent, not revoked                                                                                                                                   | Not found                                                                                   |
| Calling window for outbound AI calls   | **Yes**                                                                                                                                                                  | Not found                                                                                   |
| AI disclosure required in the greeting | **Yes**                                                                                                                                                                  | Not found                                                                                   |
| Transfer to a person                   | Yes, to listed users only, with screening and voicemail                                                                                                                  | Yes; Telnyx adds a warm transfer with a briefing                                            |
| Tools                                  | Fixed list of nine: contact lookup and update, create a record, schedule a callback, log a note, transfer, end call, press keys, switch language                         | Broader: calendar booking, helpdesk tickets, sales orders, knowledge base, custom URL tools |
| Tool safety                            | Arguments schema-checked twice; tools act only on the caller's own contact                                                                                               | Depends on the vendor platform and the add-on                                               |
| Limits                                 | Duration, turns, idle time, tool rounds                                                                                                                                  | Vendor-specific                                                                             |
| Transcript and summary on the call     | Yes                                                                                                                                                                      | Yes                                                                                         |
| Transcribe and summarise human calls   | Optional for saved recordings of the last seven days. The recording is uploaded to the configured model API, which must support file transcription and chat completions. | **Yes** (OpenAI, optionally ElevenLabs)                                                     |
| Extra services to run                  | One small relay process                                                                                                                                                  | None for ElevenLabs and Telnyx; a worker or sidecar for LiveKit, Pipecat, Dograh            |

## Messaging

|                                           | VoiceML Connector                                                                                                          | Oduist Connect          |
| ----------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- | ----------------------- |
| Send SMS through Odoo's SMS framework     | Yes                                                                                                                        | Yes                     |
| Choose the sending number                 | Yes                                                                                                                        | Yes                     |
| Delivery receipts and resend              | Yes                                                                                                                        | Yes                     |
| Receive SMS, threaded to the conversation | Yes; in the browser phone too, as conversations by number with unread counts, replied to from the panel, on both providers | Yes                     |
| Create a record from an inbound SMS       | Yes, any model with a chatter, per number                                                                                  | Yes, contacts and leads |
| Coexists with Odoo's `sms_twilio`         | Yes, per company                                                                                                           | Not determined          |
| Inbound picture messages                  | Downloaded attachments; images inline, other supported formats as downloads                                                | Shown inline            |
| Outbound picture messages                 | Composer and browser panel, capability-checked and queued, up to ten supported attachments totaling 5 MB                   | Not determined          |
| WhatsApp                                  | No                                                                                                                         | **Yes**, with templates |
| RCS                                       | No                                                                                                                         | Yes, on Telnyx          |

## Odoo integration

|                                                   | VoiceML Connector                                                                                                                  | Oduist Connect                  |
| ------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- | ------------------------------- |
| Call log with contact matching                    | Yes. Browser-phone calls are logged when the provider reports the leg to the destination.                                          | Yes                             |
| Note when a call ends                             | On the contact and on the linked lead or opportunity with the CRM add-on                                                           | Yes, also on linked records     |
| Link calls to business records                    | Create or link one record of a number's target model (any chatter model), manually or automatically                                | **Yes**, one bridge module each |
| CRM call history and automatic lead matching      | Optional [VoiceML CRM](../voiceml_crm/README.md): callback and browser call linking, unique matches, and recorded-call summaries   | Yes, with the CRM bridge        |
| Create a lead or ticket automatically from a call | Yes, from a number's record target                                                                                                 | **Yes**, by rule                |
| Live call panel and incoming-call pop-up          | The browser phone opens for incoming calls to a user with **Ring Browser Phone**, with an optional desktop alert that names nobody | **Yes**                         |
| Missed-call notification                          | Yes                                                                                                                                | Yes                             |

## Security

|                            | VoiceML Connector                                                                                           | Oduist Connect                                                   |
| -------------------------- | ----------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------- |
| Webhook request signatures | Always checked; cannot be disabled; fails closed                                                            | Checked by default; can be disabled by an administrator          |
| Multi-company isolation    | Yes: record rules on every model, webhooks scoped to one company                                            | Not scoped by company                                            |
| Webhooks run as            | A technical user with one group, limited to the request's company                                           | A dedicated internal webhook user                                |
| Users see                  | Their own calls, calls between them and a colleague, and those of their ring groups; administrators see all | Their own calls, messages and recordings; administrators see all |
| API key visibility         | System administrators only; they alone can also change where the keys are sent                              | Settings managers only                                           |
| Custom call-flow code      | Sandboxed template or `safe_eval`; administrators only                                                      | Templated markup or administrator-written Python                 |
| Amount of code to review   | About 9,000 lines, not counting tests and the vendored SDK bundles                                          | About 84,000 lines                                               |

## Running it

|                           | VoiceML Connector                                                                             | Oduist Connect                                                                            |
| ------------------------- | --------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------- |
| Public HTTPS URL for Odoo | Required                                                                                      | Required for cloud providers                                                              |
| Extra services            | None for calls and SMS; the relay for AI agents                                               | None for cloud providers; containers and sidecars for self-hosted PBX and some AI options |
| Python dependencies       | `voiceml`, `phonenumbers` and `httpx` for the modules; `httpx` and `websockets` for the relay | Per provider: `twilio`, `telnyx`, `openai`, `elevenlabs`, and others                      |
| Docker assets             | Compose file, Odoo image, relay image                                                         | FreeSWITCH image, firewall service, agent and sidecar images                              |

## Quality and documentation

|                        | VoiceML Connector                                                                                                                  | Oduist Connect                                                                                                      |
| ---------------------- | ---------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| Automated tests        | 253 Odoo tests across the connector and both add-ons, and 104 relay tests, run under both provider profiles; 84 Hoot browser tests | About 1,300 Python tests across the modules; no browser tests                                                       |
| Continuous integration | Workflows for linting, for the Odoo suite under both provider profiles, and for the relay's tests, types and 95% coverage floor    | A documentation build; no test workflow in the repository                                                           |
| Type checking          | The relay passes `mypy --strict`                                                                                                   | Not determined                                                                                                      |
| Documentation          | This set: 17 pages                                                                                                                 | A documentation site and an in-app guide                                                                            |
| Maturity               | New. Automated tests and live provider verification are complete.                                                                  | About ten months of active development; some modules are marked by their own documentation as not yet verified live |
| Releases               | 19.0.2.17.0                                                                                                                        | Versioned per module; no published releases                                                                         |

## Where Oduist Connect does more

Choose it if you need any of these today:

- SIP desk phones that calls in Odoo ring, or calls to an extension;
- queues;
- WhatsApp or RCS;
- a provider other than VoiceML or Twilio, or a self-hosted PBX;
- dedicated call-history integrations for tickets, orders and invoices;
- Odoo 18.0 or 20.0.

## Where VoiceML Connector does more

Choose it if these matter to you:

- **It is free.** No licence fee, no key, no expiry, no licence server.
- **It is community driven.** The code is open to read, change and improve, and small
  enough to read in a day or two.
- **VoiceML is supported**, alongside Twilio, with one switch between them.
- **The AI agent is built in** and uses whichever language model you choose, including
  one you run yourself.
- **Outbound AI calls are gated** by recorded consent, a calling window and a required
  AI disclosure.
- **Call screening** keeps a mobile's voicemail from taking business calls.
- **Multi-company** is supported throughout.
- **Signature checks cannot be switched off**, and every webhook runs with minimal
  rights.
- **Nobody needs new hardware**: people answer on the phone they already have, or in the
  browser phone.

## Summary

Oduist Connect is a broad commercial suite: many providers, a softphone, SIP, IVR,
WhatsApp and bridges into most Odoo apps, licensed per module.

VoiceML Connector is a small, free, community-driven connector that does a narrower job:
calls and SMS on your own phones or a browser phone, call flows, record linking, an
optional CRM add-on for leads and opportunities, transcripts and summaries of recorded
calls through a model API you choose, and an AI voice agent, on VoiceML or Twilio, with
security and multi-company built in from the start.
