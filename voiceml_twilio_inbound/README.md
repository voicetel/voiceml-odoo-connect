# Twilio incoming calls

Install this optional add-on with the Twilio browser phone. Enable the Twilio transport
for the active company, then open **Settings → Users → VoiceML** on the receiving user's
record and select **Ring Twilio Browser**. Assign the incoming number to that user. The
user needs VoiceML access and an open Odoo tab with microphone permission.

Direct calls ring the browser and the configured forwarding phone together. Leave the
phone number empty for browser-only calls. If screening is enabled, answer and press
**1** on the keypad to accept. Missed calls follow the existing voicemail route.
Business hours and recording settings still apply.

The checkbox is specific to the active company. It does not change ring groups or
VoiceML SIP routing.
