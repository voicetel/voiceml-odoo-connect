# Browser phone

For the integrator and the developer: how the browser phone works, and its RPC and bus
reference, with links to the webhook reference. **To use the panel, read the
[User guide](user-guide.md); to set it up,
[Configuration](configuration.md#setting-it-up-in-order).** Before:
[Installation](installation.md). Limits and numbers:
[Known limitations](limitations.md).

The browser phone is a phone panel in the Odoo web client. A user makes and takes calls
in the browser, with a headset, while Odoo decides who may call whom, logs the calls and
keeps the routing of calls to the user. It works on both providers with one
implementation: the same panel, the same access token, the same dial tickets and the
same webhooks. The only difference between the providers is which SDK file the browser
loads.

## How it works

The browser runs the provider's official RTC SDK. Odoo has no phone stack of its own.

| Provider | SDK                                                                                                                                | Shipped by                                                                                                                                      |
| -------- | ---------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| VoiceML  | [VoiceML RTC SDK](https://github.com/voicetel/voiceml-rtc-sdk) (`@voicetel.com/voiceml-rtc`), whose browser bundle includes sip.js | `voiceml_connector`, in `static/lib/voiceml-rtc/voiceml-rtc.min.js`; see [bundled version](../voiceml_connector/static/lib/voiceml-rtc/VERSION) |
| Twilio   | Twilio's [Voice JavaScript SDK](https://www.twilio.com/docs/voice/sdks/javascript) 2.19.2 (`@twilio/voice-sdk`)                    | The optional add-on [`voiceml_twilio_phone`](../voiceml_twilio_phone/README.md)                                                                 |

Both bundles are shipped unmodified from their published npm packages. The VoiceML RTC
SDK's licence (MIT with the Commons Clause restriction, VoiceTel) is in
`voiceml_connector/static/lib/voiceml-rtc/LICENSE`; the sip.js MIT notice is in the
bundle's header. Twilio's licence is in
`voiceml_twilio_phone/static/lib/twilio-voice/LICENSE.md`. The SDK is loaded on demand,
when the phone registers, and is not part of the asset bundle.

The two SDKs have the same `Device` and `Call` API and accept the same access-token
format. The panel registers a `Device` with a token minted by Odoo, places calls with
`device.connect()`, and answers, rejects, mutes and sends tones through the `Call`.
Every call from the browser goes through a TwiML App whose Voice URL is this Odoo, so
Odoo answers each call before it starts. Hold is the one place where the SDKs differ:
the VoiceML RTC SDK holds a call in the call itself (`call.hold()`), while with Twilio's
SDK Odoo moves the other party's leg to a hold queue through the REST API. Transfer and
parking are not SDK features on either provider: Odoo moves the other party's leg
through the REST API. Texts are not SDK features either: the panel's
[Messages](#messages) go through the provider's messaging REST API and the connector's
SMS webhook, as every SMS of the company does. The [number card](#number-card) and the
[call activities](#call-activities) read and write Odoo records only, the same on both
providers.

## Setup

The one setup procedure, in order and with a check after each step, is in
[Configuration](configuration.md#setting-it-up-in-order): the users' VoiceML group, the
signing key, the **Browser Phone** switch, **Route Browser Calls to Odoo**, **Ring
Browser Phone** on each user, and two test calls. The fields are in
[Settings](configuration.md#settings) and the network requirements in
[Network](#network).

## Registration

`res.users.voiceml_phone_registration()` answers the browser:

| Situation                                            | Answer                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| ---------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| The user is not an internal user with VoiceML access | `{}`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| The company's browser phone is not set up            | `{"sdk": <provider>, "practice": true}`: the phone icon, with "not set up" and [practice](#practice-mode)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| Otherwise                                            | `{"sdk", "token", "held", "recording", "video", "park_slots", "own_phone", "conference_invite", "queues", "practice"}`: the SDK to load, a token, the call in the hold queue, the company's recording policy (`off`, `choice` or `always`), whether [video calls](#video-calls) are offered, its number of [parking slots](#call-parking), whether the user has a **VoiceML Phone** (see [Calls from your phone](#calls-from-your-phone)), a pending [conference invitation](#participants-and-invitations), the user's [queues](#agent-pickup), and `true` for practice. With `favorites_from` the browser keys of favourites to move (see [Upgrading to 19.0.2.0.0](upgrading.md#upgrading-to-190200)), and with `dnd_until` the user's [Do Not Disturb](#do-not-disturb) while it is in force |

The systray shows the phone icon for an answer with a `token` or with `practice`, so a
VoiceML user always has it.

The token is an HS256 JWT in the platform's access-token format:

- header `cty: twilio-fpa;v=1`;
- `iss` the signing key SID, `sub` the account SID, a lifetime of one hour
  (`exp - iat = 3600`), and a unique `jti`;
- grants: the `identity`, `voice.incoming.allow = true`, and
  `voice.outgoing.application_sid`, the TwiML App.

The identity is
`odoo_<first 16 hexadecimal digits of sha256(database.uuid)>_<company id>_<user id>`. It
is unique per database, company and user, so two databases on one account never ring
each other's users. It is also the name of the user's hold queue on Twilio.

The browser never receives the signing secret or a SIP password. The access token
contains no call data; the panel's authenticated requests return only the signed-in
user's own held calls, queue entries, invitations, recent calls, messages and
number-card history. The panel renews the token before it expires (`tokenWillExpire`,
then `updateToken`), and again after an expired-token error (VoiceML 31205 or Twilio
20104), for example when the computer wakes. Concurrent notices share one renewal per
device. If Odoo is temporarily unreachable, renewal retries with backoff while the SDK
keeps its current token. A response for a device that has been replaced or signed out is
ignored. A sign-in the platform refuses (20101, 31201, 31202, 31203, 31207) shows
"Sign-in refused" with a **Retry** button. The SDK reconnects by itself after a network
loss; the panel shows **Offline** until it is registered again. `closeProtection` asks
before a tab with a call is closed.

## The panel

The phone icon in the systray opens the panel, identically on both providers. How to use
it is in the [User guide](user-guide.md#the-browser-phone); this section is its
mechanism and RPC contracts.

### The header

States (**Ready**, **Connecting…**, **Offline**, **Sign-in refused**) and buttons are in
[the guide](user-guide.md#the-browser-phone). Mute the ringer calls
`device.audio.incoming(false)` on the SDK (no ringtone, but the panel still opens and
the systray bell still shows). The phone-source button needs registration `own_phone`
true. Local storage `voiceml.phone.preferences:<user id>` holds `ringerMuted` (default
on), `callFrom` (`browser`) and `alerts` (off) per user; Do Not Disturb lives on the
Odoo user.

### Do Not Disturb

`res.users.voiceml_phone_dnd(60)` sets the user's **Do Not Disturb Until** an hour ahead
and `voiceml_phone_dnd(False)` clears it; the method takes 1 to 1440 minutes, anything
else clearing the field. Registration's `dnd_until` restores it after reload. The field
also sits on the user form (**VoiceML** tab, for editors of users) and preferences (any
date and time; past times are not in force). Call effects are in
[Call routing](call-routing.md#to-a-user) and
[Do Not Disturb](user-guide.md#do-not-disturb).

### Tabs

Base tabs (**Keypad**, **Recent**, **Favorites**, **Messages**, **Activities**) show
only while ready with no call on screen, plus **Queues** for an agent of an active queue
and **Parked** when the company has parking slots. During a call or while not ready only
the keypad shows (**Messages** opens conversations beside a call);
[Hold and dial](#hold-and-dial-voiceml) selects the keypad tab.

Favourites live in local storage (`voiceml.phone.favorites:<provider>:<user id>`, up
to 50) as keys only: a number, or `user:<id>` for a colleague. Opening the tab calls
`res.users.voiceml_phone_colleagues("", ids)` for names and statuses. Ids it does not
return (past its 15-colleague cap, or who left the company) render as "A colleague" with
`callable` false, as do `dnd` and `unreachable` ones; a failed lookup leaves them
unnamed until a later load.

### The dial field

The dial field (`state.entry`) searches `SEARCH_DELAY` (250 ms) after the last key,
dropping results if the field changed meanwhile:

- Colleagues (`state.colleagueMatches`, first) from `voiceml_phone_colleagues(query)`:
  up to 15 by `name`, ordered by name.
- Unassigned extensions after them in `state.colleagueMatches` from
  `voiceml_phone_extensions(query)`: up to 20 by `username`, ordered by user name,
  queried only when no call is on screen (`!this.state.phase`). Every entry of this
  combined list renders.
- Contacts (`state.matches`) via `searchRead` on `res.partner` (`limit: MATCHES`, eight
  contacts, ordered by name, `phone_sanitized` required, access rights applied): `name`
  `ilike` with a letter (`\p{L}`), `phone_sanitized` `ilike` with three or more digits
  and no letter. No contacts list with fewer than three digits and no letter; neither
  letter nor digit searches nothing.

Click, star and number-card use outside a call are in [Calling](user-guide.md#calling);
the remaining contract:

- An extension row calls `callExtension(extensionId)` (`dial` with `extensionId`,
  refused during a call by `dial()`), has no star and is no transfer/consult target. A
  colleague row [calls](#calls-to-a-colleague) when idle and
  [blind-transfers](#blind-transfer) during a call, disabled unless `canRing` (and
  `canTransfer` in a call). Clicking a contact during a call copies its number to
  `state.entry` for **Transfer**.
- Enter (`onEntryKeydown`) is ignored in a call. Else it picks the first `canRing`
  colleague/extension only if an extension or the field has a letter, else first contact
  only if the field has a letter, else dials typed text as **Dial**.
- **Text this number** (`textEntry`) renders only when
  `!state.phase and state.status === 'registered'`, formats to E.164 (company country)
  and opens the [conversation](#messages) on **Messages**; empty input says "Enter the
  number to text."
- Failures: contact `searchRead` failure shows "Could not load contacts."; a failed
  `voiceml_phone_colleagues` empties `colleagueMatches` while contacts still list; a
  failed extension lookup alone catches to `[]`, keeping colleagues.

### Colleagues

`res.users.voiceml_phone_colleagues(query, ids=None)` answers colleagues of the current
company and VoiceML User group, other than the user, by `name` matching `query` or in
`ids` (favourites), at most 15 by name (`[]` for non-VoiceML users). Each is
`{id, name, status, presence, extension, video}` (`video` whether a
[video call](#video-calls) would ring their browser). Unassigned extensions come from
`voiceml.sip.credential.voiceml_phone_extensions(query)` (VoiceML users only, `[]` else)
with `id`, `extensionId`, `key` (`"extension:<id>"`), `name`, `username`, `domain`,
`status` (`available`/`unreachable`). User-facing labels are in
[Calling](user-guide.md#calling); statuses are:

- `available` (`canRing` true): rung via a **VoiceML Phone**, **Ring Browser Phone** or
  preferred extension; label from `presence`.
- `busy` (`canRing` true, label "On a call"): rung and on a call (below).
- `dnd` (`canRing` false, "Do not disturb"): **Do Not Disturb Until** in force.
- `unreachable` (`canRing` false, "No phone"): no VoiceML Phone, browser phone or
  callable preferred extension in the company.

`canRing` tests only `status` in `available`, `busy`; `presence` (`Online` for
`im_status` `online`, `Away` for `away`, else empty) is a label only. `busy` is best
effort from `in-progress` company `voiceml.call` rows created within `CALL_WINDOW` (four
hours) with `user_id` or `peer_user_id` equal to the user, so lost final events expire
after four hours.

### Recent calls

`res.users.voiceml_phone_recent(limit=40)` (`limit` an int in 1 to `MAX_RECENT` = 100,
else 40) answers the current company's newest calls matching the own-calls domain
(`user_id`, `handoff_target_id`, `peer_user_id` or `ring_user_ids` naming the user)
under normal `search` record rules. Administrators get this own-calls list too;
non-VoiceML users `[]`. Lines are
`{id, direction, number, name, partner_id, colleague_id, outcome, duration, date}`
(`number` `from_number` or `to_number`, `name` contact). An
[internal call](#calls-to-a-colleague) has `direction` `outbound` for `user_id` and
`inbound` for `peer_user_id`, the other user's `name` and `colleague_id`, `number` `""`
and `partner_id` `False`. (See also [Data model](data-model.md#resusers).)

`outcome` from the viewer's side:

| `outcome`                                                         | Condition                                                                                 |
| ----------------------------------------------------------------- | ----------------------------------------------------------------------------------------- |
| `voicemail` (inbound side)                                        | `voicemail_sid` set                                                                       |
| `missed` (inbound side)                                           | Otherwise `missed` set, or `status` in `busy`, `failed`, `no-answer`, `canceled`          |
| `answered` / `in_progress` (inbound side)                         | Otherwise `status` `completed` / other                                                    |
| `answered`, `no_answer`, `busy`, `cancelled`, `failed` (outbound) | `status` `completed`, `no-answer`, `busy`, `canceled`, `failed` (`in_progress` otherwise) |

Labels, grouping, arrows and per-line buttons (call back, text, number card, open, star)
are in [Calling](user-guide.md#calling).

`missed` on `voiceml.call` is set by the `<Dial>` actions of a call to a user
(`/voiceml/webhook/dial/<user>`, including colleague transfers) and of a ring group
(`/voiceml/webhook/ring/dial/<number>`) on dial status no answer, busy or failed — a
declined screening is not a miss — because the caller's leg usually ends `completed`
after voicemail. Calls logged before the field are unmarked
([Known limitations](limitations.md#calls)).

### The caller card

Layout and buttons are in [During a call](user-guide.md#during-a-call) and
[Incoming calls](user-guide.md#incoming-calls); lookups apply results only while
`this.session === call`. For an E.164 `state.remote` (`/^\+\d+$/`) that does not start
with `client:`, `identifyCaller` runs `searchRead` on `res.partner` (`phone_sanitized`
equal, `limit: 2`, user rights): one match sets `callerName`/`callerId`, several set
`callerShared` (no name, no **Open contact**/**Create contact**), none offers **Create
contact** (dialog pre-fills number, re-looks up on close); failure leaves the number.
For `client:<identity>` callers `res.users.voiceml_phone_identify(identity)` (VoiceML
users only: same `database.uuid` hash, current company, active internal VoiceML user,
else `False` shown as "A colleague") names a colleague without contact buttons. **Text
the caller** and **Number card** appear only for E.164 numbers and open the
[thread](#messages) beside the call and the [card](#number-card) (without **Call**
during a call). Call-log contact matching is separate
([Known limitations](limitations.md#calls)).

### Tones

On a connected call keypad and keyboard digits, `*` and `#` call
`call.sendDigits(digit)` once per press (no repeat), ignored while a field, text area,
list or editor has focus or Ctrl, Alt or Cmd is held. `state.tones` keeps the last 24
characters (`.slice(-24)`) shown as "Tones: …"
([the guide](user-guide.md#during-a-call)).

### The systray

With a call on screen and the panel closed it shows connected duration and red **Hang
up** (rejecting while still ringing in). The phone icon shows a bell on ringing or
[waiting](#a-call-waiting) calls, a pause sign for a [hold queue](#hold-queue-twilio)
call, the users icon for a pending
[conference invitation](#participants-and-invitations), an unread
[conversation](#messages) badge from registration on, and **Practice** in
[practice](#practice-mode).

### Desktop alerts

Alerts request Notification permission and fire only for calls starting to ring on a
hidden page: `"Incoming call"` / `"Open Odoo to answer."`, naming nobody
([Security model](security.md#the-browser-phone)). Click focuses Odoo and opens the
panel; answer or end closes the notification. Failure texts are "This browser cannot
show desktop alerts." and "The browser does not allow desktop alerts for this site.
Allow them in the site settings." ([guide](user-guide.md#desktop-alerts)).

### Audio and phone checks

Only **Reconnect** talks to Odoo (releases `Device`, re-registers via
`voiceml_phone_registration()`, disabled in a call); devices and tests are local
([guide](user-guide.md#audio-devices-and-phone-checks),
[privacy](security.md#the-browser-phone)).

- **Constraints.** Chosen microphone:
  `device.audio.setAudioConstraints({deviceId: {ideal: <id>}})` — opened by the SDK only
  for a call and closed after, falling back to default if absent; **Browser default**
  calls `unsetAudioConstraints()`. Speaker and ringtone appear only if
  `device.audio.isOutputSelectionSupported` and set `speakerDevices` and
  `ringtoneDevices`.
- **Tests.** Microphone test measures three seconds, records and sends nothing:
  `device.audio.testMicrophone()` on VoiceML, Web Audio level bar on Twilio. Results
  separate heard sound, open-but-silent, permission refused, no usable device and
  unsupported browser, and report an already-blocked permission on open without opening
  the mic. Speaker test: `device.audio.testOutput()` on VoiceML; on Twilio
  `speakerDevices.test()` where outputs can be chosen, else a browser tone (nothing
  downloaded).
- **Audio details (VoiceML).** `runDiagnostics()` reports mic access, input/output
  counts, output selection and hardware-key support; opens no mic, plays nothing, stores
  no device ids.
- **Naming and persistence.** Labels are withheld by the browser until mic permission:
  **Allow the microphone** captures once, closes at once and re-lists. Choices live in
  local storage `voiceml.phone.audio:<user id>` applied to every `Device`; lists follow
  `devicechange`. An absent chosen device stays chosen with the default used; an
  unusable choice shows "This device could not be used." and is not stored.

**Call check.** Runs `Device.runPreflight()` on its own `Device` instance (sign-in,
network and audio both ways, ringing nobody, no microphone) for about 20 seconds:

- `res.users.voiceml_phone_check()` issues a five-minute token with a single-use TwiML
  App ticket parameter and identity `<identity>_check`. That identity is never rung (SDK
  preflight declines calls ringing its device) and neither its ticket nor real tickets
  cross-redeem ([Security model](security.md#the-browser-phone)).
- Odoo answers its ticket with `<Say>` and hang-up: no `voiceml.call` row, billed as a
  browser call by the provider.
- Blocked during a call and stopped by an incoming or placed call, **Stop** or closing
  the audio view. Reports delay, jitter, packet loss and quality, or failure of sign-in,
  TwiML App or network.
- Twilio preflight downloads SDK sounds and `cowbell.mp3` from
  `https://sdk.twilio.com/js/client/sounds/releases/1.0.0/` (normal sounds are local): a
  strict `connect-src`/`media-src` CSP or offline network must allow
  `https://sdk.twilio.com` for the check.

### Mute and hang-up keys

VoiceML binds headset/system mute and hang-up via `device.audio.hardwareControls` (Media
Session `togglemicrophone`, `hangup`): taken on answer only in the audio tab, released
with no answered call, never answering or rejecting a ring, sharing **Mute** state and
following **Switch** or Hold and answer; **Audio details** reports support, Twilio's SDK
has none. An unplugged in-use device (SDK `deviceChange` listing lost devices) shows the
guide's default-device notice
([Audio devices](user-guide.md#audio-devices-and-phone-checks)).

### Call errors

Failed calls clear with a notice keyed by SDK error code; user remedies are in
[If a call fails](user-guide.md#if-a-call-fails).

- `31401`: "The browser refused the microphone. Allow it for this site, then call
  again."
- `31402`: "No microphone could be used. Check that one is connected and not used by
  another application."
- `31003`: "The connection to the phone server timed out. Check the network or the
  firewall."
- `31005`: "The connection to the phone server was lost. Check the network or the
  firewall."
- `53405`: "The call's audio could not be connected. The network may block it: check the
  firewall."
- Any other code, or `device.connect()` failing to yield a call: "The phone could not
  complete the call."

Not every SDK `error` ends a call (a failed tone send does not): the panel checks
`call.status()`. A live call stays on screen with "The phone reported a problem with the
call."; fatal audio failure (53405) ends it first and still shows its notice.

### A lost connection during a call

Both SDKs recover dropped paths themselves (`reconnecting`, `reconnected`
[guide](user-guide.md#if-the-connection-drops-during-a-call)). Meanwhile the guide's
reconnecting banner shows on the panel, [mini phone](#mini-phone) and
[other tabs](#several-tabs) (other line in its banner). **Mute**, tones and **Hang up**
stay enabled; hold, transfer, consult, park, record, conference and second line wait. On
reconnect mute and hold re-sync from the SDK call; unrecoverable failure ends the call
with a [call error](#call-errors). Header **Offline** is separate.

### Call quality

`warning` and `warning-cleared` events drive banners in panel and mini phone
([guide](user-guide.md#if-the-sound-is-bad)): any network warning (`high-jitter`,
`high-rtt`, `low-mos`, packet loss) shows "The network is poor: the sound may break
up."; `constant-audio-input-level` alone while not muted shows "Your microphone sends no
sound. Check that it is not muted." `constant-audio-output-level` is ignored. Banners
clear with the last matching warning, hide during hold or reconnect, and track per line.
Only warning names are read: metrics and addresses are never shown, logged or sent.

**Feedback (`call.postFeedback()`).** After an answered non-conference, non-practice
call, thumb up sends score 5 and thumb down with a reason (choppy, one side silent,
delay, noise, echo, dropped) sends score 1 plus issue to the provider through the SDK;
Odoo keeps nothing and nothing goes unless clicked.

## Calls from the browser

How users place calls and when click-to-call by callback is used instead is in
[Make a call](user-guide.md#make-a-call) and [Calling](user-guide.md#calling); the flow
is drawn in [Call routing](call-routing.md#calls-from-the-browser-phone). Extensions
pass by ID and label, never SIP URI (which stays on the server). Wire sequence:

1. `res.users.voiceml_dial_number` formats a typed number to E.164 from the company's
   country (skipped for colleague, video and extension calls, which pass ids).
2. `voiceml.call.action_browser_call(number, lead_id=False, user_id=False, video=False, extension_id=False)`
   ([Data model](data-model.md#voicemlcall-the-call-log)) checks user, browser phone
   readiness, caller ID and record `lead_id` and returns `{ticket, to}` (extension:
   `{ticket, to, extension_id}`; colleague below). The single-use ticket lives two
   minutes on a `voiceml.phone.call` row
   ([Data model](data-model.md#voicemlphonecall-browser-phone-calls)) naming user,
   destination and caller ID (rights: [Security](security.md#the-browser-phone)).
3. The browser calls `device.connect({params: {To, Ticket}})`. The provider posts to the
   TwiML App Voice URL `POST /voiceml/webhook/phone/app`, which redeems the ticket
   row-locked and answers it alone — hanging up with a log warning unless fresh, unused
   and from `client:<identity>` of the ticket's user. Browser `To` is ignored.
4. Odoo answers `<Dial callerId answerOnBridge action="/voiceml/webhook/phone/dial">`
   with
   `<Number statusCallback="/voiceml/webhook/phone/status" statusCallbackEvent="initiated completed">`,
   so the user hears ringing until answer.
5. The destination leg becomes a `voiceml.call` when the provider reports it (outbound,
   caller ID as **From**, destination **To**, `user_id` and browser leg as parent);
   status and duration follow leg events (including hold/transfer) and the
   `/voiceml/webhook/phone/dial` `<Dial>` action closes it if an event was missed. A
   `lead_id` outcome is written once. Logging for users is in
   [Which browser calls are logged](user-guide.md#which-browser-calls-are-logged); dial
   failures are [call errors](#call-errors).

## Calls from your phone

With a **VoiceML Phone** the user can place numbers by callback instead of from the
browser; steps are in [Calls from your phone](user-guide.md#calls-from-your-phone).

- `callFrom` (`"browser"` or `"phone"`) lives in local storage
  `voiceml.phone.preferences:<user id>`. `own_phone` in `voiceml_phone_registration()`
  gates the toggle and ignores a stored `"phone"` choice when false (calling falls back
  to browser). `own_phone` is read at sign-in, so a **VoiceML Phone** change counts
  after reload or **Reconnect**; callback without one is refused ("Set your VoiceML
  phone in your preferences first."). The panel must be **Ready** to place from the
  phone; otherwise panel dials do not run.

With `callFrom` `"phone"`, numbers from keypad, contact search, Recent, Favorites, the
number card, a thread or an activity call
`voiceml.call.action_click_to_call(number, lead_id)`
([Click-to-call](call-routing.md#click-to-call)) rather than `action_browser_call`: the
panel clears `state.entry`, shows "Calling you on _phone_." and creates no browser call
(in-call controls do not apply); the provider rings the user's **VoiceML Phone** with
screening, then dials with their caller ID and logs the user's leg as a click-to-call.
For a lead's activity `lead_id` links the call to the lead directly only when the lead
has that number and the user may read it (with `voiceml_crm`); otherwise it is created
unlinked and can still match later
([Calls on leads](user-guide.md#calls-on-leads-and-opportunities)).

Exceptions regardless of `callFrom`: colleagues are still browser calls
([Calls to a colleague](#calls-to-a-colleague)); second lines placed beside a held call
([Consult](#consult) or [Hold and dial](#hold-and-dial-voiceml)) are browser calls
joined in the browser; and Odoo's phone-field **Call** button is not intercepted by the
panel — it places its own callback in any tab (including a [following](#several-tabs)
one), ringing the user's phone first.

## Calls to a colleague

Rung like any [call to a user](#calls-to-a-user); guide coverage is in
[Calling](user-guide.md#calling) and
[Which browser calls are logged](user-guide.md#which-browser-calls-are-logged). On the
wire:

1. `voiceml.call.action_browser_call(False, False, user_id)` checks the target is an
   active internal user of the company with the VoiceML User group, not the caller,
   reachable and not in Do Not Disturb, else refusing with "This colleague cannot take a
   call right now." It answers `{ticket, to, colleague_id, video}` (`to` the colleague's
   name) and marks the `voiceml.phone.call` row **Internal** with the colleague named.
2. The browser dials `device.connect({params: {To: "colleague", Ticket}})`. Routing
   follows the token's `application_sid`, so `To` is a label only and the TwiML App
   reads the ticket alone as for a number.
3. The TwiML App answers with the colleague's own route
   ([Calls to a user](#calls-to-a-user),
   [To a colleague](call-routing.md#to-a-colleague)): browser, preferred extension and
   **VoiceML Phone** together, their screening, timeout, voicemail and missed-call
   notice, with `callerId` on the legs set to the caller's validated caller ID (or
   company default). Prompts name the calling user; a number's business hours do **not**
   apply.
4. Logged once as **Internal** `voiceml.call` under the caller's browser leg: `user_id`
   the caller, `peer_user_id` (**Colleague**) the callee, no **From**, **To** or
   contact. Callee legs send `statusCallbackEvent="answered"` to
   `/voiceml/webhook/phone/status`: first answer sets **In Progress** (both users then
   `busy`) and that leg becomes the other-party leg for hold/transfer (losing legs do
   nothing). Final status and duration come from `/voiceml/webhook/dial/<user>` and the
   TwiML App status callback `/voiceml/webhook/call-status` (set by **Route Browser
   Calls to Odoo**, which databases routed before 19.0.2.2.0 must press again —
   [Upgrading](upgrading.md#upgrading-to-190220)).

Never linked to a CRM lead; voicemail and recording scope, and `client:<identity>`
naming on the callee's [caller card](#the-caller-card), are in
[Known limitations](limitations.md#calls) and the guide links above.

### Video calls

Usage is in [Video calls with a colleague](user-guide.md#video-calls-with-a-colleague);
scope, **Video Calls Between Colleagues** and **Always** exclusion in
[Configuration](configuration.md#video-calls) and
[Known limitations](limitations.md#calls).

1. `action_browser_call(False, False, user_id, True)` also checks company video and that
   the colleague's **browser** (not phone) is reachable, else refuses "This colleague
   cannot take a video call." Ticket row is marked **Video Call**.
2. TwiML rings only the colleague's browser, with `answerOnBridge` so the caller is
   answered on colleague answer, not browser ring:

   ```xml
   <Dial answerOnBridge="true" ...>
     <Client ...>
       <Identity>odoo_...</Identity>
       <Parameter name="BypassMedia" value="true"/>
       <Parameter name="Video" value="true"/>
     </Client>
   </Dial>
   ```

   `BypassMedia` joins the browsers directly (VoiceML's own media servers carry sound
   only); `Video` marks the call kind to the callee's panel.

3. Sound connects first; the caller's camera starts after answer via
   `device.meeting.startVideo()`, retried up to three times while browsers join. The
   callee opts in with their camera button.

Both `<video>` elements are muted in the DOM (SDK plays sound), with remote and local
inset. Closing the panel hides them without stopping the camera (it stops on user
toggle, hold or call end); Hold, Hold and answer and line switch turn it off first. A
call resumed from queue/hold, taken over by another tab, transferred or moved to a
conference becomes audio-only. Blocked/missing/refused camera shows a notice and sound
continues. Video calls have no **Record** button and refuse `action_browser_record` ("A
video call cannot be recorded.") because media never crosses the recorder.

## Calls to a user

Numbers routed to a user, menu options, agent handoffs,
[blind transfers](#blind-transfer) and [colleague calls](#calls-to-a-colleague) share
this route. With **Ring Browser Phone** active, Odoo answers:

```xml
<Dial timeout="20" action="https://odoo.example.com/voiceml/webhook/dial/7">
  <Client url="https://odoo.example.com/voiceml/webhook/screen/7">odoo_…_1_7</Client>
  <Number url="https://odoo.example.com/voiceml/webhook/screen/7">+15551234567</Number>
</Dial>
```

A preferred extension adds `<Sip>` `sip:<extension>@<domain>` beside `<Client>` (chosen
under **VoiceML › Preferences** if several; automatic if one). Browser, extension and
**VoiceML Phone** ring together, first answer winning. Screening (**1** on the keypad
sends DTMF), timeout, recording, business hours and voicemail run on normal connector
routes ([Call routing](call-routing.md#to-a-user)).

**Ring Browser Phone** needs an active internal VoiceML user in a set-up company with no
[Do Not Disturb](#do-not-disturb); it applies likewise to ring groups and reaches an
agent handoff target having a browser, extension or phone. Under DND nothing rings and
calls go to voicemail after business hours. Panel behaviour (Answer/Reject, call waiting
when connected and lines free, ignoring further legs so other devices ring, phone-tab
audio and desktop alerts) is in [Incoming calls](user-guide.md#incoming-calls),
[A second call](user-guide.md#a-second-call) and
[Several tabs](user-guide.md#several-tabs).

## Hold and blind transfer

User steps are in [Hold](user-guide.md#hold) and
[Transferring](user-guide.md#transferring); routing flows in
[Hold and resume](call-routing.md#hold-and-resume) and
[Blind transfer](call-routing.md#blind-transfer). Mute and tones use the SDK on both
providers; blind transfer, attended transfer and parking always move the remote leg via
Odoo REST calls. Hold splits by SDK capability:

- SDKs with `call.hold()` (VoiceML): [in the call](#hold-in-the-call-voiceml), with no
  Odoo server or webhook involvement; **Resume** continues the same call.
- Without it (Twilio): in the [hold queue](#hold-queue-twilio) moved by Odoo; **Resume**
  places a new browser call.

### Moving the other party's leg

Twilio hold, blind transfer and parking update the **other party's leg** via
`POST /Calls/<sid>` (`Twiml` for hold/park, `Url` with `Method=POST` for transfer,
`Status` to end a held call). The browser leg ends itself; the panel hangs it up after
five seconds if not.

Target leg is the leg Odoo dialled on outbound (first event, else `in-progress` child of
browser leg) and caller's leg on inbound. First control verifies the browser leg with
`GET /Calls/<sid>`: same account, `to` equal to `client:<identity>` of this user,
`in-progress` and with a parent; anything else is refused with a log warning (only own
live calls controllable; [Security](security.md#the-browser-phone)).

### Hold in the call (VoiceML)

The VoiceML RTC SDK (0.4.1+) adds `call.hold(onHold)` and `call.isOnHold()`: `true`
sends a re-INVITE with media `sendonly` (browser stops sending audio, platform hold
music may play) on the same call; `false` sends `sendrecv`. The promise resolves on
platform acceptance and rejects on refusal, leaving the call unchanged and showing "The
other party did not accept the hold change.".

Holding alone keeps the call on screen; **Hold and answer**, **Hold and dial** and
**Consult** hold the same way and set it aside as
[the other line](#the-other-line-voiceml). Held calls still
[blind-transfer](#blind-transfer). No RPC, webhook or queue is involved
([guide](user-guide.md#hold)).

### Hold queue (Twilio)

For Twilio and any SDK without `call.hold()`; flow in
[Hold and resume](call-routing.md#hold-and-resume), use in [Hold](user-guide.md#hold):

- **Hold.** `voiceml.call.action_browser_hold(call_sid)` puts the remote party in
  `<Enqueue waitUrl="/voiceml/webhook/phone/hold/<id>" action="/voiceml/webhook/phone/held/<id>">`
  on queue `identity` (hold prompt roughly every 20 seconds) and ends the browser leg.
  Limit one held call per user and company
  ([Known limitations](limitations.md#the-numbers)); a second hold is refused.
- **Resume.** `voiceml.call.action_browser_resume(session_id)` reissues a single-use
  `{ticket}` from the held row; the browser calls with it and gets
  `<Dial action="/voiceml/webhook/phone/dial"><Queue>identity</Queue></Dial>` (only
  while no call is on screen).
- **End.** `voiceml.call.action_browser_hangup_held(session_id)` sets `Status=completed`
  on the held leg.
- **Sync and timeout.** `held` comes in registration (restored after reload) and on
  `voiceml_phone/held` bus notices to all user tabs; **Resume**/**End** show in tabs
  without a screen call. Hang-up on hold clears it; after 15 minutes the party leaves
  the queue to inbound voicemail or an outbound goodbye, then hangs up.

### Blind transfer

`voiceml.call.action_browser_transfer(number, call_sid=False, session_id=False, user_id=False)`
sends live leg `call_sid` or held-queue row `session_id` to `number` or `user_id` blind
([user steps](user-guide.md#transferring)). Odoo updates the remote leg by REST (`Url`,
`Method=POST`) to `/voiceml/webhook/phone/transfer/<id>`; that signed route answers only
for the other party's leg of that browser call with the destination from the row (else
hangs up; [Security](security.md#the-browser-phone)). Browser leg ends ("The call was
transferred.").

- **To a number.** `/transfer/<id>` returns
  `<Dial action="/voiceml/webhook/phone/transferred/<id>"><Number>`: outbound presents
  the call's original caller ID, inbound passes the caller's own number. On failure to
  bridge, `/transferred/<id>` plays the guide's unavailable prompt, then offers the
  transferer's voicemail (inbound) or a goodbye (outbound) and ends.
- **To a colleague.** `user_id` uses the dial-field or transfer-list selection in the
  guide (up to 15 colleagues, statuses omitted in the list). Odoo re-checks target
  availability at transfer time including Do Not Disturb (a colleague on a call is still
  allowed), dialling via `<Dial>` to `/voiceml/webhook/dial/<user>` as in
  [Calls to a user](#calls-to-a-user) (business hours do not apply). The colleague sees
  the caller's number (inbound) or company number (outbound) and screening names the
  party Odoo called.

**Recording and log.** Numbers with **Record User Calls** record after transfer from the
new `<Dial>`'s `record-from-answer`, reported to `/voiceml/webhook/recording` with
`?part=transfer` into **Recording After Transfer**, played from
`/voiceml/audio/<call>/transfer_recording` ([Webhooks](webhooks.md)). Log fields
**Transferred By**, **Transferred To** and **Transferred To Number** and chatter follow
the guide; the receiving colleague may read the call and gets its voicemail notice
([Security](security.md#the-browser-phone)). Browser recordings end with their leg.

Sources: VoiceML RTC SDK README and CHANGELOG 0.4.1 (`call.hold()`); TwiML
[`<Enqueue>`](https://www.twilio.com/docs/voice/twiml/enqueue) and
[`<Queue>`](https://www.twilio.com/docs/voice/twiml/queue); Twilio
[Modify calls in progress](https://www.twilio.com/docs/voice/tutorials/how-to-modify-calls-in-progress).

## Two lines

A panel holds at most two calls: the call on screen and one other (a waiting call, or on
VoiceML a call held beside it; [Known limitations](limitations.md#the-numbers)).
`Device` is created with `allowIncomingWhileBusy: true` so the SDK reports calls
arriving during another. Button labels, switching steps and what the user sees are in
[A second call](user-guide.md#a-second-call).

Beside a held call the single-call methods fail (`device.connect()` is refused and
`call.accept()` would end the held call), so where `device.capabilities` reports them
the panel uses the VoiceML RTC SDK's multi-call controls:

| Action                              | SDK method                   | Capability    |
| ----------------------------------- | ---------------------------- | ------------- |
| Place or consult beside a held call | `device.connectAdditional()` | `multiCall`   |
| Answer beside a held call           | `device.answerWaiting(call)` | `callWaiting` |
| **Switch**                          | `device.swapCall(call)`      | `swap`        |

Each added leg still redeems its own dial ticket. Without multi-call capabilities
(Twilio's SDK) single-call methods are used and the second line is the hold queue, so
the browser never carries two SDK calls.

### A call waiting

Offered only while the screen call is connected and no other line or waiting call
exists; otherwise the panel ignores the new leg so other devices keep ringing.
**Decline** calls `call.reject()` and leaves the screen call up. The banner label uses
the [caller card](#the-caller-card) lookup. Auto-opening of the panel and other tabs,
the mini phone view, systray bell and desktop alerts follow
[A second call](user-guide.md#a-second-call). A waiting call that ends before answer
clears; if the screen call ends while one waits, the waiting call becomes an ordinary
incoming call on screen.

### Hold and answer

Holds the screen call by that provider's normal **Hold** and answers the waiting call:

| Provider | The first call                                                                           |
| -------- | ---------------------------------------------------------------------------------------- |
| VoiceML  | `call.hold(true)` in the call, kept as [the other line](#the-other-line-voiceml)         |
| Twilio   | `action_browser_hold` to the [hold queue](#hold-queue-twilio); browser leg ended at once |

If the waiting caller hangs up during the hold, the first call comes back off hold. If
the hold is refused nothing is answered and both calls stay as they were, with the hold
refusal notice ([A second call](user-guide.md#a-second-call)).

### Hold and dial (VoiceML)

Shown only for an SDK with `call.hold()` during a connected call with no other line: it
holds in-call as [the other line](#the-other-line-voiceml) and selects the keypad tab
for a normal dial. A refused hold keeps the call on screen. On Twilio, **Hold** already
frees the browser line, so the user holds and dials.

### The other line (VoiceML)

Each line keeps its own SDK `Call` and its caller card, duration, tones, mute, hold and
recording state, restored when it returns to screen. **Switch** uses `swapCall`: when
the platform refuses one side's change, the SDK takes the screen call back off hold so
both stay as they were.

A new incoming call can ring on screen while the other line is held and the screen is
free. When the screen call ends, the other line comes back on screen still on hold
unless **Consult** put it there ([Coming back](#coming-back)). Twilio cannot switch
between two live calls and has one hold queue
([Known limitations](limitations.md#calls)).

## Attended transfer

The consultation is a second browser call as in [Two lines](#two-lines) and Odoo bridges
the two remote parties through the REST API on both providers. Steps, buttons and spoken
or panel notices are in
[Consulting before a transfer](user-guide.md#consulting-before-a-transfer); limits are
in [Known limitations](limitations.md#the-numbers).

### Consult

Allowed only on a connected screen call with no other line, hold-queue call or waiting
call. The panel offers consultation beside **Transfer** for the typed number (non-number
input says "Enter the number to consult.") and per runnable colleague in the transfer
list. It puts the screen call on hold by that provider's second-line mechanism — in the
call as [the other line](#the-other-line-voiceml) on VoiceML, or in the
[hold queue](#hold-queue-twilio) on Twilio — and then dials the number or
[colleague](#calls-to-a-colleague) as **Dial** does. A refused hold dials nothing.

### Transfer to the call on screen

**Transfer** in the hold banner works for any held call (not only one from **Consult**)
once the screen call is connected. The panel calls
`voiceml.call.action_browser_join(call_sid, other_sid=False, session_id=False)` with
`call_sid` the browser leg on screen and `other_sid` (VoiceML other line) or
`session_id` (Twilio hold queue) for the held call. Odoo checks both legs as for hold
and transfer, refuses joining a call to itself ("Choose the call to transfer to.") and
moves both remote parties by REST `Twiml` update into a two-party room:

```xml
<Response>
  <Dial>
    <Conference
      beep="false"
      waitUrl=""
      startConferenceOnEnter="true"
      endConferenceOnExit="true"
      maxParticipants="2"
    >odoo-(32 random hexadecimal characters)</Conference>
  </Dial>
</Response>
```

The room name is random (`odoo-` plus 32 hex digits), `maxParticipants` is 2,
`endConferenceOnExit="true"` on both legs so either hang-up ends the room for both, and
`waitUrl=""` keeps the first party in silence. Both browser legs leave.

The held party is moved first. If that REST move fails nothing changes and Odoo raises
"The provider refused the request: …". If the caller then cannot follow, Odoo logs "The
caller of browser call _id_ was not transferred", `action_browser_join` returns `False`
(leaving the caller on hold), Odoo speaks a failure notice to and hangs up the consulted
party, and the panel returns the caller off hold when the consultation ends. After a
successful transfer to a colleague's browser phone, that colleague's panel controls the
transferred caller's hold and transfer.

### Coming back

A hold placed by **Consult** is released automatically when the consultation ends
without transfer (either hang-up, no answer or failed dial); any other hold is not,
unless a transfer to it failed:

| Provider | The caller                                                                                                      |
| -------- | --------------------------------------------------------------------------------------------------------------- |
| VoiceML  | The other line returns on screen and is resumed in the call                                                     |
| Twilio   | New browser call via `action_browser_resume(session_id)`; on failure shows the guide's manual-**Resume** notice |

### The call log and recording

Transfer fields and the chatter note on the original caller's call log entry are the
same as for a [blind transfer](#blind-transfer). The consultation itself is logged as an
ordinary outbound or internal browser call.

When the held call's number has **Record User Calls** on, the room is recorded from the
start (`record="record-from-start"`) with recording callback
`/voiceml/webhook/phone/joined/<id>`, saved as **Recording After Transfer**. Otherwise
the room is unrecorded and a [browser recording](#recording) ends with its browser leg
([Known limitations](limitations.md#calls)).

On Twilio, moving a caller out of the hold queue makes the provider request the
`<Enqueue>` action URL with `QueueResult` `redirected` or `redirected-from-bridged`
(also on a blind transfer of a held call). Odoo answers an empty `<Response/>` and
leaves the row's state alone, since it may be on hold or parked again by then; Twilio
documents the request, not its handling of the answer for a redirected call.

## Call parking

Odoo moves the other party's leg into a company queue slot through the REST API on both
providers, and a pick-up bridges it to the taker's browser like a hold-queue
[resume](#hold-queue-twilio). How to park and pick up, and the notices and chatter
texts, are in [Parking a call](user-guide.md#parking-a-call); numeric limits are in
[Known limitations](limitations.md#the-numbers).

### The slots

**Call Parking** sets 0 to 20 slots (six by default;
[Configuration](configuration.md#call-parking)); 0 disables parking (no **Park** button
or **Parked** tab). Slots are numbered from 1, each a provider queue named
`odoo_<first 16 hex of sha256(database.uuid)>_<company id>_park_<slot>` (unique per
database and company), with a unique index on company and slot holding one call.

`res.users.voiceml_phone_parked()` answers the current company's slots to VoiceML users
only (`[]` otherwise): `{slot, remote: false}` when free, or
`{slot, remote, name, since, parked_by, mine}` when occupied (`name` only when the user
may read that contact). Panels read slots when **Parked** opens, on **Park**, after a
refused park or pick-up and on `voiceml_phone/parked`, a payload-free bus notification
sent to all internal VoiceML users of the company on every park, pick-up or slot exit.

### Parking a call

Only the call on screen can be parked, not the other line or hold-queue call.
`voiceml.call.action_browser_park(call_sid, slot)` checks the user's own live browser
leg as for hold and transfer and refuses a slot outside 1 to the company's count ("There
is no such parking slot.") or an occupied one. Odoo writes the parking note (slot,
parking user, time) before moving the remote party by REST `Twiml` update:

```xml
<Response>
  <Enqueue
    waitUrl="/voiceml/webhook/phone/park/<id>"
    action="/voiceml/webhook/phone/unparked/<id>"
  >odoo_(namespace)_(company id)_park_(slot)</Enqueue>
</Response>
```

The wait URL serves the hold prompt with 20-second pauses. The browser leg ends (hung up
by the panel after five seconds if needed) and the contact's chatter records the park.
Two simultaneous parks of one slot are decided by the unique index: the loser is refused
as slot-taken and its leg is never moved.

### Picking up a parked call

With no call on screen, **Pick up** calls `voiceml.call.action_browser_pick_up(slot)`
and dials a browser call with its `{ticket, remote}`'s single-use ticket, as a resume
does. The TwiML App answers
`<Dial action="/voiceml/webhook/phone/dial"><Queue>odoo_…_park_<slot></Queue></Dial>`.

- **Race.** `action_browser_pick_up` locks the parked row and gives the ticket to that
  user; for the ticket's life (two minutes) anyone else is refused. The parker gets no
  priority. A free or expired slot refuses with nobody-parked (strings in the guide).
- **Ownership.** The call log's `user_id` becomes the taker, so their controls and call
  visibility apply; chatter notes the pick-up except when the parker took it back. Under
  **Always** the pick-up `<Dial>` records from the answer.

### A parked call nobody picks up

After three minutes the wait URL answers `<Leave/>` and
`/voiceml/webhook/phone/unparked/<id>` rings the user who parked the call as any
[call to a user](#calls-to-a-user) (screening, ring timeout, Do Not Disturb and
voicemail included), freeing the slot.

- **Hang-up while parked** frees the slot (leg status or queue action).
- **Missing callbacks.** When the provider requests neither the wait URL nor the action
  after the timeout, the next slot read frees the slot two minutes after the timeout.
- **The wait URL** answers `<Leave/>` for any leg but the parked party's and for an
  ended call; because Odoo writes the parking row just before the REST move, a party
  queued for under 30 seconds is still told to hold.
- **The queue action** answers `<Hangup/>` for a bridged (picked-up) party and for any
  other leg.

Sources: TwiML [`<Enqueue>`](https://www.twilio.com/docs/voice/twiml/enqueue) (wait URL,
`QueueTime`, action and `QueueResult`) and
[`<Queue>`](https://www.twilio.com/docs/voice/twiml/queue).

## Messages

Texts go through the provider's messaging REST API and the connector's SMS webhook like
every company SMS (see [SMS](sms.md)); the panel adds no messaging transport. Using
conversations, replies, pictures and in-call chat is in
[Texting from the browser phone](user-guide.md#texting-from-the-browser-phone) and
[Messages during a call with a colleague](user-guide.md#messages-during-a-call-with-a-colleague);
limits are in [Known limitations](limitations.md#sms).

### Which texts are shown

Conversations are SMS-type `mail.message` records tagged with `voiceml_sms_number`
(tagging rules, composer/Send SMS sharing and the 19.0.2.8.0 backfill are in
[SMS](sms.md#conversations-on-the-browser-phone)). The panel scans the latest
`THREAD_SCAN` (500) such messages, newest first, visible to the user under Odoo's access
rights on messages and records of the current company or no company. All thread and text
methods answer only VoiceML users.

### Conversations

`res.users.voiceml_phone_threads()` answers at most `MAX_THREADS` (30) conversations,
newest first, each `{number, name, partner_id, last, date, inbound, unread}`. `name` and
`partner_id` come from the single readable contact (current company or none) whose
`phone_sanitized` equals `number`, else `name` is the number and `partner_id` false.
`last` is the latest text as plain text cut to 120 characters; `unread` counts received
texts newer than the user's last read mark. Read on each tab open (failure shows "Could
not load the texts.").

### A conversation

`res.users.voiceml_phone_thread(number)` normalises `number` to E.164 from the company's
country ("… is not a valid phone number." otherwise) and answers
`{number, name, partner_id, messages}`: the latest `MAX_THREAD_MESSAGES` (50) texts,
oldest first, each `{id, body, date, inbound, author, record, attachments}` with
plain-text `body` and only attachments the user may read. Opening marks the thread read
up to its latest text for this user and company only in `voiceml.sms.read` (see
[Data model](data-model.md#voicemlsmsread-read-marks-of-conversations)), leaving
colleagues' unread counts unchanged. Entry points and header buttons are in the guide.

### Sending a text

`res.users.voiceml_phone_text(number, body, attachments=None)` trims `body` to at most
`MAX_SMS_BODY` (1,600) characters and raises `UserError` on empty text without
attachments ("Write the text first."), longer text ("A text has at most 1600
characters.") or attachments without **Send SMS via VoiceML** ("Attachments require
VoiceML SMS for this company."). It posts an SMS **with the user's own rights** on the
target record chosen by the guide/SMS chain — latest readable SMS-capable record of the
thread, else the one matching contact, else a new contact named after the number
([SMS](sms.md#conversations-on-the-browser-phone)) — so users lacking post or create
rights are refused. It leaves as a normal company SMS (Default SMS Number via REST with
delivery receipts when **Send SMS via VoiceML** is on, no **Send From**;
[Sending](sms.md#sending)), marks the thread read and returns the updated thread.

### A new text

On a received text the SMS webhook sends bus notification `voiceml_phone/sms` with **no
payload** to every internal VoiceML user of the company. Each panel re-reads the open
thread (marking it read) or list when Messages is on screen in an open panel, and in
every case re-reads `res.users.voiceml_phone_unread()` (sum of `unread`) and shows "New
text." only when that sum rose. A text the user may not read changes no count and shows
nothing ([Security model](security.md#the-browser-phone)).

### During a call

Beside a running call an open thread has no **Call this number** button. Toggling
**Messages**, **Text the caller** and keeping an open thread after hang-up are in
[the guide](user-guide.md#texting-from-the-browser-phone).

### In-call messages and pictures

**Colleague call messages.** Sent via the SDK's `call.sendMessage()`, posted by the
provider to `/voiceml/webhook/phone/message/<id>` and delivered by Odoo to the other
browser leg as `UserDefinedMessages`; they belong to that call only and are never stored
by Odoo. On a leg's first send the panel calls
`voiceml.call.action_browser_messages(call_sid)` so the provider reports its messages.
**Sent** means the provider accepted it, not that the colleague read it; **Not sent**
marks an SDK, Odoo or provider failure. At most 1,000 characters as plain text. Absent
when the colleague answered on a phone ("Your colleague is on their phone: it shows no
messages.") and on calls with numbers, conferences and practice.

**Pictures and attachments.** Received files are native attachments
([What is posted](sms.md#what-is-posted)): images inline and other allowed formats as
download links, included in `attachments` only when both the attachment and its target
record are readable by the user, otherwise links. Outgoing `attachments` on
`voiceml_phone_text` use base64 payloads, a passive MIME allowlist, count/size
pre-checks and immutable snapshots queued for delivery after commit, all in
[Picture messages (MMS)](sms.md#picture-messages-mms). The panel renders an optimistic
bubble before queue delivery, requires an MMS-capable sending number (never falling back
to text-only) and uploads nothing in practice.

## Number card

The number card reads and writes Odoo records only, identically on both providers.
Buttons, layout, opening points and the logging form are in
[The number card](user-guide.md#the-number-card); bounds are in
[Known limitations](limitations.md#the-numbers).

### Opening it

The card overlays the panel's pages whenever the phone is ready, including during a
call; opening another number replaces it and the cross closes it. It re-reads when a
dialog it opened closes, not when a record is saved in Odoo's main view.

### What it shows

`res.users.voiceml_phone_card(number)` normalises `number` to E.164 (invalid numbers
raise a number-invalid error) and answers `False` to non-VoiceML users or
`{number, partner_id, name, email, shared, history, related}` (a failed read shows
"Could not load the number card."). It searches `res.partner` for `phone_sanitized`
equal to `number` with `company_id` in `(False, company.id)` (`limit: 2`, user rights):
one match sets `partner_id`, `name` and `email`; several set `shared` true and leave
them empty, so the card names nobody and hides **Create contact** and **Log a call**.
**Call** is omitted while a call is on screen; **Text** opens the thread on Messages or
beside the call.

`history` runs ordinary `search` on `voiceml.call` under record rules for the current
company and `from_number` or `to_number` equal to `number` (so an administrator reads
all company calls with it here, unlike Recent's own-calls scope), limited to
`CARD_HISTORY` (12), each `_voiceml_recent_line(user)` plus `"kind": "call"`. It merges
those with up to 12 texts `{kind: "text", id, date, direction, text}`
(`html2plaintext(body)[:120]`), sorts by `date` descending and keeps the first 12.

### Related records

`related` covers the six `CARD_MODELS` in order: `crm.lead`, `sale.order`,
`purchase.order`, `helpdesk.ticket`, `project.task` and `repair.order`, all keyed by
`partner_id`. A model is included only if installed and readable (`has_access("read")`
and field present). Each item is
`{model, label, count, ids, domain, field, can_create}`:

- `domain` is `(field, "child_of", partner.commercial_partner_id.id)` for a unique
  contact (so a company's card counts its people's records too); `crm.lead` ORs
  `phone_sanitized` equal to the number. Without a unique contact only `crm.lead` with
  that `phone_sanitized` is counted and other models are omitted.
- `count` uses `search_count` with the user's record rules; `ids` is
  `search(domain, limit=2).ids` (`[]` at zero), driving form-vs-list opening;
  `can_create` is `bool(partner) and Model.has_access("create")`, opening a create
  dialog defaulting `partner_id` to the contact.

### Logging a call by hand

`res.users.voiceml_phone_log_call(number, direction, result, minutes=0, note="")`
validates and posts with the user's own rights:

- Non-VoiceML users: "Only VoiceML users can log calls." `number` is normalised with
  `_voiceml_destination`.
- `direction` in `("inbound", "outbound")` and `result` in `LOGGED_RESULTS`
  (`"answered"`, `"no_answer"`, `"busy"`, `"voicemail"`), else "Choose the direction and
  the result." `minutes` an `int` (not `bool`) from 0 to `MAX_LOGGED_MINUTES` (600),
  else "A call lasts 0 to 600 minutes.". `note` stripped and cut to `MAX_NOTE` (2,000).
- More than one matching contact (`phone_sanitized`, company or none): "Several contacts
  have this number: log the call on the contact." None creates a `res.partner` with
  `name` and `phone` set to the number.

It posts an escaped internal note (`mail.mt_note` subtype, `Markup` escaping):
"_Incoming/Outgoing_ call with _number_ logged by _user_: _result_, _minutes_ min." plus
`note` in a second `<p>`, and returns `partner.id`. It makes **no** `voiceml.call`
entry, so it never appears in Recent, card `history` or **VoiceML › Calls**.

## Call activities

The **Activities** tab works on Odoo activities on both providers. How to filter, call,
reschedule and complete them is in [Call activities](user-guide.md#call-activities);
limits in [Known limitations](limitations.md#the-numbers).

### Which activities are listed

`res.users.voiceml_phone_activities()` searches `mail.activity` for `user_id` equal to
the user and `activity_type_id.category` equal to `"phonecall"`, ordered by
`date_deadline, id` and limited to `MAX_ACTIVITIES` (50); non-VoiceML users get `[]`.
Each item is `{id, summary, note, date, state, res_model, res_id, res_name, number}`:
`summary` defaults to the activity type's name, `note` is plain text cut to 200
characters, `date` is `date_deadline` as an ISO date string and `state` is Odoo's
`overdue`/`today`/`planned`. `number` is `_voiceml_activity_number(record)` of the
target record, set to `""` if the record is missing or its read raises `AccessError`
(which disables **Call**). The list is re-read on tab open and after a reschedule or
done, and the tab is hidden during a call.

### Calling from an activity

`_voiceml_activity_number` takes the first non-empty of the record's `phone_sanitized`,
`mobile` or `phone` that formats (via `_phone_format` where the model has it) to an
E.164 number, else `partner_id.phone_sanitized`. An activity on a `crm.lead` passes
`lead_id`, so the call logs on the lead like its own **Call** button.

### Rescheduling

`voiceml_phone_activity_reschedule(activity_id, date)` sets `date_deadline` to
`fields.Date.to_date(date)` and returns `True`; an unreadable date raises
`UserError("Choose the new date.")`.

### Marking it done

`voiceml_phone_activity_done(activity_id, result="", add_summary=False, follow_up=False)`
returns `True` and finishes via `activity.action_feedback` (as chatter **Mark Done**,
archiving the activity and posting the feedback):

- `feedback` is `result.strip()[:MAX_NOTE]` (2,000 characters). With `add_summary`, if a
  readable `voiceml.call` in the current company has `summary` set and `from_number` or
  `to_number` equal to `_voiceml_activity_number(record)` (newest first, `limit=1`), its
  `summary` is appended after a blank line.
- With `follow_up` it schedules a `"mail.mail_activity_data_todo"` on the same record
  for the current user due `context_today` + one day, summarised "Follow up on the
  call".

Both methods call `_voiceml_call_activity(activity_id)` first, which raises
`AccessError` for non-VoiceML users ("Only VoiceML users have call activities.") and for
an id that does not exist, is assigned to another user or is not of category
`"phonecall"` ("This is not one of your call activities.").

## Practice mode

Practice replaces the panel's `Device` with a simulated one, on both providers and with
no provider account, token or setup. Every VoiceML user gets `practice: true` in
registration, even in a company without a browser phone. How to practise and what the
user sees are in [Practising](user-guide.md#practising).

### Starting and leaving

Starting releases the real `Device` (so calls to the user stop ringing this browser) and
registers the `practice` entry of the SDK registry
(`static/src/webphone/practice.esm.js`): it loads no provider SDK bundle, uses no
Odoo-signed token and opens no microphone. Leaving releases the simulated device and
re-registers the real phone with a fresh registration, as **Reconnect** does (or shows
not-set-up again).

- Switching either way is refused while a call is on screen, waiting or on hold ("Finish
  the current call before switching."). State is kept in page memory only; a reload
  starts with the real phone.
- Practice runs only in the [tab holding the phone](#several-tabs): no other tab has a
  practice button, while sharing is active no tab of this browser rings for calls to the
  user, and **Use this tab** takeover ends practice (refused during a practice call).
  How other tabs display practice is in [Several tabs](#a-following-tab).

### Calls in practice

Simulated calls run entirely in the page; no provider or ticket RPC is involved:

- **Outgoing calls** never call `action_browser_call`, so they create no
  `voiceml.phone.call` row, no `voiceml.call` and no chatter note and never enter
  **Recent** or **VoiceML › Calls**. Numbers are still formatted to E.164 first; a
  simulated call rings after a moment and auto-answers about two seconds in. A practice
  call to a colleague shows "A colleague" on the caller card. A **Call** button on a
  phone field in _another_ tab places a real click-to-call callback.
- **Simulated incoming call** rings `+15005550006` (the platform's test number), to
  answer or reject, or as a [call waiting](#a-call-waiting) during a call.
- **Controls that work:** mute, tones and in-call hold (VoiceML-style `call.hold()`
  behaviour on both providers), plus [Hold and answer](#hold-and-answer),
  [Hold and dial](#hold-and-dial-voiceml), switching, [Consult](#consult) and
  [coming back](#coming-back). Tones display under the caller card without sound
  reaching anyone.
- **Simulated hand-offs:** transfer reports "Practice: the call would be transferred
  now." and ends the practice call; the attended join reports "Practice: the two calls
  would be joined now." and ends both practice calls. Parking, recording and calls from
  the user's phone are off (no **Parked** tab, **Park** or **Record**), and **Start a
  conference** is disabled.
- **Real data, except texts.** The caller card, conversations, number card and
  activities still read and write real records under the user's rights (activity
  completion, rescheduling, manual call logging and Do Not Disturb all persist), and
  favourites are real. Only sending a text is held back ("Practice: the text would be
  sent now.").

## Mini phone

The mini phone shows the screen call while the main panel is closed, on both providers
and in practice. How to open, use and close it is in
[The mini phone](user-guide.md#the-mini-phone).

### Where it shows

- **Own window.** Where `documentPictureInPicture` exists (secure context) the click
  handler calls `documentPictureInPicture.requestWindow` (280 × 160 px) synchronously on
  user activation. It copies style sheets in (`cssRules` where readable, a `<link>` to
  `href` where cross-origin rules are blocked) and moves the mini phone element into
  that window.
- **In the page.** Without the API, or if the window request fails, it renders fixed
  bottom-right of the Odoo page (`16rem` wide, above page content).

### What it shows

Binds the same session state as the panel: caller label from the
[caller card](#the-caller-card), duration, hold flag, Mute/Hold/Keypad
(`call.sendDigits` tones)/Back/Hang up and the waiting-call controls
([A call waiting](#a-call-waiting)). A Twilio **Hold** enqueues the party and ends the
browser leg, which closes the mini phone and reopens the panel. Transfer, consult, park,
record and messages are panel-only ([Known limitations](limitations.md#the-numbers)).

### Closing it

- **Back to the panel**, the phone icon or `pagehide` on the PiP window (closing the
  floating window) reopens the panel with the call up. Panel and mini phone are never
  open together; closing the mini phone never ends the call.
- When the screen call ends, the mini phone and window close; the panel opens only if an
  other line, hold-queue call or waiting call remains.
- The PiP window belongs to the Odoo tab: closing or reloading the tab closes it and
  ends the browser call (`closeProtection` prompts first).

### The keyboard

In-page mini phone keys use the page's `keydown` tone handler ([Tones](#tones)). Keys
pressed inside a PiP window fire on its own `document`, never on Odoo's `browser`, so
only the mini phone's buttons and keypad send tones there.

## Several tabs

One tab of a browser holds the SDK `Device` and audio (microphone, outputs, ringtone,
audio checks and desktop alerts); the others mirror its call and send commands to it.
Both providers work the same. Button layouts and what users see in each tab are in
[Several tabs](user-guide.md#several-tabs); caveats in
[Known limitations](limitations.md#calls).

### Which tab holds the phone

`PhoneTabs` (`static/src/webphone/tabs.esm.js`) coordinates tabs of one browser profile
and Odoo origin via a Web Lock and `BroadcastChannel` both named
`voiceml.phone:<user id>`. Other browsers or machines elect separately.

- **Election.** `start()` requests the lock with `{ifAvailable: true}`: if free it
  becomes leader (`onLeader` registers the `Device`); else `onFollower` runs and
  `wait()` queues `navigator.locks.request` behind an `AbortController`. A leader keeps
  the lock with an unresolved promise until `stop()` or steal. Closing or reloading the
  leader releases it and the next queued tab takes over (the closed tab's browser call
  ends, behind `closeProtection`).
- **Demotion and takeover.** `followPhone()` releases this tab's `Device`, clears
  conference state and `practice` (losing leadership ends practice), sets
  `status: "elsewhere"`, posts `{type: "hello"}` and refreshes unread counts; it never
  calls `voiceml_phone_registration()` and holds no token
  ([Security model](security.md#the-browser-phone)). `takeOver()` (**Use this tab**)
  aborts its queued `wait()` and requests `{steal: true}`; the old leader's lock
  callback aborts and re-queues as a follower. Between calls only: refused when
  `phoneBusy` ("Finish the current call before switching.").
- **Unsupported browser.** Without `BroadcastChannel` or `navigator.locks.request`
  (`PhoneTabs.supported()` false) no channel opens and every tab becomes leader and
  registers its own `Device`.
- **Acknowledged `ask`.** Only phone-field **Call** buttons use
  `ask("dial", {number, leadId})` (call-control buttons use unacknowledged `command`
  messages). Every message carries `from` (per-tab random id). With no known leader
  (`this.phone`, learned from `state.from`) `ask` resolves `false` immediately.
  Otherwise it posts `{type: "ask", id, to, name: "dial", args, until}` with
  `until = now + ASK_WAIT` (`ASK_WAIT = 3000` ms, shared clock) and settles on the first
  of an `answer` or a 4 s timer (`ASK_WAIT + ANSWER_GRACE`, grace 1000 ms) with `false`.
  The leader runs `onAsk` and posts `{type: "answer", id, accepted}` only if
  `this.leader`, `to` matches its `id` and `Date.now() <= until`. A deadline checked
  before execution means a request unanswered at 4 s was never run, so the callback
  fallback cannot dial twice.

### Taking a call to another tab

Offered on followers when the leader's broadcast `canHandOver` holds: `canControl`
(`phase === "active"` with `callSid`, not `pending`, `reconnecting`, `conferencePending`
or `conference`) and no `otherLine`, `waiting`, `dialing`, `held` or `practice`.
Walkthrough in [Several tabs](user-guide.md#several-tabs).

1. Follower posts `{type: "handoff", id, idle: false}` and arms `handoffTimer`
   (`HANDOFF_WAIT = 15000` ms). Leader re-checks `canHandOver` (refusing immediately if
   a handoff is already running, so simultaneous tabs cannot both win) and calls
   `voiceml.call.action_browser_hold(call_sid)` — even on VoiceML, moving the party to
   the [hold queue](#hold-queue-twilio) — then disconnects its browser `Call` and posts
   `{type: "handoff-ready", id, muted, onHold, held}`. A failed hold posts
   `handoff-refused` with `reason` and leaves the call untouched.
2. The follower matching `id` stores `{held, muted, onHold}` and calls `tabs.takeOver()`
   to steal the lock and register its `Device`.
3. On becoming leader `finishHandoff()` calls `resume()` (`action_browser_resume`
   ticket, new browser leg to the queue) and on `accept`, before audio is heard,
   restores `muted` and (for a held call) re-applies hold.

The remote leg, `voiceml.call` and its rights survive; only the browser leg is new, so
the panel timer restarts and user-started [recording](#recording) ends with the old leg.
Refusal, 15 s timeout or failed resume leaves the party held or in place with the
guide's warning and manual **Resume**.

SDK `handoffCall()` and `connectToken` are not used: the platform ends the first browser
leg and runs the TwiML App for the new one, so no reconnect credential is read, stored
or sent between tabs (see
[Development](development.md#sdk-features-the-panel-does-not-use)).

### A following tab

The leader's `tellTabs()` posts `{type: "state", state, from}` on watched changes, with
`JSON.parse(JSON.stringify(...))` copies of nested values. `state` keys: `status`,
`phase`, `remote`, `callerName`, `elapsed`, `muted`, `onHold`, `reconnecting`, `busy`,
`canHandOver`, `canControl`, `secondLineDisabled`, `practice`, `callsFromPhone`,
`otherLine`, `waiting`, `held`, `conference`, `conferenceHost`, `conferencePending`. A
new follower posts `{type: "hello"}` on `followPhone()` and the leader answers at once
with `tellTabs()`.

A follower stores `state` in `state.away` and sets `state.open = true` only on
transition into ringing (`phase === "incoming"` or `waiting` when not already ringing).
Its systray shows the bell while ringing/waiting, and neither duration nor **Hang up**.
It renders no header buttons or panel tabs; its hold-queue buttons, practice notice and
layout are in [the guide](user-guide.md#several-tabs).

- **Commands.** Buttons post `{type: "command", name, from}`. The leader's `runCommand`
  executes `answer`, `reject`, `hangup`, `toggleMute`, `toggleHold`, `switchLines`,
  `holdAndAnswer`, `declineWaiting`, `resume` (hold queue) and `hangupHeld` on its own
  calls (others ignored); audio stays in the leader, so tones, transfer, consult, park,
  record, Hold and dial and mini phone stay there too.
- **Call button on phone fields.** Follower checks `canDialForTab(state.away)`
  (`status === "registered"`, `!busy`, `!practice`, `!callsFromPhone`), normalises via
  `res.users.voiceml_dial_number` and awaits `ask("dial", {number, leadId})`;
  `dialForTab` re-checks `canDialForTab` on the leader and dials. Any failed check,
  normalisation failure, refusal or timeout places the follower's own callback.
- **Texts.** `voiceml_phone/sms` reaches every tab and followers read unread counts on
  `followPhone()`. Since followers never read registration, the hold-queue pause icon
  appears on their systray from the next `voiceml_phone/held` change on.

## Conferencing

A normal active browser call becomes a controlled conference on both providers: the
provider owns the room and legs; Odoo keeps host, invitations and participant labels
(models in
[Data model](data-model.md#voicemlphoneconference-browser-phone-conferences)). How to
host or join is in [Conferencing](user-guide.md#conferencing), rights in
[Security model](security.md#the-browser-phone), callback fields in
[Browser phone routes](webhooks.md#browser-phone-routes), and bounds in
[Known limitations](limitations.md#the-numbers).

### Starting and joining

Offered during an active call with no other line, hold-queue call or waiting call and
outside practice. Odoo moves the other party into a random-named room by REST call
update (`beep="false"`, `waitUrl=""` for silence while waiting,
`startConferenceOnEnter="true"`). The first party's document carries the signed
conference callback and `maxParticipants="10"`.

The old browser leg ends and the host joins the same room with a new single-use ticket,
as for resume and pick-up. The host's leg has `endConferenceOnExit="true"` and a guest's
`false`: the host leaving ends the room for everyone, a guest leaving only their own
leg. An explicit hang-up while the start request is still pending cancels the rejoin and
ends a room already created on the server; the expected disconnect from the redirect is
not a cancellation.

If the replacement browser leg fails to connect, the panel keeps the room snapshot and
offers refresh and leave; participant changes need that live host leg. A one-minute
scheduled check ends a room whose host never confirmed a join after five minutes, and
provider events clean up established rooms.

### Participants and invitations

The room snapshot lists live participants (name or number, state, mute, hold); finished
participants leave it. Only the host can remove a participant other than itself (ringing
or joined), refresh the room or leave (ending it for everyone). Ordinary hold, transfer,
parking, second-line and recording controls are neither shown for a conference leg nor
accepted by the server.

Numbers are formatted to E.164 before invite and colleagues chosen with the same
availability check as transfer. Phone numbers and colleagues' phones are called via the
provider's Create Participant REST resource with the company's caller ID and logged as
outbound calls. A colleague with a browser phone gets an invitation
(`voiceml_phone/conference` on the bus, plus registration `conference_invite` and the
panel) carrying only conference id and host name and expiring with the two-minute ticket
life, never an unauthenticated `<Client>` call to the TwiML App. **Accept** redeems the
single-use ticket to join as guest; decline, expiry or removal ends the invite and frees
its place. Pending invitees get no participant snapshot; joined guests get authorised
read-only snapshots and their **Hang up** leaves only their leg.

### Events, recording and tabs

Signed `/voiceml/webhook/phone/conference/<id>` callbacks carry `ConferenceSid`,
`FriendlyName`, `CallSid` and `ParticipantLabel`. Start/end and join/leave/mute/hold
update room and participants; call-status events update call logs. Host leave or
conference end marks the room and all browser rows done; guest leave closes only that
guest's row. Terminal provider statuses release capacity, and ignored invitations expire
even if never opened.

When the host's number has **Record User Calls** on or under **Always**, the room is
recorded from the start; `/voiceml/webhook/phone/conference-recording/<id>` stores it as
the host call's **Conference Recording** (separate from **Recording After Transfer**)
and schedules download. A following tab shows the conference and can hang up there;
participant controls, keypad and audio stay in the phone tab and the mini phone keeps
ordinary call controls.

## Inbound queues

A number can route to a company queue instead of a user, ring group, menu, app or agent.
Administration under **VoiceML › Configuration › Queues** (VoiceML administrators,
[Configuration](configuration.md#inbound-queues)) sets agents, max callers, wait
timeout, an optional **Fallback User** and active flag; the provider queue is found or
created on first use and `MaxSize` converges on the next enqueue. Bounds are in
[Known limitations](limitations.md#the-numbers), agent usage in
[Inbound queues](user-guide.md#inbound-queues), rights in
[Security model](security.md#the-browser-phone) and routes/parameters in
[Browser phone routes](webhooks.md#browser-phone-routes).

### Waiting, full queues and fallback

Inbound calls are logged and given `<Enqueue>` with signed wait
(`/voiceml/webhook/queue/wait/<id>`) and action URLs. The wait URL answers "Please
hold." and, when reported, position; hang-up marks abandoned. At timeout it answers
`<Leave>` and the action route takes fallback. A one-minute cron also dequeues callers
whose timeout action was lost via a signed `/voiceml/webhook/queue/fallback/<id>` URL
rather than only updating Odoo rows.

Provider `CurrentSize` and Odoo's waiting entries both enforce `MaxSize` (a full queue
does not enqueue). Full, inactive or unreachable-agent queues and provider errors take
fallback: the **Fallback User** rung as a [call to them](#calls-to-a-user) with the
called number's schedule, screening, Do Not Disturb and voicemail, or with none a fixed
no-agent message and hang-up. A fallback user's answered browser leg keeps normal
controls and is not linked as a queue-agent row.

### Agent pickup

Agents read their queues' waiting callers via `res.users.voiceml_phone_queues()` and
`voiceml_phone/queue` bus notices. An agent needs a browser or callable preferred
extension (a phone alone does not qualify). **Pick up** runs in two RPCs so no row lock
is held while the provider fetches documents:

1. `voiceml.call.action_browser_queue_pick_up(entry_id)` claims the entry under a row
   lock (first agent wins; others refused while `ringing`; same agent may retry).
2. `voiceml.call.action_browser_queue_dequeue(entry_id)` then calls the provider's
   call-specific `dequeue_member` with a signed `/voiceml/webhook/queue/agent/<id>` URL
   after commit, holding no row lock. There is no pickup ticket.

That URL returns `<Dial><Client>` for the selected agent's browser identity plus `<Sip>`
for a preferred extension (`<Sip>` alone for extension-only agents). These call-specific
URLs dial that agent for that caller only, so picking up a second caller cannot bridge
the agent to the first. The entry turns `ringing` and answer via SDK incoming event or
SIP answer plus an authoritative answered webhook links the agent row and assigns the
call log even with recording off.

- A member 404 on dequeue is an idempotent retry only when the stored agent document
  proves the provider already fetched that URL; an unexplained 404 stays an error
  keeping the fallback. Failed dequeue leaves `ringing` for same-agent retry.
- Local expiry applies to waiting callers; once the agent document exists, the provider
  `<Dial>` timeout owns answer/no-answer. Late wait polls hold rather than tearing down
  a call being established.
- Controls link the queue row after the provider operation succeeds; transfer, attended
  join and hangup finish it after redirect. Intentional hold, park and conference
  redirects keep control sessions; ending the agent row finishes it. Contention is
  retried, not decided on stale state.
- Signed `/voiceml/webhook/queue/answered/<id>` and
  `/voiceml/webhook/queue/agent-left/<id>` callbacks handle `DialCallStatus` and
  `DialBridged`, no-answer fallback and preserving hold/park/conference redirects.
  Initial and fallback webhooks replay exact stored TwiML, so retries never duplicate
  entries, fallback rings or call-log writes. Practice cannot pick up queue calls and
  following tabs leave Queues and audio in the phone tab.

## Recording

**Record Browser Calls** ([Configuration](configuration.md#recording)) sets **Off**
(`off`), **User's Choice** (`choice`) or **Always** (`always`); registration's
`recording` key tells the panel which. Policy, buttons and user flow are in
[During a call](user-guide.md#during-a-call), rows and fields in
[`voiceml.call.recording`](data-model.md#voicemlcallrecording-browser-recordings),
callback parameters in [Browser phone routes](webhooks.md#browser-phone-routes) and
limits in [Known limitations](limitations.md#calls). Both providers work the same.

**User's Choice.** Odoo records the user's browser leg via REST
`POST /Calls/<browser leg>/Recordings.json` with `RecordingChannels=dual` and status
callback `/voiceml/webhook/phone/recording/<id>`, stopping with
`POST .../Recordings/<RE…>.json` `Status=stopped`. With **Tone When Recording Starts**
on and provider profile `recording_beep` true (VoiceML yes, Twilio no) it sends
`PlayBeep=true`. There is no pause: stopping and starting makes a new recording.

**Always.** Outbound browser calls (numbers and colleagues) record from their `<Dial>`
with `record="record-from-answer"` and that callback. Browser-answered calls start
recording on the browser leg when the panel reports the answer and asks Odoo for
recording state — after provider answer, and not at all if Odoo is unreachable from the
panel then. Neither can be stopped by the user.

**RPCs and rights.** `voiceml.call.action_browser_recording(call_sid)` (asked on answer)
and `action_browser_record(call_sid, start)` return
`{policy, recording, automatic, can_record}` and act only on the user's own live call
with the hold and transfer checks. A company-recorded call (`Record User Calls` or
**Always**) refuses start/stop ("This call is recorded by the company: it cannot be
stopped."), users stop only their own recordings, and **Off** refuses ("This company
does not record browser calls.").

**Rows and download.** Every start makes a `voiceml.call.recording` with its SID,
recorded leg, starter, policy flag and provider status and duration, listed under
**Browser Recordings** on the call. The scheduled job "download recordings and
voicemail" downloads completed rows into call attachment
`recording-<Call SID>-<Recording SID>.wav` with the usual audio size limit and retries,
separate from **Recording** (Record User Calls), **Recording After Transfer** and
**Conference Recording**.

## Webhooks

Every route, its parameters and what it answers are in [Webhooks](webhooks.md):
[Routes at a glance](webhooks.md#routes-at-a-glance) for the whole set, and
[Browser phone routes](webhooks.md#browser-phone-routes) for the panel's own. All of
them follow [the common rules](webhooks.md#common-behaviour): `POST` only, the signature
checked first, an empty `403` on any doubt.

## Security

The signing key, the token and its claims, the tickets, the rights behind the panel's
RPCs and callbacks, and the conference, notification, practice, mini-phone and multi-tab
rules are in [Security model](security.md#the-browser-phone). `action_browser_call`'s
checks are listed under [`voiceml.call`](data-model.md#voicemlcall-the-call-log), and
the Recent list's checks are under [Recent calls](#recent-calls). The browser is never
sent the signing secret or a SIP password.

## Network

VoiceML hosts no TURN relay. A browser on VoiceML needs:

- WSS to the SDK's signalling edge. The token names the account; the platform takes the
  device to the account's first SIP domain with registration enabled, where `client:`
  calls are sent, and the SDK connects to `wss://<domain>:8443`.
- Outbound UDP to the platform's media servers, for the audio. On a network that blocks
  UDP, calls have no audio.

**Default STUN servers.** On VoiceML, the bundled VoiceML RTC SDK (0.6.0) configures
`RTCPeerConnection` with two default STUN servers because Odoo passes no `iceServers`
override: `stun:stun.l.google.com:19302` (Google, `stun.l.google.com` UDP port `19302`)
and `stun:stun.cloudflare.com:3478` (Cloudflare, `stun.cloudflare.com` UDP port `3478`).
From the user's browser, WebRTC sends STUN binding requests over UDP to these servers to
discover its public (server-reflexive) address for NAT traversal. Those requests expose
the browser's IP address to Google and Cloudflare; STUN packets carry no call audio and
neither server relays media. Allow `stun.l.google.com:19302/udp` and
`stun.cloudflare.com:3478/udp` in egress firewall rules alongside the outbound UDP media
traffic above: blocking them can stop VoiceML browser calls from establishing media. On
Twilio, Twilio's SDK and access token supply ICE configuration instead of these
defaults.

Odoo itself needs no WebSocket port: it serves only the `https` webhooks and the panel's
RPCs. On Twilio, Twilio's SDK uses Twilio's own endpoints; see Twilio's
[network connectivity requirements](https://www.twilio.com/docs/voice/sdks/network-connectivity-requirements).

## On a Twilio company

Install [`voiceml_twilio_phone`](../voiceml_twilio_phone/README.md) beside the
connector. It contains Twilio's Voice JavaScript SDK 2.19.2, its loader, which registers
it as the browser phone's SDK for a Twilio company, and the route
`/voiceml/webhook/twilio/app`, the TwiML App's address before 19.0.2.0.0. Everything
else (the settings, the token, the tickets, the hold queue, transfer and parking, the
webhooks) is the connector's and is described above. Twilio's SDK has no hold of its
own, so a Twilio company holds calls in the [hold queue](#hold-queue-twilio). Without
the add-on a Twilio company has no browser phone: **Call** places a click-to-call by
callback, and calls to a user do not ring their browser.

The signing key is a Twilio API key (Standard or Main) of the company's Twilio account.

## Limits

Every limit, and every number, is in [Known limitations](limitations.md), which opens
with [the numbers](limitations.md#the-numbers). The sections above describe how the
phone works.

<a id="upgrading-to-190220"></a> <a id="upgrading-to-190200"></a>

## Upgrading

The upgrade notes for the browser phone, including 19.0.2.0.0 and 19.0.2.2.0, are in
[Upgrading](upgrading.md).

## Verification

The automated coverage of the behaviour described here is listed in
[Development](development.md#what-the-browser-phones-tests-cover), and the SDK appendix
and sources in [The browser phone's SDKs](development.md#the-browser-phones-sdks). Live
provider verification is complete; see [Status](limitations.md#status).

## SDK features the phone does not use

Moved to [Development](development.md#sdk-features-the-panel-does-not-use).

## Sources

Moved to [Development](development.md#sources).
