# Twilio browser phone

Two optional add-ons give a company whose provider is Twilio the browser phone: the same
phone panel as the SIP one, registered with Twilio's Voice JavaScript SDK.

- [`voiceml_twilio_phone`](../voiceml_twilio_phone/README.md): the transport, and calls
  placed from the browser.
- [`voiceml_twilio_inbound`](../voiceml_twilio_inbound/README.md): calls to a user ring
  the user's browser. It needs the first add-on.

Neither changes a file of `voiceml_connector` or `voiceml_relay`: they add settings,
model fields and routes, and extend the phone panel and its call routing in the browser
and on the server.

## Why an add-on

The SIP browser phone registers a per-user SIP credential over secure WebSocket. Twilio
does not accept that registration from a browser: on 2026-12-12 the connector's SIP
WebSocket upgrade against a temporary Twilio SIP domain with registration enabled timed
out. Twilio's browser calling goes through its Voice JavaScript SDK, a short-lived
access token and a TwiML App. That is a different transport from SIP, so it lives in
add-ons a company installs only when it wants them. The SIP browser phone stays the
VoiceML transport; a company on Twilio that installs neither add-on has **Call** as a
click-to-call by callback.

## Setup

**Settings › VoiceML › Account** (system administrators):

1. Switch on **Twilio Browser Transport**.
2. Enter a Twilio **API key SID** and its **secret** (a Standard or Main API key, issued
   for the company's Twilio account), and the **TwiML App SID** of an application on
   that account.
3. Press **Route Browser Calls to Odoo**. It sets the application's Voice URL to this
   Odoo's `/voiceml/webhook/twilio/app`. Without it the phone panel still registers, but
   every call from the browser is refused and ends at once.
4. Give each user a caller ID the destination will recognise: their own **Outgoing
   Caller ID**, validated and belonging to the company, or the company's default caller
   ID. Odoo checks it again when a call is placed.

**Settings › Users › VoiceML** on a user's record, for incoming calls (VoiceML
administrators): select **Ring Twilio Browser**. It is specific to the active company
and applies only to an active internal user with VoiceML access. Assign the incoming
number to that user.

The user needs an open Odoo tab and browser microphone permission. The phone icon shows
**Ready** once Twilio has registered the browser.

