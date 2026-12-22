# Twilio Browser Phone

This optional Odoo 19 add-on gives a company whose provider is Twilio the VoiceML
browser phone. It ships
[Twilio's Voice JavaScript SDK](https://github.com/twilio/twilio-voice.js) and registers
it as the phone's SDK for a Twilio company. Everything else (the phone panel, the
settings, the access token, the dial tickets, hold and transfer, the webhooks and the
call log) is `voiceml_connector`'s, the same as on VoiceML. The differences are hold,
video and the recording tone. Twilio's SDK has no hold of its own, so on a Twilio
company the connector holds a call by moving the other party to the user's hold queue
through the REST API. Video calls between colleagues are VoiceML only, and no tone is
played when a browser recording starts.

Without this add-on a Twilio company has no browser phone, and the **Call** button on
phone fields places a click-to-call by callback.

## Setup

Install the add-on beside `voiceml_connector`, then set the phone up in **Settings ›
VoiceML › Browser Phone** (system administrators): switch on **Browser Phone**, enter a
signing key (a Twilio Standard or Main API key SID and its secret, issued for the
company's Twilio account) and a TwiML App SID, and press **Route Browser Calls to
Odoo**. The users who should ring in the browser get **Ring Browser Phone** on their
user record.

The whole setup, how calls flow, hold and blind transfer, and the webhooks are in
[Browser phone](../docs/browser-phone.md).

## What it contains

- **The SDK.** Twilio's Voice JavaScript SDK, taken unmodified from the published
  `@twilio/voice-sdk` package, in `static/lib/twilio-voice/twilio.min.js`. The upstream
  licence is in `static/lib/twilio-voice/LICENSE.md`. It is loaded on demand, when the
  phone registers. `static/lib/twilio-voice/VERSION` pins the npm release.
- **The loader**, `static/src/sdk.esm.js`, which adds the SDK to the connector's phone
  SDKs for the provider `twilio`.
- **The server side of it**, `models/res_company.py`, which adds `twilio` to the
  providers that have a phone SDK. Without it a Twilio company's phone is never ready.
- **One legacy route**, `POST /voiceml/webhook/twilio/app`: the TwiML App's Voice URL
  before 19.0.2.0.0. It answers like the connector's `/voiceml/webhook/phone/app`, so a
  TwiML App that still points at it keeps working. Pressing **Route Browser Calls to
  Odoo** moves the app to the new address.

## Updating the SDK

From the repository root, run `bash scripts/update-voiceml-rtc.sh --update twilio` to
vendor the latest stable npm release. Review the release notes and run the browser tests
before releasing. To verify the pinned files against npm without updating them, run
`bash scripts/update-voiceml-rtc.sh --verify twilio`. CI verifies both providers' pinned
releases on pull requests; the scheduled check reports when npm `latest` differs without
changing the files.

## Upgrading to 19.0.2.0.0

The upgrade moves this add-on's former settings (the Twilio Browser Transport switch,
the API key pair and the TwiML App SID) to the connector's **Browser Phone** fields, and
merges **Ring Twilio Browser** into **Ring Browser Phone**. The add-on's own model,
settings and the routes `/voiceml/webhook/twilio/status` and
`/voiceml/webhook/twilio/dial` are gone; the connector's `/voiceml/webhook/phone/*`
routes do their work. `voiceml_twilio_inbound` is retired: its routing of calls to the
browser is part of the connector.
