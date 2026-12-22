# VoiceML/TwiML connector documentation

For readers looking for the right page. Before: the repository [README](../README.md).
Next: [Getting started](getting-started.md) or [Installation](installation.md).

`voiceml_connector` is the core module for self-hosted Odoo 19 and 20 Community, with
calls, a WebRTC browser phone, SMS and SIP settings. It is not available on Odoo Online
SaaS because it includes Python code. Optional `voiceml_crm` links calls to leads and
opportunities, and optional `voiceml_twilio_phone` supplies Twilio's Voice JavaScript
SDK for the browser phone on a Twilio company. For AI voice agents, `voiceml_relay` is
the Python service that streams a language model's replies and runs the agent's tools
through Odoo. The same code runs with VoiceTel or Twilio;
[Architecture](architecture.md) explains how the pieces fit together.

| Reader                         | Start with                                                                             | Reference and next                                                                                                                                                                                                                                                     |
| ------------------------------ | -------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Evaluating                     | [Screenshots](screenshots.md)                                                          | [Side-by-side comparison](comparison.md) with Oduist Connect; limits and timers in [Known limitations](limitations.md) and its [numbers table](limitations.md#the-numbers)                                                                                             |
| New administrator installing   | [Getting started](getting-started.md) (first-call tutorial)                            | [Installation](installation.md) (install, Docker Compose, relay, TLS); [Provider profiles](provider-profiles.md) (VoiceTel or Twilio)                                                                                                                                  |
| Administrator configuring      | [Configuration](configuration.md) (per-company settings, browser phone setup in order) | [Going live](going-live.md); [Upgrading](upgrading.md) (runbook and release notes); [Troubleshooting](troubleshooting.md) (symptoms)                                                                                                                                   |
| Administrator running services | [The relay](relay.md)                                                                  | [SIP](sip.md); [AI voice agents](ai-agents.md); [SMS](sms.md)                                                                                                                                                                                                          |
| End user                       | [User guide](user-guide.md) (calls, panel, texts, conferencing, queues, parking)       | [SMS](sms.md); [VoiceML CRM](../voiceml_crm/README.md)                                                                                                                                                                                                                 |
| Developer / integrator         | [Contributing](CONTRIBUTING.md) (how to contribute) and [Development](development.md)  | [Architecture](architecture.md) (planes and sequence diagrams), [Data model](data-model.md), [Call routing](call-routing.md) (each call path), [Webhooks](webhooks.md) (inputs and outputs), [Browser phone](browser-phone.md) (panel mechanism and RPC/bus reference) |
| Security reviewer              | [Security model](security.md) (groups, rules, secrets)                                 | [Security policy](../SECURITY.md) (vulnerability reporting)                                                                                                                                                                                                            |

Interface labels and menu paths are bold and keep Odoo's spelling; the prose is British.
Every fact has one home, so pages above link rather than repeat it.

VoiceML/TwiML connector is free and community maintained: there are no licence fees and
no required continued development or consulting fees.

Trademark notice: VoiceML/TwiML connector is an independent product by VoiceTel. Twilio
is a trademark of Twilio Inc. VoiceTel is not affiliated with or endorsed by Twilio.

Project, provider, privacy and support links, including the Twilio/TwiML support
boundary, are in the [repository README](../README.md#support-and-project-links). The
project is community-driven and source-available;
[GitHub Issues](https://github.com/voicetel/voiceml-odoo-connect/issues) and
[pull requests](https://github.com/voicetel/voiceml-odoo-connect/pulls) are welcome.
