Install **VoiceML Connector** (`voiceml_connector`) on Odoo Community; add **VoiceML CRM** (`voiceml_crm`) for links to leads and opportunities.
On a Twilio company, add `voiceml_twilio_phone` for the browser phone on Twilio's Voice JavaScript SDK; on VoiceML the VoiceML RTC SDK is already bundled.
For AI voice agents, also deploy `voiceml_relay` behind a public `wss://` reverse proxy; calls, the browser phone and SMS work without it.
Python packages, Odoo module dependencies, the Docker Compose quickstart and relay deployment steps are in [Installation and deployment](https://github.com/voicetel/voiceml-odoo-connect/tree/20.0/docs/installation.md).
Read [Upgrading](https://github.com/voicetel/voiceml-odoo-connect/tree/20.0/docs/upgrading.md) before every upgrade, or follow [Getting started](https://github.com/voicetel/voiceml-odoo-connect/tree/20.0/docs/getting-started.md) for a first call.
