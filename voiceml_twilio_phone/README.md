# Twilio Browser Phone

This optional Odoo 19 add-on registers the existing VoiceML phone panel with the Twilio
Voice JavaScript SDK when the active company uses Twilio, and dials from the browser.

## Setup

In **Settings → VoiceML → Account**, a system administrator enters:

- a Twilio Standard or Main API key SID and its secret, issued for the company's Twilio
  account;
- the company's Twilio account SID, if it is not there already;
- an account-owned TwiML App SID.

Use keys issued for that account. This signing key is separate from the account Auth
Token used for callback verification. Switch on **Twilio Browser Transport**.

Calls from the browser need the TwiML App's Voice URL to be this Odoo's
`/voiceml/webhook/twilio/app`, requested with `POST`. **Route Browser Calls to Odoo**
sets it on the app. Without it the panel still registers, but every call is refused and
ends at once.

Each user needs a caller ID the destination will see: their own **Outgoing Caller ID**,
validated and belonging to the company, or the company's default caller ID.

## Registration

The connector derives the device identity from the current database, company and user.
The browser receives a five-minute token; it never receives the signing secret. The
phone panel shows **Ready** once Twilio has registered the device, **Connecting…** while
it registers and **Offline** after an error.

## Calls from the browser

When the panel is ready, the keypad, the contact directory, the favorites and the
**Call** button on phone fields all dial from the browser. On a CRM record, the call is
logged on that record.

- **Odoo authorizes each call before it starts.** The browser asks Odoo for the number
  it wants; Odoo formats the number, checks the record it was dialed from, chooses the
  caller ID and answers with a single-use ticket. Twilio sends that ticket back when the
  browser calls, and only the ticket is trusted: the destination and the caller ID come
  from Odoo, never from the browser.
- **The call log follows the provider.** Odoo logs the leg from the caller ID to the
  destination when Twilio reports it, keeps its status and duration from Twilio's call
  progress events, and writes the outcome to the CRM record once. The browser's own leg
  is kept as the parent call.
- **The phone callback stays as the fallback.** When the panel is not ready, because the
  transport is not configured, the device is offline or the user has no token, the
  **Call** button places a click-to-call: the provider calls the user's own phone first.
- Mute and DTMF work as on any call. Hold and blind transfer are SIP requests, so they
  are not offered on a Twilio call.

## Webhooks

All three routes are signed like every other VoiceML webhook and answer an empty `403`
on any doubt.

| Route                                 | Twilio's request                                    | Odoo's answer                                                            |
| ------------------------------------- | --------------------------------------------------- | ------------------------------------------------------------------------ |
| `POST /voiceml/webhook/twilio/app`    | The TwiML App's Voice URL, when a browser leg calls | `<Dial callerId answerOnBridge action><Number statusCallback>…</Number>` |
| `POST /voiceml/webhook/twilio/status` | Call progress events of the leg to the destination  | `204`, after logging and updating the call                               |
| `POST /voiceml/webhook/twilio/dial`   | The `<Dial>` action, when the dial ends             | An empty `<Response/>`: the browser leg ends                             |

A ticket is refused unless it is fresh, unused, and the calling leg is the client
identity of the user it was issued to.

## The SDK

The bundled Twilio Voice SDK 2.19.1 was taken from the published `@twilio/voice-sdk`
package. The upstream license is in `static/lib/twilio-voice/LICENSE.md`.