Sources: [Voice JavaScript SDK](https://www.twilio.com/docs/voice/sdks/javascript) and
[Access tokens](https://www.twilio.com/docs/iam/access-tokens) (fetched 2026-12-12).

## How it works

### Registration

`res.users.voiceml_twilio_registration()` answers the browser with a five-minute access
token, or with nothing when the user has no VoiceML access or the company has not
enabled the transport. The token is signed with the API key pair and grants an identity
and the application: `odoo_<database>_<company>_<user>`, where `<database>` is a hash of
the database UUID. The browser never receives the signing secret, and the token carries
no call data. The panel refreshes the token before it expires.

### Calls from the browser

With a registered phone, the keypad, the contact directory, the favourites and the
**Call** button on phone fields all dial from the browser:

1. The browser asks Odoo to put the number in E.164 form, as for a SIP call.
2. `voiceml.call.action_twilio_browser_call(number, lead_id)` checks the user, the
   transport, the caller ID and the record the call was placed from, and answers with a
   single-use ticket that lives two minutes (`voiceml.twilio.call`). The ticket names
   the user, the destination and the caller ID.
3. The browser connects to Twilio with the number and the ticket as custom parameters.
   Twilio asks the application's Voice URL, `/voiceml/webhook/twilio/app`. Odoo answers
   from the ticket alone and hangs up unless the request carries a fresh, unused ticket
   and comes from `client:<identity>` of the user the ticket was issued to. The number
   the browser sent is ignored.
4. Odoo answers `<Dial callerId answerOnBridge action><Number statusCallback>`: the
   caller hears ringing until the destination answers.
5. Twilio sends the call progress events of the leg to the destination (`initiated`,
   `completed`) to `/voiceml/webhook/twilio/status`, and the outcome of the `<Dial>` to
   `/voiceml/webhook/twilio/dial`.

The call log follows the provider: the leg to the destination becomes a `voiceml.call`
record when Twilio reports it, with the direction Outbound, the caller ID as **From**,
the destination as **To**, the user, and the browser's own leg as the parent. Its status
and duration come from Twilio's events, and the `<Dial>` action finishes the record if
an event went missing. On a CRM record the outcome is written to that record once.
Nothing is logged before the provider reports the call.

When the phone is not ready, because the transport is not configured, the device is
offline or the user has no token, the **Call** button places a click-to-call by
callback: the provider calls the user's own phone first.

A failed dial reaches the browser as a call error; the panel clears the call and shows a
warning.

### Calls to a user

A number routed to a user, a menu option that dials a user, and an agent's transfer all
go through the same route. For a user with **Ring Twilio Browser**, Odoo dials
`<Dial><Client>` with the user's identity and, when the user has a VoiceML Phone,
`<Number>` as well: the browser and the phone ring together, and the first to answer
takes the call. With no phone number the browser alone rings.

Screening (press 1 to accept, on the browser as on the phone), the ring timeout, call
recording, business hours, the missed-call notice and the voicemail fallback stay on the
connector's routes.

In the browser an incoming call opens the panel with the caller's number or contact
name, and **Answer**, **Reject** and **Hang up** drive the call. A tab that is busy
ignores the call, so another tab and the phone keep ringing.

## Webhooks

| Route                                 | Twilio's request                                    | Odoo's answer                                                                            |
| ------------------------------------- | --------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| `POST /voiceml/webhook/twilio/app`    | The TwiML App's Voice URL, when a browser leg calls | `<Dial callerId answerOnBridge action><Number statusCallback>…</Number>`, or `<Hangup/>` |
| `POST /voiceml/webhook/twilio/status` | Call progress events of the leg to the destination  | `204`, after the call is logged and updated                                              |
| `POST /voiceml/webhook/twilio/dial`   | The `<Dial>` action, when the dial ends             | An empty `<Response/>`: the browser leg ends                                             |

They follow [the common webhook rules](webhooks.md#common-behaviour): `POST` only, the
signature checked first, an empty `403` on any doubt. Each request carries the company's
`AccountSid`.

Sources: TwiML [`<Dial>`](https://www.twilio.com/docs/voice/twiml/dial),
[`<Number>`](https://www.twilio.com/docs/voice/twiml/number) and
[`<Client>`](https://www.twilio.com/docs/voice/twiml/client), and
[`Twilio.Call`](https://www.twilio.com/docs/voice/sdks/javascript/twiliocall) (fetched
2026-12-13).

## Security

- **The signing key** (API key SID and secret) is readable and writable by system
  administrators only. It is separate from the account API key (on Twilio, the Auth
  Token) that verifies webhooks.
- **The token** lives five minutes, is signed with the key, and reaches only the browser
  of the user it names. The secret is never sent to a browser and never logged.
- **The ticket** is 32 random characters, single-use, and refused after two minutes, on
  replay, or when the calling leg is not the client identity of its user. Only the
  ticket is trusted: Twilio warns that the parameters a browser sends with a call are
  not safe, so neither the destination nor the caller ID is read from them.
- **Dial tickets** (`voiceml.twilio.call`) hold who is about to call whom and with which
  caller ID. System administrators can read and remove them, in their own companies;
  nobody else reaches the model, and the webhooks work as the superuser. Tickets that
  were never used are removed after a day, when the next call is placed.
- **RPCs.** `voiceml_twilio_registration` and `action_twilio_browser_call` answer only
  VoiceML users; the second refuses a caller ID that is not validated and of the current
  company, and falls back to the company default.

## Limits

- **Hold and blind transfer are not offered on a Twilio call**: both are SIP requests.
  Mute and DTMF work.
- **Only phone numbers can be dialled.** Extensions and keypad entries with `*` or `#`
  are refused as not a valid phone number; Twilio has no extensions without an
  application that handles them.
- **Ring groups do not ring browsers.** A ring group dials its members' phones. A number
  routed to one user rings that user's browser.
- **Several tabs ring together.** An incoming call opens in every idle tab of the user;
  the first that answers takes it and the others clear. A tab that is on a call ignores
  it, so another tab and the phone keep ringing.
- **The SIP browser phone does not register on a Twilio company.** When the transport is
  enabled the Twilio panel replaces it. Without the add-ons, or with the transport off,
  **Call** places a click-to-call by callback.

## Verification

Covered by tests under both provider profiles: the token and its claims, the dial
authorization and its refusals, every webhook route, the identity check, the call logged
once, the CRM record written once, the phone panel in a real browser, and the inbound
markup (screening, forwarding, browser-only, business hours, voicemail).

Verified live on a Twilio account on 2026-12-12 and 2026-12-13: registration with a
token minted by the add-on; a call placed from the browser, with the TwiML App request,
the call progress events and the `<Dial>` action captured; and a call from Twilio to the
registered browser, answered and hung up.

**Unverified live:** a call from the browser that is answered (a status of In progress
and a duration other than zero), a caller reaching the browser through a number routed
to the user, and the note written to a CRM lead. Their markup is covered by the tests.
