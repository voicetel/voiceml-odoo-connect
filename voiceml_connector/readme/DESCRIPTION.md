Connects self-hosted Odoo 19 and 20 Community to VoiceTel or Twilio: inbound call routing to users, ring groups, queues, spoken menus, apps or AI voice agents, with call logging, recordings, voicemail and transcripts.
A WebRTC browser phone runs the provider's RTC SDK (the VoiceML RTC SDK is bundled for VoiceTel; `voiceml_twilio_phone` brings Twilio's for a company using Twilio), with click-to-call, hold, transfer, conferencing and parking.
SMS and picture messages work in Odoo's composer and in the panel; AI voice agents run through the separate `voiceml_relay` service, and `voiceml_crm` optionally links calls to leads and opportunities.
SIP domains, extensions, credential lists, IP access, trunking and BYOC can be loaded from the provider account and managed in Odoo.
The module requires a self-hosted Odoo 19 or 20 Community installation and a VoiceTel or Twilio account; each Odoo version has its own release (branches `19.0` and `20.0`); it is not available on Odoo Online SaaS because it includes Python code. Python package requirements are listed in `requirements.txt`.
The store summary in `static/description/index.html` is maintained manually with local images and styles.
Project: [voicetel/voiceml-odoo-connect](https://github.com/voicetel/voiceml-odoo-connect). Provider: [VoiceTel](https://voicetel.com). Privacy: [VoiceTel privacy policy](https://voicetel.com/legal/#privacy).
For connector or add-on issues, open a ticket through [GitHub Issues](https://github.com/voicetel/voiceml-odoo-connect/issues) with the module name and version, steps to reproduce, and the expected and actual behavior. Please use GitHub rather than support email for these issues.
For VoiceTel service or account issues, email [support@voicetel.com](mailto:support@voicetel.com).
VoiceTel does not support Twilio's products or TwiML itself; for Twilio account, API, TwiML or service issues, contact [Twilio Support](https://help.twilio.com).
This project is community-driven and source-available. We welcome [issues](https://github.com/voicetel/voiceml-odoo-connect/issues) and [pull requests](https://github.com/voicetel/voiceml-odoo-connect/pulls).
