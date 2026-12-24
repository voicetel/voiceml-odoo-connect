# 📞 VoiceML/TwiML connector for Odoo 19 and 20

For everyone evaluating, installing or using the connector. Before: none — start here. Next: the [documentation index](docs/README.md) or [Getting started](docs/getting-started.md).

**A free, community-driven, source-available telephony connector for Odoo 19 and 20: inbound call routing, a WebRTC browser phone, click-to-call, call logging, recordings and voicemail, SMS, CRM linking, and AI voice agents on [VoiceTel](https://voicetel.com) [VoiceML](https://voicetel.com/voiceml/).**

It is free and community maintained: there are no licence fees and no required continued development or consulting fees.

It connects self-hosted Odoo 19 and 20 Community to VoiceTel or Twilio over Twilio's documented TwiML, REST API and ConversationRelay contract; provider differences live in one [provider profile](docs/provider-profiles.md). It is not available on Odoo Online SaaS because it includes Python code. The browser phone runs the [VoiceML RTC SDK](https://github.com/voicetel/voiceml-rtc-sdk) or [Twilio's Voice JavaScript SDK](https://github.com/twilio/twilio-voice.js).

> **Trademark notice:** VoiceML/TwiML connector is an independent product by VoiceTel. Twilio is a trademark of Twilio Inc. VoiceTel is not affiliated with or endorsed by Twilio.

Branches: [`20.0`](https://github.com/voicetel/voiceml-odoo-connect/tree/20.0) for Odoo 20 and [`19.0`](https://github.com/voicetel/voiceml-odoo-connect/tree/19.0) for Odoo 19.

[![Odoo 20.0](https://img.shields.io/badge/Odoo-20.0%20Community-875A7B)](https://github.com/voicetel/voiceml-odoo-connect/tree/20.0)
[![Odoo 19.0](https://img.shields.io/badge/also%20for-Odoo%2019.0-lightgrey)](https://github.com/voicetel/voiceml-odoo-connect/tree/19.0)
![License](https://img.shields.io/badge/license-MIT%20%2B%20Commons%20Clause-green)
![Providers](https://img.shields.io/badge/providers-VoiceTel%20%7C%20Twilio-blue)
[![Odoo Apps Store](https://img.shields.io/badge/Odoo%20Apps%20Store-3%20apps-875A7B)](https://apps.odoo.com/apps/modules/browse?author=VoiceTel%20Communications)

<a id="support-and-project-links"></a>

## 🤝 Project, provider and support

**Project:** [voicetel/voiceml-odoo-connect](https://github.com/voicetel/voiceml-odoo-connect) · **Odoo Apps Store:** [the three apps](https://apps.odoo.com/apps/modules/browse?author=VoiceTel%20Communications) · **Provider:** [VoiceTel](https://voicetel.com) · **Privacy:** [VoiceTel privacy policy](https://voicetel.com/legal/#privacy).

For connector or add-on issues, open a ticket through [GitHub Issues](https://github.com/voicetel/voiceml-odoo-connect/issues) with the module name and version, steps to reproduce, and the expected and actual behavior. Please use GitHub rather than support email for these issues.

For VoiceTel service or account issues, email [support@voicetel.com](mailto:support@voicetel.com).

VoiceTel does not support Twilio's products or TwiML itself. For Twilio account, API, TwiML or service issues, contact [Twilio Support](https://help.twilio.com).

![The browser phone ringing on a contact's page in Odoo](docs/images/incoming-call.png)

*The browser phone on a contact's page. More screens are in [Screenshots](docs/screenshots.md); names and numbers are fictional.*

<a id="table-of-contents"></a>
<a id="how-it-works"></a>
<a id="components"></a>

## 🏗️ How it works

Signed webhooks carry routing and call events to Odoo (signature checked first, answered in TwiML). Odoo calls the provider through the `voiceml` Python SDK, and browser calls carry audio over WebRTC on tokens signed by Odoo. AI calls go to `<Connect><ConversationRelay>`: `voiceml_relay` streams model replies and calls guarded tools in Odoo. Components: `voiceml_connector` (required), `voiceml_crm` (optional), `voiceml_twilio_phone` (optional, Twilio SDK) and `voiceml_relay` (AI agents only). Diagrams and rules: [Architecture](docs/architecture.md) and [Call routing](docs/call-routing.md).

<a id="features"></a>
<a id="inbound-call-routing"></a>
<a id="browser-phone-and-click-to-call"></a>
<a id="sip"></a>
<a id="call-log-recordings-and-transcripts"></a>
<a id="crm-add-on"></a>
<a id="sms"></a>
<a id="ai-voice-agents"></a>
<a id="security-and-operations"></a>

## ✨ Features

| Area | What it does | More |
| --- | --- | --- |
| Inbound routing | Users, ring groups, queues, spoken menus, apps or AI agents; screening and voicemail | [Call routing](docs/call-routing.md) |
| Business hours | Weekly schedules and holidays; closed message or voicemail outside them | [Configuration](docs/configuration.md#4-numbers) |
| Browser phone | RTC SDK in Odoo: hold, transfers, conferencing, parking, queue pickup, colleagues, video with VoiceTel, practice, mini phone | [Browser phone](docs/browser-phone.md) |
| Click-to-call | Odoo's Call buttons dial from the browser phone or ring the user's phone first | [User guide](docs/user-guide.md) |
| Call log | `voiceml.call` history, chatter notes, recordings, voicemail, prices | [User guide](docs/user-guide.md) |
| Call analysis | Optional voicemail transcription and recorded-call summaries via model API | [Configuration](docs/configuration.md#11-recorded-call-analysis) |
| SMS & MMS | Composer, mass SMS, delivery receipts, picture messages, panel conversations | [SMS](docs/sms.md) |
| SIP management | Load and change domains, extensions, credentials, IP access, trunking and BYOC; passwords shown once; extensions rung, called and logged | [SIP](docs/sip.md) |
| AI voice agents | Inbound and consent-gated outbound calls via relay; tools and transfers | [AI voice agents](docs/ai-agents.md) |
| CRM add-on | Optional `voiceml_crm`: call history, **Call via Callback**, lead summaries | [VoiceML CRM](voiceml_crm/README.md) |
| Provider profiles | One contract for VoiceTel and Twilio; `voiceml_twilio_phone` for Twilio SDK | [Provider profiles](docs/provider-profiles.md) |
| Security | Webhook and handshake signatures, groups, record rules, one account per company | [Security](docs/security.md) |

VoiceTel provides no TURN relay: browsers need outbound UDP and send STUN requests to `stun.l.google.com` and `stun.cloudflare.com` ([Network](docs/browser-phone.md#network), [Security](docs/security.md#the-browser-phone)).

<a id="current-limitations"></a>

## 🚧 Current limitations

Before deploying, read [Known limitations](docs/limitations.md): out-of-scope features and behaviour are listed there, numbers and timers are in its [numbers table](docs/limitations.md#the-numbers), and [Status](docs/limitations.md#status) gives test and live-verification coverage.

<a id="requirements"></a>
<a id="odoo"></a>
<a id="provider"></a>
<a id="ai-agents"></a>
<a id="quickstart-local-development"></a>
<a id="install-into-an-existing-odoo"></a>

## 📋 Requirements and installation

Odoo Community, its standard modules, Python SDK packages, a provider account and public `https://` URL; AI agents also need the relay and a model endpoint. [What you need](docs/installation.md#what-you-need) lists exact versions.

- **Locally:** [Docker Compose quickstart](docs/installation.md#try-it-locally-with-docker-compose) (development only), then [Getting started](docs/getting-started.md) for a first inbound and browser call.
- **Existing Odoo:** [Install the modules](docs/installation.md#install-the-modules) and [Make Odoo reachable](docs/installation.md#make-odoo-reachable); Twilio browser phones also need `voiceml_twilio_phone`.
- **Upgrading and uninstalling:** runbook and per-release notes in [Upgrading](docs/upgrading.md); removal in [Uninstalling](docs/installation.md#uninstalling).

<a id="configure-the-connector"></a>

## ⚙️ Configure the connector

Settings are per company under **Settings › VoiceML** (system administrators). Follow [Configuration](docs/configuration.md) in its numbered order, [Who can configure what](docs/configuration.md#who-can-configure-what) and [browser phone setup](docs/configuration.md#setting-it-up-in-order) including **Route Browser Calls to Odoo**. See also [SIP](docs/sip.md) and [Provider profiles](docs/provider-profiles.md). Before going live, work through [Going live](docs/going-live.md).

<a id="deploy-the-relay"></a>
<a id="deploy-the-relay-for-ai-agents"></a>

## 🤖 Deploy the relay for AI agents

Run `voiceml_relay` behind a TLS proxy at a public `wss://` URL that preserves `Host` and has no path prefix. Pass a relay-user API key as `RELAY_ODOO_API_KEY`, minted from an Odoo shell. Docker, environment variables and health checks: [Deploy the relay](docs/installation.md#deploy-the-relay) and [The relay service](docs/relay.md).

<a id="use-the-connector-in-odoo"></a>

## 📞 Use the connector in Odoo

Everyday calls, the panel, transfer, conferencing, queues, parking and texts: [User guide](docs/user-guide.md) and [SMS](docs/sms.md). For leads and opportunities see [VoiceML CRM](voiceml_crm/README.md).

<a id="security-model"></a>

## 🛡️ Security model

Signatures are checked first and fail closed; API keys and signing secrets stay in Odoo, records are scoped per company, and endpoint URLs and keys are restricted to system administrators. Full details: [Security](docs/security.md). Report vulnerabilities privately via [SECURITY.md](SECURITY.md), not public issues.

<a id="verification"></a>
<a id="automated-checks"></a>

## 🧪 Verification

Lint, Odoo and browser suites under both provider profiles, and relay tests: [Development: Checks](docs/development.md#checks).

<a id="troubleshooting"></a>

## 🔧 Troubleshooting

Symptoms and their causes: [Troubleshooting](docs/troubleshooting.md); behavioural limits: [Known limitations](docs/limitations.md).

<a id="repository-layout"></a>

## 🗂️ Repository layout

Module, add-ons, relay and Docker trees: [Repository layout](docs/development.md#repository-layout).

<a id="documentation"></a>

## 📖 Documentation

The [documentation index](docs/README.md) maps every page by reader. Also: [Getting started](docs/getting-started.md), [Screenshots](docs/screenshots.md), [comparison with Oduist Connect](docs/comparison.md).

<a id="development-roadmap"></a>
<a id="contributing"></a>

## 🤝 Contributing

This connector is **free to use, community-driven and source-available**: no licence fee, no licence key, no trial period, no licence server, and no required continued development or consulting fees. We welcome [GitHub Issues](https://github.com/voicetel/voiceml-odoo-connect/issues) and [pull requests](https://github.com/voicetel/voiceml-odoo-connect/pulls).

See [contributing guide](docs/CONTRIBUTING.md) for the contributor guide: local setup, coding standards, checks and pull request instructions. Keep to Twilio's documented contract (provider differences belong in the provider profile), run the checks under both profiles, and use OCA commit prefixes (`[ADD]`, `[IMP]`, `[FIX]`). Conventions are in [Development](docs/development.md); planned next is a settings button to mint the relay's API key.

<a id="third-party-notices"></a>

## 📜 Third-party notices

The [VoiceML RTC SDK](https://github.com/voicetel/voiceml-rtc-sdk) browser bundle (MIT with Commons Clause, including [sip.js](https://github.com/onsip/SIP.js) under MIT) is shipped unmodified, and [Twilio's Voice JavaScript SDK](https://github.com/twilio/twilio-voice.js) (Apache-2.0, with BSD and MIT parts) is shipped in `voiceml_twilio_phone`. Other packages keep their own licences: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Odoo is a trademark of Odoo S.A. Twilio is a trademark of Twilio Inc. VoiceTel is not affiliated with or endorsed by Twilio.

<a id="license"></a>

## ⚖️ License

This project is licensed under the [MIT License with the Commons Clause License Condition](LICENSE): you may use, copy, modify and distribute it freely, but you may not Sell it — including offering it to third parties, for a fee, as a hosted or supported product or service whose value derives substantially from this software. Third-party components remain under their own terms; see [Third-party notices](#third-party-notices).

Because of the Commons Clause, charging third parties fees for hosting, consulting or support services for this software counts as selling it when the service's value derives substantially from the software, and is not permitted without a separate licence from VoiceTel.

The Odoo manifests declare `Other proprietary` because Odoo's licence list has no entry for MIT with the Commons Clause; the `LICENSE` file is the licence that applies.
