Install **VoiceML/TwiML connector** (`voiceml_connector`) on self-hosted Odoo 19 and 20 Community; it is not available on Odoo Online SaaS because it includes Python code. Add **VoiceML CRM** (`voiceml_crm`) for links to leads and opportunities.
Install the Python packages listed in `requirements.txt`, including `voiceml>=0.9.9`, before installing the module.
For a company using Twilio, add `voiceml_twilio_phone` for the browser phone on Twilio's Voice JavaScript SDK; for VoiceTel the VoiceML RTC SDK is already bundled.
For AI voice agents, also deploy `voiceml_relay` behind a public secure WebSocket reverse proxy; calls, the browser phone and SMS work without it.
Provider webhooks require a public HTTPS `web.base.url` and a TLS-terminating proxy with `proxy_mode = True`. Installation, deployment and upgrade runbooks are maintained in `docs/installation.md` and `docs/upgrading.md`.
