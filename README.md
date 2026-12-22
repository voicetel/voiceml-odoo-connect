# 📞 VoiceML Connector for Odoo

**A free, community-driven telephony connector for Odoo 19: inbound call routing, a WebRTC browser phone, click-to-call, call logging, recordings and voicemail, SMS, CRM linking, and AI voice agents on [VoiceTel](https://voicetel.com) [VoiceML](https://voicetel.com/voiceml/).**

This repository connects Odoo 19.0 Community to [VoiceML](https://voicetel.com/voiceml/), [VoiceTel](https://voicetel.com)'s Twilio-compatible voice and messaging platform. Calls to your numbers ring a user or a ring group, wait in a queue, or go to a spoken menu, a call-flow app or an AI voice agent; calls, recordings, voicemail, transcripts and texts are logged in Odoo, on the contact when the number matches one. The code is written only to Twilio's documented TwiML, REST API and ConversationRelay contract, so the same modules and the same relay run against Twilio too when the provider is switched in the settings. The browser phone runs the provider's own RTC SDK in the browser, the [VoiceML RTC SDK](https://github.com/voicetel/voiceml-rtc-sdk) or [Twilio's Voice JavaScript SDK](https://github.com/twilio/twilio-voice.js); the optional `voiceml_twilio_phone` add-on ships Twilio's.

Each Odoo version has its own branch: [`19.0`](https://github.com/voicetel/voiceml-odoo-connect/tree/19.0) for Odoo 19 and [`20.0`](https://github.com/voicetel/voiceml-odoo-connect/tree/20.0) for Odoo 20. The first two numbers of a module's version are the Odoo version, and the rest is the same release of the connector on both.

[![Odoo 19.0](https://img.shields.io/badge/Odoo-19.0%20Community-875A7B)](https://github.com/voicetel/voiceml-odoo-connect/tree/19.0)
[![Odoo 20.0](https://img.shields.io/badge/also%20for-Odoo%2020.0-lightgrey)](https://github.com/voicetel/voiceml-odoo-connect/tree/20.0)
![Python](https://img.shields.io/badge/relay-python%20%E2%89%A53.10-blue)
![License](https://img.shields.io/badge/license-MIT%20%2B%20Commons%20Clause-green)
![Tests](https://img.shields.io/badge/tests-Odoo%20%2B%20browser%20%2B%20relay-brightgreen)
![Calling](https://img.shields.io/badge/calling-PSTN%20%2B%20WebRTC-blue)
![Messaging](https://img.shields.io/badge/messaging-SMS%20%2B%20MMS-blue)
![Providers](https://img.shields.io/badge/providers-VoiceML%20%7C%20Twilio-blue)

**Links:** [VoiceML](https://voicetel.com/voiceml/) · [VoiceML reference](https://voiceml.com) · [VoiceTel](https://voicetel.com) · [VoiceML RTC SDK](https://github.com/voicetel/voiceml-rtc-sdk) · [VoiceML Python SDK](https://github.com/voicetel/voiceml-python-sdk) · [all VoiceML SDKs](https://github.com/voicetel/voiceml-sdks) · [Twilio Voice JavaScript SDK](https://github.com/twilio/twilio-voice.js) · branches [`19.0`](https://github.com/voicetel/voiceml-odoo-connect/tree/19.0) and [`20.0`](https://github.com/voicetel/voiceml-odoo-connect/tree/20.0)

> **Status:** The Odoo modules and the relay are covered by automated tests that run against mock providers, under both provider profiles. Live provider verification is complete. See [Current limitations](#current-limitations) and [Verification](#verification).

![The browser phone ringing over a contact's page in Odoo, with the caller's name and the Answer and Reject buttons](docs/images/incoming-call.png)

*The browser phone on a contact's page. The call log, AI agent transcripts, CRM and settings are in the [screenshots](docs/screenshots.md); all names and numbers in them are fictional.*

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
                            ▼                                   │ WSS + WebRTC audio (VoiceML RTC SDK
                 ┌─────────────────────┐                        │ or Twilio's Voice SDK browser phone)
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
- **Media plane for people:** a user is reached on their own phone (with optional call screening), on the browser phone, or on both. The browser phone runs the provider's RTC SDK on a one-hour access token signed by Odoo and carries WebRTC audio directly between the browser and the provider. Blind and attended transfer and call parking are done by Odoo through the REST API, on the other parties' legs. Hold is done in the call by the [VoiceML RTC SDK](https://github.com/voicetel/voiceml-rtc-sdk) on VoiceML, and by Odoo through the REST API on Twilio.
- **AI agent plane:** a call to an agent is handed to `<Connect><ConversationRelay>`. The relay validates the handshake signature through Odoo, streams a language model's reply as speech tokens, and runs the agent's tools through Odoo. Odoo creates the call record before it returns `<Connect>`, and the relay learns everything about the call from the Call SID; no call data travels in markup.
- **One contract, two providers:** there is no provider-specific branch in the connector or the relay. Provider differences are values in one file, the [provider profile](docs/provider-profiles.md). The browser phone is one implementation too: both SDKs have the same `Device`/`Call` API and access-token format, so the panel, the token, the tickets and all server code are shared, and only the SDK file that is loaded differs.

The full description, with sequence diagrams, is in [`docs/architecture.md`](docs/architecture.md) and [`docs/call-routing.md`](docs/call-routing.md).

<a id="components"></a>

## 📦 Components

| Component | What it is | Needed for |
| --- | --- | --- |
| [`voiceml_connector`](voiceml_connector/) | Odoo 19.0 module: settings, routing webhooks, call log, recordings, SMS, browser phone, agent definitions and the agent's tools | Everything |
| [`voiceml_crm`](voiceml_crm/) | Optional Odoo add-on: call history, callback dialling and call summaries on CRM leads and opportunities | Odoo CRM users |
| [`voiceml_relay`](voiceml_relay/) | Standalone Python service: the WebSocket endpoint for ConversationRelay | AI voice agents only |
| [`voiceml_twilio_phone`](voiceml_twilio_phone/) | Optional Odoo add-on: [Twilio's Voice JavaScript SDK](https://github.com/twilio/twilio-voice.js) for the browser phone on a Twilio company | A browser phone on a Twilio company |

Calls, the browser phone, click-to-call, voicemail and SMS work without the relay.

<a id="features"></a>

## ✨ Features

### Inbound call routing

- Each number routes to one destination: a **user**, a **ring group**, a **queue**, a **spoken menu**, an **app** or an **AI agent**.
- **Call screening:** the user hears who is calling and presses 1 to accept, so a mobile's own voicemail never takes the call.
- **Ring groups** ring up to ten members at once; the first to answer takes the call, and every member can see the call and its voicemail.
- **Spoken menus** built in Odoo: a welcome message and one option per key (dial a user, dial a number, open a submenu, hang up).
- **Business hours:** a weekly schedule per number, including hours that run past midnight, and holidays that close a date or give it its own hours; outside the schedule, a closed message or voicemail.
- **Apps** for custom call flows: a sandboxed Jinja markup template, a `safe_eval` Python snippet, or a `voiceml_route_*` model method in your own module.
- **Voicemail** per user and per ring group, with a custom greeting, a notification, and optional transcription by the provider.

### Browser phone and click-to-call

<p>
  <img src="docs/images/phone-active-call.png" width="260" align="top" alt="The phone during a call: the caller, the time, the keypad, and buttons to hang up, mute, hold, transfer and record">
  <img src="docs/images/phone-keypad.png" width="260" align="top" alt="The keypad with part of a name typed: a colleague who is on a call, and a contact">
  <img src="docs/images/phone-recent.png" width="260" align="top" alt="Recent calls by day, with answered and missed calls and a voicemail">
</p>

- A **browser phone** in the Odoo web client, on both providers, built on the provider's official RTC SDK: the [VoiceML RTC SDK](https://github.com/voicetel/voiceml-rtc-sdk) on VoiceML, [Twilio's Voice JavaScript SDK](https://github.com/twilio/twilio-voice.js) on Twilio (with the optional `voiceml_twilio_phone` add-on). Dial phone numbers, answer, reject, mute and send DTMF, also from the computer keyboard.
- **In the panel:** a dial field that searches colleagues by name and contacts by name or number, a **Recent** tab with the user's latest calls and what became of each (answered, missed, voicemail, no answer, busy), favourites of numbers and colleagues, and a caller card with the contact's photo and name, **Open contact** or **Create contact**, or the colleague's name and photo. During a call the systray shows its duration and a **Hang up** button. The ringer can be muted, and optional desktop alerts announce a call to a hidden page without naming the caller. Call errors say what to check: the microphone, the network or the firewall.
- **Audio devices and phone checks:** in the panel's audio view, open during a call too, the user chooses the microphone, and the speaker and ringtone where the browser can choose an output; the choices are remembered per user in each browser. It tests the microphone's level and plays a test tone, both in the browser with nothing recorded or sent, shows whether the phone is connected, and signs it in again with **Reconnect**. A device unplugged during a call is reported.
- It registers with a **one-hour access token** that Odoo signs with a signing key of the account; the token names only the user's identity and grants and contains no call data. The browser never receives a password or the signing secret.
- **Calls from the browser are authorised by Odoo** with a single-use ticket before they start, and logged from the provider's own call events, also on the CRM lead a call was placed from.
- **Hold and resume.** On VoiceML the SDK holds the call without ending it: the same call stays up, the other party may hear the platform's hold music, and the same call resumes. On Twilio, Odoo moves the other party to a hold queue through the REST API, and a new browser call brings them back; a call held this way survives a page reload and is shown in the tab with the phone.
- **A second call during a call** shows as "Also calling", with the name the caller card would show, and with **Hold and answer** and **Decline**; a third call rings the user's own phone. Hold and answer holds the first call (on VoiceML in the call, beside the new one; on Twilio in the hold queue) and answers the second. On VoiceML, **Hold and dial** holds the call and frees the keypad for another, and **Switch** changes between the two calls, each keeping its own caller card, duration, mute and recording state.
- **Calls to a colleague** from the dial field, the favourites or the recent calls, on both providers. Colleagues are listed with their status (on a call, Do Not Disturb, no phone, or Odoo's online or away); a colleague is rung like any call to them, with their screening and voicemail, and their phone is shown the caller's caller ID. The call is logged once as an **Internal** call that both users see.
- **Do Not Disturb:** a button in the panel turns it on for an hour, or a user sets an end time in their preferences. Until then nothing rings the user: calls to them go to their voicemail, and ring groups, transfers, agent handoffs and colleagues' calls do not ring them.
- **Blind transfer** to a phone number or to a colleague, done by Odoo on the provider's side through the REST API, on both providers. A colleague, picked from the company's VoiceML users who can take a call, is rung like any call to them, with their screening and voicemail; a number that does not answer sends a caller to the transferring user's voicemail. The call records who transferred it and to whom, and a recorded inbound call goes on being recorded after the transfer.
- **Attended transfer**, on both providers: **Consult** puts the call on hold and calls the number typed or a colleague; **Transfer** in the "On hold" banner then puts the two through to each other in a private room of two, by REST, and the browser leaves both calls. Hanging up the consultation brings the caller back off hold by itself. Transfer also joins any call on hold to the connected call on screen. The call log and the recording after the transfer are kept as for a blind transfer.
- **Inbound queues**, on both providers: a number can route to a company queue with agents, capacity and wait timeout. Callers hear their position, timeout or abandonment takes the fallback, and agents pick up waiting calls from the **Queues** tab: their browser rings for the caller they chose, and the first agent to pick up gets the call.
- **Video calls between colleagues**, on VoiceML: a camera button beside a colleague places a video call to their browser, when the company switches it on. The two browsers exchange picture and sound directly, so such a call is not recorded. It needs a VoiceML service that supports it.
- **Conferencing**, on both providers: **Start a conference** moves the other party into a private room and rejoins the host with a single-use ticket. The host invites numbers or colleagues, sees participant state, removes participants and ends the room; guests join through expiring browser invitations and leave with **Hang up**. There are at most ten participants, signed callbacks reconcile state, and a host who never joins is cleaned up after five minutes.
- **Call parking**, on both providers: **Park** (the car icon) puts the other party in one of the company's slots (six by default, up to 20), by REST into the slot's queue, and the browser leaves the call. Every VoiceML user of the company sees the slots in the **Parked** tab, with a badge, and **Pick up** brings the call to their browser; the first to pick it up wins and handles it from then on. A parked call nobody picks up within three minutes rings the user who parked it, with their screening and voicemail. The contact's chatter notes who parked it and who picked it up.
- **Texts in the panel**, on both providers: a **Messages** tab lists the user's conversations by number, newest first, with the contact's name, the last text and an unread count, also shown on the systray icon. A conversation shows its latest texts and sends a reply (up to 1,600 characters) through the company's SMS sending, with an optional paperclip button for up to ten supported pictures or files totalling 5 MB when the sending number supports MMS; the reply is posted on the conversation's record, so a lead's conversation stays on the lead. A number is texted from the dial field, the recent calls or the caller card, and during a call the conversations open beside it. A new text appears at once in the open conversation, or is announced. Users see only the texts on records they may read, and each has their own unread counts.
- **Number card**, on both providers: opened from the caller card, a recent call, a contact the dial field finds or a conversation, it shows the number's contact, its latest twelve calls and texts, and the contact's leads, sales orders, purchase orders, helpdesk tickets, tasks and repair orders, with counts of those the user may read, for each app installed. One record opens directly, several give a list, and the plus creates one for the contact. From the card the user calls, texts or emails the number, opens or creates the contact, and logs a call made elsewhere (direction, result, minutes and a note) as a note on the contact.
- **Call activities**, on both providers: an **Activities** tab lists the user's own call activities, filtered overdue, today and upcoming. Call from one (a lead's activity logs the call on the lead), reschedule it, or mark it done with what came of the call, optionally adding the latest call's summary and planning a follow-up to-do for the next day.
- **Recording from the browser phone**, by a company policy on both providers: **Off** (the default), **User's Choice** (a **Record** button starts and stops a recording, several per call) or **Always** (every call placed or answered in the browser, recorded from the moment it is answered; the user cannot stop it). The provider records the user's browser leg, both sides; an optional tone marks the start where the provider can play it (VoiceML). Each recording is downloaded into its own attachment on the call.
- Enable **Ring Browser Phone** on a user to ring their browser for calls to them (a number routed to them, a menu option, an agent's or a colleague's transfer, a colleague's call), alone or alongside their own phone, with screening, business hours, recording and voicemail fallback.
- A **Call button on every phone field.** With a registered browser phone it dials from the browser, in E.164 form, unless the user places their calls from their own phone; otherwise it rings the user's own phone first and then dials the number with the user's caller ID.
- **Practice mode**, on both providers and with no setup: every VoiceML user can swap the panel's phone for a simulated one in the current page, also in a company whose browser phone is not set up. Practice calls ring briefly and are answered, a simulated caller can ring the panel, and mute, hold, tones, two lines and consulting work as on a real call; transfers only say what would happen. Practice calls reach nobody and are never logged, and the panel shows a **Practice** banner and badge while it is on.
- **Mini phone**, on both providers: during a call, **Shrink to a mini phone** closes the panel and keeps the call in a mini phone with the caller, the duration, "On hold" when held, **Mute**, **Hold**, a keypad for tones, **Back to the panel** and **Hang up**. In Chromium-based browsers it opens in a small window of its own (Document Picture-in-Picture) that stays above other windows; elsewhere it stays in the bottom right corner of the Odoo page. Closing it never ends the call, and it closes with the call.
- **Several tabs**, on both providers: with several Odoo tabs open in one browser, one tab holds the phone, its audio and its devices; the first tab opened takes it, and the next takes over when it is closed. The other tabs show its call: they open when it rings, and answer, reject, mute, hold, switch lines, take a second call, resume or end a call in the hold queue and hang up there, while the keypad, transfers, parking and recording stay in the tab with the phone. They say when the tab with the phone is practising. A Call button in any tab dials through the tab with the phone when that phone is ready, has no call, is not practising and places calls from the browser; otherwise the button places a callback. **Use this tab** moves the phone between calls. A browser without BroadcastChannel or Web Locks registers the phone in every tab.
- **Calls from the user's own phone**, on both providers: a user with a **VoiceML Phone** chooses in the panel's header whether their calls are placed from the browser (the default) or from that phone, remembered per user in each browser. From the phone, a number dialled in the panel, and the Call button on phone fields, place a click-to-call by callback: the user's phone rings first, then the number. Colleagues are still called from the browser, and the panel's in-call controls do not apply to a call on the user's phone.
- **Caller IDs:** account numbers, plus external numbers verified by a call.
- Setup and behaviour are in [Browser phone](docs/browser-phone.md).

### SIP

- **Domains, extensions, IP access, trunking and BYOC** of the account are loaded into Odoo, on demand or by schedule, and changed from it.
- **New Extension** creates, in one step, the extension a user's desk phone or softphone registers with at the provider. Its password is shown once and never stored. On VoiceML an extension can also get an **Activation Code** for a phone or app to configure itself, shown once with its expiry; a user's preferred extension rings with their phone and browser, the panel can call an extension, and **Route Calls to Odoo** on a domain routes a desk phone's own calls through Odoo and logs them; see [SIP](docs/sip.md).
- See [SIP](docs/sip.md).

### Call log, recordings and transcripts

![The call log: calls with their contact, user, status and duration](docs/images/call-log.png)

- Every call is a `voiceml.call` record: direction, numbers, contact, user, status, duration and price, with a one-line note in the contact's chatter when it ends and a notification for missed calls.
- **Recordings and voicemail** are downloaded into Odoo attachments by a scheduled job, with a live playback fallback while the provider still holds the file.
- **Optional transcription and summary of recorded calls** through an OpenAI-compatible `/audio/transcriptions` and `/chat/completions` endpoint.
- **Record linking:** a call can create or link a business record of the number's target model, automatically or with a button.
- **Call prices and account balance** read from the provider.

### CRM add-on

![An opportunity with the VoiceML Calls button and the summary of the latest recorded call](docs/images/crm-lead.png)

- Call history and call count on leads and opportunities, respecting company and call-owner rules.
- **Call via Callback** from a lead links the call to that exact record, even when several leads share a number.
- An unlinked call links itself when the other party matches exactly one open lead or opportunity; an ambiguous match stays unlinked.
- **Create CRM Lead** from a call, call status and duration in the lead's chatter, and the latest call summary on the lead.

### SMS

- Outbound through Odoo's standard SMS framework (composer, templates, mass SMS) with delivery receipts, a scheduled job that picks up receipts that were missed, and Odoo's own resend flow.
- Outbound picture messages (MMS) with up to ten supported attachments totalling 5 MB, composed in Odoo's SMS composer or from the browser phone's paperclip button. The chosen provider number must report MMS capability, images and passive files must be readable by the sender, and Odoo serves them to the provider through signed one-hour URLs. MMS is queued so the attachment rows and URLs are committed before the provider fetches them.
- Inbound images and supported media are fetched server-side only from the configured provider host and exact account/message/media resource, streamed within the same limits, and posted as native attachments on the conversation's record and browser panel; text-only SMS is unchanged.
- A per-company switch, so the module coexists with other SMS providers, including Odoo's `sms_twilio`.
- Inbound messages are validated, deduplicated on `MessageSid`, and threaded to the record that last texted that number, to a configured target model, or to the contact.
- Every text to or from a number is tagged with it, so the browser phone's **Messages** tab shows it in that number's conversation, whether it was sent from the panel, the composer or a record's **Send SMS**.

### AI voice agents

![A call answered by an AI voice agent, with the outcome, the transcript and the summary](docs/images/ai-agent-call.png)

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

- **SIP calling and desk-phone provisioning are VoiceML only.** Domains, credentials, extensions, IP access, trunking and BYOC are loaded from the account and changed from Odoo on both providers ([SIP](docs/sip.md)). On VoiceML a user's preferred extension rings with their phone and browser, a desk phone's calls go through Odoo once its domain has **Route Calls to Odoo**, and **Activation Code** on an extension makes a single-use code valid for 30 days for a phone or app to configure itself; Odoo keeps no code. On Twilio, enter the extension, domain and password in the phone. Odoo's calls do not go out over a BYOC trunk. The browser phone needs no SIP settings.
- **Browser recording has no pause**, and the only notice to the other party is the optional tone, which is not sent on Twilio. Check the law where you and your callers are before recording.
- **Conferencing is bounded and host-controlled.** Up to ten participants; the host's departure ends the room, a guest's does not. A host who never joins is cleaned up after five minutes, and an ignored browser invitation expires after two minutes. Participant controls and audio stay in the tab with the phone.
- **Inbound queues are bounded.** Queues hold 1 to 5000 callers and wait 5 to 600 seconds; full or agentless queues take the fallback. An agent picks up the caller they chose, and the first agent to pick up gets the call.
- **Transfer is to a phone number or to a colleague**, blind or after a consultation; the call on hold and the consultation must be in the same tab, the one with the phone.
- **The panel holds two calls at most**, the call on screen and one other; on Twilio, one call on hold per user, and no switching between two live calls.
- **A parked call waits three minutes**, then rings the user who parked it.
- **On VoiceML the browser needs outbound UDP.** VoiceML hosts no TURN relay, so audio goes straight to the platform's media servers.
- **Holidays do not recur.** Business hours are a weekly schedule plus single dates; a holiday is not repeated every year. They apply to calls routed to a user.
- **Picture messages are bounded.** Inbound images and supported media are downloaded into access-checked Odoo attachments, at most ten files totalling 5 MB per message; outbound MMS uses the same limits and only a sender whose provider number reports MMS capability. MMS is queued so Odoo can serve the provider signed media URLs before sending; text-only SMS keeps its usual immediate or queued flow. No WhatsApp, RCS or fax. The browser phone's conversations start with this version's texts and show at most 30 conversations of 50 texts each.
- **Spoken system prompts are English** (voicemail, screening, goodbye).
- **Click-to-call by callback logs the user's leg**, not whether the destination answered.
- **Browser calls are logged after the fact**, from the provider's call events when the leg to the destination starts.
- **One language model per company**, not per agent.
- **Caller ID is not identity.** An agent matches the caller's contact by number, which can be forged; `update_contact` therefore refuses contacts that have an Odoo login and a company's own contact.
- **Under the VoiceML profile**, `press_keys`, `switch_language`, per-agent speech providers, `interruptible` and `speechTimeout` are not available.
- **The relay keeps no spool.** If Odoo stays unreachable for about a minute and a quarter after a call, that call's transcript is lost.
- **No retention policy.** Recordings, transcripts and summaries are kept until deleted. With recorded-call analysis switched on, recordings of calls from the last seven days are sent to the configured model API.
- **The relay's API key is minted from an Odoo shell.** There is no button yet.

<a id="requirements"></a>

## 📋 Requirements

### Odoo

- Odoo **19.0 Community** on PostgreSQL, with the standard modules `base`, `bus`, `mail`, `phone_validation`, `rpc`, `sms` and `web` (and `crm` for the CRM add-on).
- Python **3.12** in Odoo's environment, recommended for local development and production. `docker/odoo/Dockerfile` builds on the official `odoo:19.0` image, which runs Python 3.12 (3.12.3 on the pinned image). On the `19.0` branch, Odoo CI runs on OCA's pinned `py3.10` images (Python 3.10, end-of-life 2026-10-01 and treated as legacy / best-effort) because OCA's Odoo 19 test images use that interpreter.
- The [`voiceml`](https://github.com/voicetel/voiceml-python-sdk) Python package in Odoo's environment; **0.9.9** or later: Odoo refuses to install or upgrade the module with an older one. It brings `httpx`; Odoo compares the version with the `packaging` package; `phonenumbers` comes with Odoo's `phone_validation`.
- A public `https://` URL for Odoo, with `web.base.url` set to it and frozen. Webhooks are signed against that URL.

### Provider

- A VoiceML or Twilio account: Account SID and API key (on Twilio, the Auth Token).
- At least one phone number on the account.
- For the browser phone, on either provider: a signing key (an API key resource of the account, not the account API key used for REST) and a TwiML App, which Odoo can create; browser microphone permission; and an open Odoo tab.
- For the browser phone on VoiceML: secure WebSocket access from the browser to the account's client domain (TCP port 8443), and outbound UDP to the platform's media servers, since VoiceML hosts no TURN relay.
- For the browser phone on Twilio: the optional `voiceml_twilio_phone` add-on. Twilio's SDK uses Twilio's own endpoints.

### AI agents

- `voiceml_relay` reachable on a public `wss://` URL behind a TLS-terminating proxy that preserves the `Host` header and the path. Production runs **Python 3.12** (`python:3.12-slim` in `voiceml_relay/Dockerfile`), and local development should use Python 3.12. The package declares Python 3.10 or newer, but **Python 3.10** (end-of-life 2026-10-01) is **legacy / best-effort** only; relay CI keeps testing it to cover the `websockets` 16 resolution while Python 3.12 covers `websockets` 17.
- An OpenAI-compatible chat completions endpoint, its model name and its key.

<a id="quickstart-local-development"></a>

## 🏁 Quickstart: local development

### 1. Start the stack

```bash
git clone https://github.com/voicetel/voiceml-odoo-connect.git
cd voiceml-odoo-connect
docker compose up --build
```

`compose.yaml` starts PostgreSQL 16, Odoo 19.0 with the [`voiceml`](https://github.com/voicetel/voiceml-python-sdk) package, and the relay. Odoo listens on `http://localhost:8069` with the repository mounted as an addons path. The relay listens on port 8765 and exits at start until it has an API key (step 3).

This file is for development only: it publishes both ports on `127.0.0.1`, uses a fixed database password and has no TLS.

### 2. Install the modules

Create a database, open **Apps**, update the Apps list and install **VoiceML Connector** (and **VoiceML CRM** if you use CRM).

### 3. Give the relay its key

Only needed for AI agents. In an Odoo shell (`docker compose run --rm odoo odoo shell -d <database>`):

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

1. Put `voiceml_connector` (and optionally `voiceml_crm` and `voiceml_twilio_phone`) on Odoo's addons path.
2. Install the [`voiceml` Python SDK](https://github.com/voicetel/voiceml-python-sdk) in the environment Odoo runs in:

   ```bash
   pip install --upgrade "voiceml>=0.9.9" packaging
   ```

   On the official `odoo:19.0` image Debian's `typing_extensions` is too old; [`docker/odoo/Dockerfile`](docker/odoo/Dockerfile) shows the working install.

3. Set the system parameter `web.base.url` to the public `https://` address, create `web.base.url.freeze` with value `True`, and run Odoo behind a TLS-terminating proxy with `proxy_mode = True`. The proxy must pass the path and query string through unchanged.
4. Update the Apps list and install **VoiceML Connector** (and the add-ons you want).

Installing creates four groups, two technical users, the scheduled jobs and the list of agent tools. To upgrade, first run the `pip install` above again, then use `-u voiceml_connector,voiceml_crm` (and `voiceml_twilio_phone` when installed); the upgrade applies the module's migrations. The upgrade to 19.0.2.0.0 removes the SIP domains and credentials and retires `voiceml_twilio_inbound`; a VoiceML company then sets up the browser phone again, as described in [Browser phone](docs/browser-phone.md). From 19.0.2.38.0, **Load SIP Configuration** loads the account's SIP domains and credentials into Odoo again ([SIP](docs/sip.md)); their passwords cannot be read back. After the upgrade to 19.0.2.2.0, press **Route Browser Calls to Odoo** again, so that calls between colleagues get their final status. The upgrade to 19.0.2.8.0 tags existing texts with their number, 19.0.2.34.0 leaves one default caller ID per company, and 19.0.2.35.0 gives automatically created SMS contacts their company. Details and uninstalling are in [`docs/installation.md`](docs/installation.md).

<a id="configure-the-connector"></a>

## ⚙️ Configure the connector

Everything is configured per company. This is the order that works on a new installation. The numbers are those of the sections of [`docs/configuration.md`](docs/configuration.md), where each step is described; the sections left out here are optional.

| Step | Where | What |
| --- | --- | --- |
| [1. Account](docs/configuration.md#1-account) | **Settings › VoiceML** | Provider (VoiceML or Twilio), API host, Account SID, API key |
| [2. Sync](docs/configuration.md#2-sync-the-account) | **Sync Account** button | Pulls numbers, caller IDs and apps from the account, and loads its SIP configuration |
| [3. Users](docs/configuration.md#3-users) | **My Preferences › VoiceML** | Each user's phone (E.164), ring timeout, screening, caller ID, voicemail greeting |
| [4. Numbers](docs/configuration.md#4-numbers) | **VoiceML › Configuration › Numbers** | One destination per number; saving pushes the voice, status and SMS URLs to the provider |
| [5. Caller IDs](docs/configuration.md#5-caller-ids) | **VoiceML › Configuration › Caller IDs** | **Make Default** on the caller ID that outgoing calls present, unless each user chooses their own |
| [7. Browser phone](docs/configuration.md#7-the-browser-phone) | **Settings › VoiceML › Browser Phone**, then the user's form | **Browser Phone**, a Signing Key SID and Secret, a TwiML App SID (or none, to have one created), **Route Browser Calls to Odoo**; **Ring Browser Phone** on each user who should be rung in the browser; optionally **Video Calls Between Colleagues** (VoiceML). On a Twilio company, install `voiceml_twilio_phone` too |
| [8. SIP](docs/configuration.md#8-sip) (optional) | **VoiceML › Configuration › SIP**, and **SIP Configuration** in **Settings › VoiceML** | Domains, extensions, credential lists, IP access, trunking and BYOC of the account; see [SIP](docs/sip.md) |
| [9. SMS](docs/configuration.md#9-sms) | **Settings › VoiceML › SMS** | Send SMS via VoiceML, default sending number |
| [10. AI agents](docs/configuration.md#10-ai-voice-agents) | **Settings › VoiceML › AI Voice Agent**, then **Agents** | Relay URL, model endpoint and key; then each agent's prompt, greeting, tools, handoff targets and calling window |

| Group | Can |
| --- | --- |
| VoiceML / User | Use click-to-call and the browser phone, see their own calls, set their own phone and greeting, place AI calls |
| VoiceML / Administrator | See every call, and manage numbers, apps, caller IDs, menus, queues, agents and SIP under **VoiceML › Configuration** |
| System administrator | Everything, with all of **Settings › VoiceML** (the account and its keys, **Sync Account**, the browser phone) and, on the user form, each user's phone and **Ring Browser Phone** |

**Settings › VoiceML** opens for system administrators only; see [Who can configure what](docs/configuration.md#who-can-configure-what).

Each company has its own account, browser phone, voicemail, SMS and AI settings.

![The VoiceML settings: the provider's account and the browser phone](docs/images/settings.png)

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
| `RELAY_TRUSTED_PROXY` | empty | IP address of the TLS proxy whose single `X-Real-IP` header gives the client address for the handshake limits |
| `RELAY_MAX_SESSIONS` | `100` | Live sessions plus verified handshakes completing the upgrade; further handshakes get `503`. Signature checks have limits of their own and can answer `429` |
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
- **Make a call:** click **Call** next to any phone number, or dial from the browser phone: type a number, or a contact's name, or call back from **Recent** or **Favorites**.
- **See your calls:** **VoiceML › Calls** lists your calls with their recordings, voicemail, transcripts and summaries. Administrators see everyone's.
- **Text a contact:** use Odoo's normal SMS actions, or the browser phone's **Messages** tab; replies arrive in the same record's chatter, and in the panel's conversation with that number.
- **Look a number up, and work your call activities:** the browser phone's number card shows a number's contact, recent calls and texts and related records, and logs a call made elsewhere; its **Activities** tab lists your call activities to call, reschedule or mark done.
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
- The browser phone's signing secret never leaves Odoo either. A browser receives a one-hour access token for its own user, and a single-use ticket for each call; the app webhook answers from the ticket alone and checks that the request comes from that user's browser.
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
# VoiceML profile, on its own test database
docker exec vml-db dropdb -U odoo --if-exists test_voiceml
docker run --rm --network vml-test \
  -e HOST=vml-db -e USER=odoo -e PASSWORD=odoo \
  -e VOICEML_TEST_PROVIDER=voiceml \
  -v "$PWD":/mnt/extra-addons:ro voiceml-odoo:chrome \
  odoo -d test_voiceml -i voiceml_connector,voiceml_crm,voiceml_twilio_phone \
       --test-enable \
       --test-tags /voiceml_connector,/voiceml_crm,/voiceml_twilio_phone \
       --stop-after-init

# Twilio profile, on a separate test database
docker exec vml-db dropdb -U odoo --if-exists test_twilio
docker run --rm --network vml-test \
  -e HOST=vml-db -e USER=odoo -e PASSWORD=odoo \
  -e VOICEML_TEST_PROVIDER=twilio \
  -v "$PWD":/mnt/extra-addons:ro voiceml-odoo:chrome \
  odoo -d test_twilio -i voiceml_connector,voiceml_crm,voiceml_twilio_phone \
       --test-enable \
       --test-tags /voiceml_connector,/voiceml_crm,/voiceml_twilio_phone \
       --stop-after-init

# 3. Relay tests and types
cd voiceml_relay && pip install -e '.[test]' && pytest --cov --cov-fail-under=95 && mypy
```

Step 2 runs each profile with its own explicit `-e VOICEML_TEST_PROVIDER` flag (`voiceml` on database `test_voiceml`, `twilio` on database `test_twilio`); setting `VOICEML_TEST_PROVIDER` in the calling shell would not override the container's explicit `-e` argument. Each profile has its own database on `vml-db`, dropped and recreated by exact name with `dropdb --if-exists` before its run so profiles never share database state and re-runs start clean. The relay suite is independent of `VOICEML_TEST_PROVIDER`: one `pytest` run covers both provider profiles, parametrizing the tests that use the `rig` fixture once per profile (`voiceml` and `twilio`) while the other relay tests run once.

The Odoo test containers use `--rm` and remove themselves on exit. Once you no longer need the test databases on `vml-db`, drop the two named test databases and remove the temporary database container and network:

```bash
docker exec vml-db dropdb -U odoo --if-exists test_voiceml
docker exec vml-db dropdb -U odoo --if-exists test_twilio
docker rm -f vml-db
docker network rm vml-test
```

No test calls a provider; the only sockets are a test server on a loopback port. The SDK runs through an `httpx.MockTransport`, webhook tests sign real HTTP requests with the SDK's own signature function, and the relay tests start a real server on a loopback port against a fake Odoo and a fake language model. The Odoo suite covers the routing matrix, signature failures, sandbox escape attempts, consent and calling-window refusals, the relay methods, SMS in both directions, access rights for every group, query counts on the hot routes, the browser phone's tokens, tickets, hold, resume and transfer to a number and to a colleague, call parking and pick-up, conferencing and its participant callbacks, inbound queues and agent pickup, the panel's conversations by text, unread counts and replies, the number card and its related records, calls logged by hand, call activities, calls to a colleague, Do Not Disturb, recording from the browser phone, the panel's recent calls and the **Missed** mark, SIP management (loads, changes and refusals at the provider, companies kept apart), and, in a real browser, the phone panel against a stand-in for the SDK (contact and colleague search, favourites, recent calls, caller card, Do Not Disturb, keyboard tones, the systray hang-up, the ringer, desktop alerts, call errors, a second call and two lines, conferencing and its reconnect and invitation flows, inbound queues and agent pickup, parking and the **Parked** tab, the **Messages** tab and texting from the panel, the number card and the **Activities** tab, practice mode, the mini phone and its window against a stand-in for Document Picture-in-Picture, several tabs sharing one phone as two panels in one page against a stand-in for Web Locks, the record button, the audio view and video calls) and the two bundled SDKs' `Device` API. The relay suite covers the handshake and its limits, the health check, the check of `RELAY_ODOO_URL`, full conversations with tool calls, interruptions, key presses, transfers, every limit, an Odoo outage, and malformed and oversized frames.

<a id="troubleshooting"></a>

## 🔧 Troubleshooting

| Symptom | What to check |
| --- | --- |
| Every webhook answers `403` | `web.base.url` must be exactly the public `https://` address the provider calls; the proxy must not change the path or query string; the API key must be the one the provider signs with (on Twilio, the Auth Token); the request's `AccountSid` must be the company's |
| A webhook answers `404` | The module is not installed in the database that received the request; check `dbfilter` |
| Saving a number fails | The base URL is not `https://`, the account credentials are wrong, or more than one destination is set |
| "Sorry, this number cannot take calls right now." | The number has no destination |
| The user's phone does not ring | The user has no **VoiceML Phone**, or the number is routed elsewhere |
| There is no phone in the systray | The user needs the VoiceML User group: every VoiceML user has the icon. See [Browser phone](docs/browser-phone.md) |
| The panel says "The browser phone is not set up." | The company's **Browser Phone** switch, the Signing Key SID and Secret and the TwiML App SID; on a Twilio company, whether `voiceml_twilio_phone` is installed. Without the phone, **Call** is a click-to-call by callback, and the panel offers only practice. See [Browser phone](docs/browser-phone.md) |
| A queue caller is not picked up | The queue timed out, filled, had no reachable agent, or the caller hung up. Check the fallback user and the queue's capacity and timeout. See [Inbound queues](docs/browser-phone.md#inbound-queues) |
| A conference ended or a participant disappeared | The host left, the room ended, an invitation expired, or a participant was removed. Finished participants leave the live list; a host who never joins is cleaned up after five minutes. See [Conferencing](docs/browser-phone.md#conferencing) |
| A browser call is not in the call log | The panel was in practice ("Practice: calls are simulated and reach nobody. Nothing is logged."): practice calls are never logged. Press **Leave practice**. See [Practice mode](docs/browser-phone.md#practice-mode) |
| The mini phone stays in the corner of the page | The browser has no Document Picture-in-Picture (Chromium-based browsers have it), or refused the window; the mini phone works the same in the page. Closing it never ends the call. See [Mini phone](docs/browser-phone.md#mini-phone) |
| The browser phone shows **Sign-in refused** | The signing key: it must be a signing key (API key resource) of the company's own account, with its secret, not the account API key. Then the user presses **Retry** |
| The browser phone stays **Offline** | The browser's secure WebSocket access to the provider (on VoiceML, the account's client domain on port 8443); the SDK reconnects by itself once the network is back |
| A call connects but has no audio | Microphone permission, the devices and their tests in the panel's audio view (the sliders icon), and on VoiceML outbound UDP from the browser to the platform's media servers: VoiceML hosts no TURN relay |
| Every call from the browser ends at once | **Route Browser Calls to Odoo** was not pressed, so the TwiML App's Voice URL does not point at this Odoo. Check too that the user has a validated caller ID of the company, or that the company has a default one |
| A colleague cannot be called from the panel | Their status says why: **Do not disturb** (their Do Not Disturb Until is in the future) or **No phone** (neither a VoiceML Phone nor Ring Browser Phone in this company) |
| A call to a colleague keeps a status short of its end | **Route Browser Calls to Odoo** was not pressed after the upgrade to 19.0.2.2.0, so the TwiML App has no status callback |
| A user's browser does not ring | **Ring Browser Phone** on the user, for that company; an open Odoo tab showing **Ready** (with several tabs, the one with the phone rings); and the number routed to the user |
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
  controllers/main.py         The webhook decorator and the call, SMS and agent routes
  controllers/phone.py        The browser phone's webhooks
  models/                     Settings, numbers, holidays, apps, menus, caller IDs, calls,
                              the browser phone, queues, conferences, recordings and
                              analysis, agents, relay methods, SMS, SIP
  tools/                      REST client factory, provider profile loader, TwiML builder,
                              JSON Schema subset, SMS sender, MMS media
  data/                       Provider profile and its schema, technical users, jobs, tools
  security/                   Groups, access rights, record rules
  views/                      Settings, menus, forms, lists
  static/src/phone_field/     The Call button on phone fields
  static/src/webphone/        The browser phone panel and the SDK loader
  static/lib/voiceml-rtc/     The VoiceML RTC SDK browser bundle and its licence
  static/tests/               Browser tests (Hoot)
  wizards/                    Send From in the SMS composer; new SIP credential and
                              extension, and the dialog that shows a password once
  migrations/                 Upgrade scripts
  i18n/                       Translation template
  tests/                      Odoo test suite

voiceml_crm/                  Optional CRM add-on (leads and opportunities)

voiceml_twilio_phone/         Optional add-on: Twilio's Voice JavaScript SDK for the browser phone
  static/lib/twilio-voice/    The SDK bundle and its licence
  controllers/main.py         The TwiML App address used before 19.0.2.0.0

voiceml_relay/                The relay service (a separate Python package)
  src/voiceml_relay/
    server.py                 WebSocket endpoint: handshake check, session cap, /health
    session.py                One live call: setup, turns, tools, limits, finish
    llm.py                    Streaming chat completions and the call summary
    odoo.py                   JSON-2 client for the four Odoo methods
    config.py                 Environment variables and structured logging
    handshake_limits.py       Limits on signature checks, per source and in total
    origin.py                 The check of RELAY_ODOO_URL
    health.py                 The image's health check
    jsonschema.py             The relay's copy of the JSON Schema subset
    __main__.py               The voiceml-relay command
  tests/                      Relay test suite
  Dockerfile

docker/odoo/                  Odoo 19.0 image with the voiceml package
docker/odoo-test/             The same, plus Chrome for the browser test
compose.yaml                  PostgreSQL + Odoo + relay for local development
docs/                         Architecture, installation, configuration and reference guides
.github/workflows/            Lint, Odoo test (both provider profiles), relay test, production
                              images, browser SDK checks, translation templates, stale issues
```

<a id="documentation"></a>

## 📖 Documentation

| You want to | Read |
| --- | --- |
| See what it looks like | [Screenshots](docs/screenshots.md) |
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
| Set up and use the browser phone | [Browser phone](docs/browser-phone.md) |
| Manage SIP domains, desk phones and trunks | [SIP](docs/sip.md) |
| Look up a model or field | [Data model](docs/data-model.md) |
| Review who can do what | [Security model](docs/security.md) |
| Switch between VoiceML and Twilio | [Provider profiles](docs/provider-profiles.md) |
| Work on the code | [Development](docs/development.md) |
| Fix something that does not work | [Troubleshooting](docs/troubleshooting.md) |
| Know what it does not do | [Known limitations](docs/limitations.md) |
| Compare it with Oduist Connect | [Side-by-side comparison](docs/comparison.md) |

<a id="development-roadmap"></a>

## 🛠️ Development roadmap

1. Add a settings button that mints the relay's API key.

<a id="contributing"></a>

## 🤝 Contributing

This connector is **free to use and community driven**: no licence fee, no licence key, no trial period and no licence server. Issues and pull requests are welcome. Three things to keep in mind:

1. **The contract is Twilio's documentation.** Use only documented TwiML verbs and attributes, REST parameters, webhook parameters and ConversationRelay messages. A difference between providers goes in the provider profile, never in an `if`.
2. **Run all three checks** in [Verification](#verification) before proposing a change, under both provider profiles. Fix what a linter reports instead of suppressing it, and keep tests off the network.
3. **Commit messages** follow the OCA form: `[ADD] voiceml_connector: summary`, also `[IMP]` and `[FIX]`.

Conventions, test fixtures and extension points (a call flow, an agent tool, a webhook, a provider difference) are in [`docs/development.md`](docs/development.md).

<a id="third-party-notices"></a>

## 📜 Third-party notices

The browser bundle of the [VoiceML RTC SDK](https://github.com/voicetel/voiceml-rtc-sdk) (MIT with the Commons Clause, VoiceTel; it includes [sip.js](https://github.com/onsip/SIP.js), MIT) is shipped unmodified for the browser phone on VoiceML. Its [bundled version](voiceml_connector/static/lib/voiceml-rtc/VERSION) is checked against npm `latest` in CI. The [Twilio Voice JavaScript SDK](https://github.com/twilio/twilio-voice.js) 2.19.2 (Apache-2.0, with BSD and MIT parts) serves the browser phone on Twilio. Odoo, the `voiceml` SDK and the relay's Python dependencies are installed from package indexes and keep their own licences; see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). Odoo is a trademark of Odoo S.A. and Twilio is a trademark of Twilio Inc.; neither endorses VoiceML or VoiceTel.

Primary development and production infrastructure: [VoiceTel Communications](https://voicetel.com). The [VoiceML SDKs](https://github.com/voicetel/voiceml-sdks) for other languages and the [VoiceML reference](https://voiceml.com) are VoiceTel's too.

<a id="license"></a>

## ⚖️ License

This project is licensed under the [MIT License with the Commons Clause License Condition](LICENSE): you may use, copy, modify and distribute it freely, but you may not Sell it — including offering it to third parties, for a fee, as a hosted or supported product or service whose value derives substantially from this software. Third-party components remain under their own terms; see [Third-party notices](#third-party-notices).

Because of the Commons Clause, charging third parties fees for hosting, consulting or support services for this software counts as selling it when the service's value derives substantially from the software, and is not permitted without a separate licence from VoiceTel.

The Odoo manifests declare `Other proprietary` because Odoo's licence list has no entry for MIT with the Commons Clause; the `LICENSE` file is the licence that applies.
