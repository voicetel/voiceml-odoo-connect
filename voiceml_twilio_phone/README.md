# Twilio Browser Transport

This optional Odoo 19 add-on registers the existing VoiceML phone panel with the Twilio
Voice JavaScript SDK when the active company uses Twilio.

In **Settings → VoiceML → Account**, a system administrator can enter a Twilio Standard
or Main API key SID and secret, the company’s Twilio account SID, and an account-owned
TwiML App SID. Use keys issued for that account. This signing key is separate from the
account Auth Token used for callback verification.

The connector derives the device identity from the current database, company, and user.
The browser receives a five-minute token; it never receives the signing secret. The
phone panel indicates a successful Twilio registration. Odoo’s browser dial handling and
inbound call routing are separate features; click to call continues to use the
configured phone callback until they are installed.

The bundled Twilio Voice SDK 2.19.1 was taken from the published `@twilio/voice-sdk`
package. The upstream license is in `static/lib/twilio-voice/LICENSE.md`.
