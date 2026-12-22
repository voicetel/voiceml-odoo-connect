# Browser phone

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

**Settings › VoiceML › Browser Phone** (system administrators, per company, both
providers):

1. Switch on **Browser Phone**.
2. Enter a **Signing Key SID** (`SK` and 32 hexadecimal digits) and its **Signing Key
   Secret**: a signing key (an API key resource) of the company's account. It is not the
   account API key Odoo uses for REST calls and webhook signatures. The secret is
   readable by system administrators only.
3. Enter the **TwiML App SID** (`AP` and 32 hexadecimal digits) and press **Route
   Browser Calls to Odoo**. It sets the application's Voice URL to this Odoo's
   `/voiceml/webhook/phone/app`, and its status callback to
   `/voiceml/webhook/call-status`, both requested with `POST`. With the field empty, the
   button creates an application on the account, named "Odoo browser phone: _company_",
   and fills the field in. Odoo's base URL must be `https://`.
4. Give each user a caller ID the destination recognises: their own **Outgoing Caller
   ID**, validated and belonging to the company, or the company's default caller ID.
   Odoo checks it again on every call.

The same block holds **Record Browser Calls** and **Tone When Recording Starts** (see
[Recording](#recording)), **Video Calls Between Colleagues** (see
[Video calls](#video-calls)) and **Call Parking** (see [Call parking](#call-parking)).

On a Twilio company, install `voiceml_twilio_phone` as well; see
[On a Twilio company](#on-a-twilio-company).

**Settings › Users › VoiceML** on a user's record (a VoiceML administrator who may edit
users): select **Ring Browser Phone** for calls to the user to ring the browser. It is
specific to the company; see [Calls to a user](#calls-to-a-user).

The user needs an open Odoo tab and browser microphone permission. The phone icon
appears in the top-right corner for every VoiceML user, and shows **Ready** once the
browser is registered. With several Odoo tabs open, one of them holds the phone and the
others follow it; see [Several tabs](#several-tabs). In a company whose browser phone is
not set up, the panel says "The browser phone is not set up. Ask an administrator to
turn it on." and offers [practice](#practice-mode), which needs no setup.

## Registration

`res.users.voiceml_phone_registration()` answers the browser:

| Situation                                            | Answer                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| ---------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| The user is not an internal user with VoiceML access | `{}`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| The company's browser phone is not set up            | `{"sdk": <provider>, "practice": true}`: the phone icon, with "not set up" and [practice](#practice-mode)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| Otherwise                                            | `{"sdk", "token", "held", "recording", "video", "park_slots", "own_phone", "conference_invite", "queues", "practice"}`: the SDK to load, a token, the call in the hold queue, the company's recording policy (`off`, `choice` or `always`), whether [video calls](#video-calls) are offered, its number of [parking slots](#call-parking), whether the user has a **VoiceML Phone** (see [Calls from your phone](#calls-from-your-phone)), a pending [conference invitation](#participants-and-invitations), the user's [queues](#agent-pickup), and `true` for practice. With `favorites_from` the browser keys of favourites to move (see [Upgrading to 19.0.2.0.0](#upgrading-to-190200)), and with `dnd_until` the user's [Do Not Disturb](#do-not-disturb) while it is in force |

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

The phone icon in the systray opens the panel. It is the same on both providers.

### The header

The header shows the phone's state (**Ready**, **Connecting…**, **Offline** or **Sign-in
refused**) and five buttons, six for a user with a **VoiceML Phone**:

- **Mute the ringer** (the bell). The SDK plays no ringtone for incoming calls
  (`device.audio.incoming(false)`); the panel still opens for the call, and the systray
  icon still shows the bell.
- **Practice with a simulated phone** (the graduation cap, highlighted while it is on);
  see [Practice mode](#practice-mode).
- **Place calls from your phone** (the laptop icon, the mobile icon while it is on),
  shown only when the user has a **VoiceML Phone** in their preferences; see
  [Calls from your phone](#calls-from-your-phone).
- **Desktop alerts for incoming calls** (the screen icon); see
  [Desktop alerts](#desktop-alerts).
- **Do not disturb for an hour** (the minus-circle icon); see
  [Do Not Disturb](#do-not-disturb).
- **Audio devices and phone checks** (the sliders icon); see
  [Audio and phone checks](#audio-and-phone-checks).

The ringer, where calls are placed from and the desktop alerts are kept per user in this
browser's local storage (`voiceml.phone.preferences:<user id>`, with `ringerMuted`,
`callFrom` and `alerts`). By default the ringer is on, calls are placed from the browser
and there are no desktop alerts. Do Not Disturb is kept in Odoo, on the user.

### Do Not Disturb

The minus-circle button calls `res.users.voiceml_phone_dnd(60)`, which sets the user's
**Do Not Disturb Until** to an hour from now, or, while it is in force,
`voiceml_phone_dnd(False)`, which clears it. The method takes 1 to 1440 minutes; any
other value clears the field. While it is in force the button is red and pressed, and
the panel shows "Do not disturb: nothing rings you." The registration answer carries
`dnd_until` while it is in force, so the panel shows it again after a page reload.

The field is also on the user's form (**VoiceML** tab, for whoever may edit users) and
in the user's own preferences, where any date and time can be set. A time in the past is
not in force. While it is in force, nothing rings the user: calls to them go to their
voicemail (a closed number's business hours still come first), ring groups pass them by,
and a transfer to them, an agent's handoff to them and a colleague's call to them are
refused; their browser phone is not rung. See [Call routing](call-routing.md#to-a-user).

### Tabs

While the phone is ready and no call is on screen, the panel has five tabs, **Queues**
for an agent of an active queue of the company, and **Parked** when the company has
parking slots. During a call, and while the phone is not ready, it shows the keypad
alone; during a call the **Messages** button shows the conversations beside it. After
[Hold and dial](#hold-and-dial-voiceml) it shows the keypad tab.

| Tab        | Content                                                                                                                         |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------- |
| Keypad     | The dial field and its contact and colleague search, the keypad, **Dial**                                                       |
| Recent     | The user's latest calls; see [Recent calls](#recent-calls)                                                                      |
| Favorites  | The starred numbers and colleagues. Click one to call it, or its star to remove it                                              |
| Messages   | The user's conversations by text, with a badge counting the unread texts; see [Messages](#messages)                             |
| Activities | The user's own call activities, by due date; see [Call activities](#call-activities)                                            |
| Queues     | The waiting callers of the user's queues, with a badge counting them; see [Agent pickup](#agent-pickup)                         |
| Parked     | The company's parking slots, with a badge counting the occupied ones; see [Picking up a parked call](#picking-up-a-parked-call) |

Favourites are kept in this browser's local storage, up to 50, under a key per provider
and user (`voiceml.phone.favorites:<provider>:<user id>`). A number is starred in the
contact search or in the recent calls; a colleague in the dial field's search or in the
recent calls. A colleague is kept as the person, `user:<id>`, not as a number. When the
tab opens, the panel asks `res.users.voiceml_phone_colleagues("", ids)` for the starred
colleagues' names and statuses, and lists each with its [status](#colleagues); one who
cannot be rung, or who is no longer listed (for example after leaving the company), is
shown but cannot be called. The method answers at most 15 colleagues, by name: with more
than 15 starred colleagues, those after the 15th are shown but cannot be called.

### The dial field

The dial field ("Name or number") takes a number to dial, and searches colleagues,
unassigned extensions and contacts:

- **Letters** search colleagues, extensions and contacts by name. **Digits** search
  extension user names; with three digits or more they also search contacts' phone
  numbers (`phone_sanitized`). The panel lists, 250 ms after the last key, the matching
  [colleagues](#colleagues) and extensions first, up to 15, then up to eight contacts
  that have a phone number and that the user may read, each ordered by name. A field
  with no letter and fewer than three digits lists only matching extensions.
- **Clicking a colleague** [calls them](#calls-to-a-colleague). During a call it
  [transfers the call](#blind-transfer) to them. The button is disabled for a colleague
  who cannot be rung. An unassigned extension is called directly on VoiceML; it is not
  offered as a transfer target or a favourite.
- **Clicking a contact** dials its number. During a call it puts the number in the field
  instead, for **Transfer**.
- **The star** next to a colleague keeps the colleague in the favourites, and next to a
  contact its number; pressed again, it removes them.
- **Number card** (the address-card icon) next to a contact opens the
  [number card](#number-card) of its number.
- **Enter**, when the field holds a name or an extension number, calls the first
  colleague or extension listed who can be rung, or else dials the first contact listed;
  otherwise it dials what was typed, as **Dial** does. During a call Enter does nothing.
- **Text this number** (the speech bubble beside the field, while no call is on screen)
  puts what was typed in E.164 form from the company's country and opens the
  [conversation](#messages) with that number on the **Messages** tab. An empty field
  says "Enter the number to text."

A failed contact search shows "Could not load contacts." A failed colleague or extension
search lists no colleague or extension, and the contacts are still shown.

### Colleagues

`res.users.voiceml_phone_colleagues(query, ids=None)` answers the colleagues of the
current user: active internal users of the current company with the VoiceML User group,
other than the user, by name (`query`), or the users `ids` (the starred colleagues), at
most 15, ordered by name. Each is `{id, name, status, presence, extension, video}`;
`extension` names the preferred extension, and `video` says whether a
[video call](#video-calls) would ring their browser. Unassigned extensions are returned
separately by `voiceml.sip.credential.voiceml_phone_extensions(query)` with
`extensionId`, `key`, `username`, `domain` and `status`. The panel shows the status
beside the name:

| Status        | Label          | Meaning                                                                                           | Can be called |
| ------------- | -------------- | ------------------------------------------------------------------------------------------------- | ------------- |
| `available`   | None           | Can be rung in the company: a **VoiceML Phone**, **Ring Browser Phone**, or a preferred extension | Yes           |
| `busy`        | On a call      | Can be rung, and has a call in progress; see below                                                | Yes           |
| `dnd`         | Do not disturb | **Do Not Disturb Until** is in force; see [Do Not Disturb](#do-not-disturb)                       | No            |
| `unreachable` | No phone       | No VoiceML Phone, browser phone or callable preferred extension in this company                   | No            |

A colleague who can be rung and is not on a call shows Odoo's presence (`im_status`)
instead: **Online** or **Away**, and nothing when offline. It is a label only and does
not decide whether the colleague can be called.

**On a call** is read from the call log, so it is best effort: a call of the company
with the status **In Progress**, logged within the last four hours, whose user or
**Colleague** is that user. A call whose last event went missing stops counting after
four hours.

### Recent calls

The **Recent** tab asks `res.users.voiceml_phone_recent(limit=40)` each time it opens.
The method answers the current user's latest calls in the current company, newest first,
at most 100: the calls a VoiceML user may read as their own, which are those of the user
(`user_id`), those transferred or handed to them (`handoff_target_id`), the internal
calls that rang them (`peer_user_id`) and those their ring group rang (`ring_user_ids`).
An administrator sees only these here as well. A user without the VoiceML User group
gets `[]`. Each line is
`{id, direction, number, name, partner_id, colleague_id, outcome, duration, date}`:
`number` is the other party's (**From** on an inbound call, **To** on an outbound one),
and `name` the contact of the call log entry.

An [internal call](#calls-to-a-colleague) is shown from the viewer's side: placed
(`outbound`) for its user, received (`inbound`) for the colleague it rang. Its line has
no number and no contact: `name` is the other user's name and `colleague_id` their id.

The panel groups the lines under **Today**, **Yesterday** or the date, and shows for
each the direction (an arrow down for a call to the user, up for one they placed), the
contact or the number, the outcome and the time. The outcome is named from the user's
side:

| Call           | Outcome                            | When                                                                                           |
| -------------- | ---------------------------------- | ---------------------------------------------------------------------------------------------- |
| To the user    | Voicemail                          | The caller left a voicemail                                                                    |
| To the user    | Missed                             | Otherwise, the call is marked **Missed**, or its status is busy, failed, no answer or canceled |
| To the user    | Answered                           | Otherwise, the status is completed                                                             |
| Placed by them | Answered                           | Completed                                                                                      |
| Placed by them | No answer, Busy, Cancelled, Failed | The status of the same name                                                                    |
| Either         | In progress                        | Any other status                                                                               |

The arrow is red for Missed, Voicemail, No answer, Busy and Failed. Clicking a line
calls the number back, or, on an internal call, calls the colleague; the speech bubble,
on a line with a number, opens the [conversation](#messages) with that number; the
address-card icon, on a line with a number, opens its [number card](#number-card); the
link icon opens the call record; the star adds the number, or the colleague, to the
favourites or removes it.

A call to a user is marked **Missed** (`missed` on `voiceml.call`) when nobody took it
where it rang: the `<Dial>` action of a call to a user (`/voiceml/webhook/dial/<user>`,
also for a colleague's transfer) and that of a ring group
(`/voiceml/webhook/ring/dial/<number>`) set it when the dial status is no answer, busy
or failed. A declined screening is not a miss. The flag is needed because the caller's
own leg usually ends as completed: the caller heard the voicemail greeting. Calls logged
before this field existed are not marked.

### The caller card

Every call on screen, incoming and outgoing, has a caller card:

- **The contact's photo and name** when exactly one contact the user may read has the
  other party's number (`phone_sanitized`). A number several contacts share names
  nobody. The lookup is made only for an E.164 number.
- **The number**, and once the call is connected, its duration.
- **Open contact** (the person icon) for a named contact. **Create contact** (the person
  icon with a plus) when no contact the user can read has the number (a number several
  contacts share offers neither): a contact form opens in a dialog, with the number
  filled in. When the dialog closes the card looks the number up again, so a contact
  created during the call names the caller at once.
- **A colleague** on a [call to a colleague](#calls-to-a-colleague), or calling from
  their own browser phone: their name and the photo of their user, with "Colleague"
  under it, and neither **Open contact** nor **Create contact**. An incoming call from a
  browser comes from `client:<identity>`; the panel asks
  `res.users.voiceml_phone_identify(identity)`, which names the user only for an
  identity of the same database and the current company, of an active internal VoiceML
  user of that company. Otherwise the card shows "A colleague".
- **Text the caller** (the speech bubble) for a phone number in E.164 form: it opens the
  [conversation](#messages) with that number beside the call.
- **Number card** (the address-card icon) for a phone number in E.164 form: it opens the
  [number card](#number-card) of the other party's number, without **Call** while the
  call is on screen.

The call log matches its own contact by its own rule; see
[Known limitations](limitations.md#calls).

### Tones

During a connected call, the keypad and the computer keyboard's digits, `*` and `#` send
tones (`call.sendDigits`), one per key press: a held key does not repeat. Keyboard keys
are ignored while a field, a text area, a list or an editor has the focus, and while
Ctrl, Alt or Cmd is held. The tones sent are shown under the caller card ("Tones: …"),
the last 24.

### The systray

While a call is on screen and the panel is closed, the systray shows the call's duration
once it is connected, and a red **Hang up** button beside the phone icon. On a call that
is still ringing in, the button rejects it. The phone icon also shows a bell for a
ringing or [waiting](#a-call-waiting) call, a pause sign for a call in the
[hold queue](#hold-queue-twilio), the users icon for a pending
[conference invitation](#participants-and-invitations), and a red badge with the number
of unread texts in all the user's [conversations](#messages), read as soon as the panel
has its registration. In [practice](#practice-mode) it shows a **Practice** badge.

### Desktop alerts

The desktop button turns on alerts for incoming calls. It asks the browser's permission
to show notifications; a browser without notifications says "This browser cannot show
desktop alerts.", and a refused permission says "The browser does not allow desktop
alerts for this site. Allow them in the site settings."

With alerts on, a call that starts ringing while the Odoo page is hidden (another tab in
front, or the window minimised) shows a desktop alert, "Incoming call" with "Open Odoo
to answer." It names nobody, so whoever sees the screen does not learn who calls.
Clicking it focuses the Odoo window and opens the panel, where the call is answered. The
alert closes when the call is answered or ends. A call that rings while the page is
visible gets no alert.

### Audio and phone checks

The sliders button opens the audio view at the top of the panel, and closes it again. It
can be opened at any time, also during a call. Only **Reconnect** asks the server
anything; the devices and the tests stay in the browser.

- **The phone's state.** "The phone is ready." while the phone is registered, otherwise
  "The phone is not connected." **Reconnect** ("Sign the phone in again") releases the
  `Device` and signs the phone in again with a new token from
  `voiceml_phone_registration()`. It is disabled while a call is on screen.
- **Microphone**, with **Browser default** and the browser's audio inputs. A chosen
  microphone is set as a preferred capture constraint of the SDK
  (`device.audio.setAudioConstraints({deviceId: {ideal: <id>}})`): the SDK opens it for
  a call and closes it after, it is not kept open between calls, and when it is not
  connected the call uses the browser's default microphone instead of failing. **Browser
  default** removes the constraint (`unsetAudioConstraints()`).
- **Speaker** and **Ringtone**, each with **Browser default** and the browser's audio
  outputs, where the browser can choose an audio output
  (`device.audio.isOutputSelectionSupported`). They set the SDK's `speakerDevices` and
  `ringtoneDevices`. A browser that cannot choose an output shows "This browser plays
  calls on its default speaker." instead.
- **Test** (the microphone): three seconds of the microphone a call would use. Nothing
  is recorded or sent. On VoiceML the SDK measures it (`device.audio.testMicrophone()`),
  and the panel says whether it heard a sound; on Twilio the panel measures it with the
  Web Audio API and shows the level as a bar.
- **Test the speaker**: a short tone on the chosen speaker. On VoiceML it is the SDK's
  (`device.audio.testOutput()`), and the panel says whether the chosen or the default
  speaker played it; on Twilio it is `speakerDevices.test()` where outputs can be
  chosen, else a tone made in the browser. Nothing is downloaded.
- **Audio details** (VoiceML): microphone access, how many microphones and speakers the
  browser reports, whether it lets a speaker be chosen, and whether it offers mute and
  hang-up keys. It comes from the SDK's `runDiagnostics()`, opens no microphone, plays
  nothing, and holds no device identifier.

The result of a test shows in the view:

| Result                                                                                                          | When                                  |
| --------------------------------------------------------------------------------------------------------------- | ------------------------------------- |
| The microphone works: it heard a sound.                                                                         | VoiceML                               |
| The microphone is open but heard nothing. Speak during the test, and check that it is not muted or turned down. | VoiceML                               |
| The browser blocks the microphone for this site. Allow it in the browser's site settings, then try again.       | Permission refused                    |
| No microphone could be used. Check that one is connected and not used by another application.                   | Any other failure                     |
| This browser cannot test a microphone. / This browser cannot play a sound on that speaker.                      | The browser lacks what the test needs |
| The test sound was played on the chosen (default) speaker. / The test sound could not be played.                | The speaker test                      |

A microphone the browser already blocks is said so when the view opens, where the
browser reports it, without asking for it.

A browser names its devices only once the page may use the microphone. Until then the
lists show "Microphone 1", "Speaker 1" and so on, with "The browser names its devices
once the microphone is allowed." and an **Allow the microphone** link. The link asks for
the microphone once, closes it at once, and lists the devices again with their names. A
refused permission says that the browser blocks the microphone, as above; on Twilio,
"The browser refused the microphone. Allow it for this site, then try again."

**Call check.** **Check calls** places a real test call from this browser and measures
it: the sign-in, the network, and the sound in both directions. It rings nobody, uses a
tone instead of the microphone, and takes about 20 seconds. The user hears a short
message from Odoo.

- It runs the SDK's `Device.runPreflight()` with a device of its own. Odoo issues the
  token (`res.users.voiceml_phone_check`), which lives five minutes, carries a
  single-use ticket as a parameter of the TwiML App, and has the user's identity with
  `_check` added. That identity is never rung: the SDK's check declines what rings its
  device.
- Odoo answers the ticket with a `<Say>` and hangs up. The call is in no call log; the
  provider bills it as any browser call.
- It does not start during a call, and a call that rings or is placed stops it. **Stop**
  and closing the audio view end it.
- The result says whether calls work, with the delay, jitter, lost packets and quality,
  or what failed: the sign-in, the TwiML App, or the network. On Twilio, this optional
  check downloads the SDK's default sounds and `cowbell.mp3` from
  `https://sdk.twilio.com/js/client/sounds/releases/1.0.0/`; normal phone registration
  and call sounds are local. A strict `connect-src` or `media-src` policy, or an offline
  environment, must allow `https://sdk.twilio.com` for the check.

The choices are kept per user in this browser's local storage
(`voiceml.phone.audio:<user id>`), and applied to every `Device` the phone signs in
with. A speaker or ringtone device the browser no longer has is left at the default. The
lists follow devices being plugged in and out, and a chosen device that is not connected
says so ("The chosen microphone is not connected: the browser's default is used.") until
it is back. A device that cannot be used when it is chosen says "This device could not
be used." and the choice is not kept.

### Mute and hang-up keys

On VoiceML, the mute and hang-up keys that the browser hands to a page act on the call
on screen: the keys of some headsets, and the controls a system or a browser shows for a
page in a call. The panel uses the SDK's `device.audio.hardwareControls`, which sits on
the browser's Media Session (`togglemicrophone` and `hangup`).

- The keys are taken when a call is answered, only in the tab that has the audio, and
  let go when no answered call is on screen. A call that rings is not answered or
  declined by a key.
- The key and the panel's **Mute** button share one state. After **Switch** or **Hold
  and answer** the keys act on the line on screen.
- Which keys exist depends on the browser, the system and the headset. Where one is
  missing nothing is shown, and the panel's buttons work as always. **Audio details**
  says what the browser offers.
- On Twilio the keys are not used: its SDK has no such interface.

When a microphone or speaker in use is unplugged during a call (the SDK's `deviceChange`
event with the lost devices), the panel says "A microphone or speaker in use was
disconnected. The phone uses the browser's default device."

### Call errors

A call that fails is cleared from the panel with a notice that says what to do:

| SDK error | Notice                                                                                        |
| --------- | --------------------------------------------------------------------------------------------- |
| 31401     | The browser refused the microphone. Allow it for this site, then call again.                  |
| 31402     | No microphone could be used. Check that one is connected and not used by another application. |
| 31003     | The connection to the phone server timed out. Check the network or the firewall.              |
| 31005     | The connection to the phone server was lost. Check the network or the firewall.               |
| 53405     | The call's audio could not be connected. The network may block it: check the firewall.        |
| Any other | The phone could not complete the call.                                                        |

A call that the SDK cannot start at all shows "The phone could not complete the call."
as well.

Not every error ends a call: a tone that could not be sent leaves it up. The panel asks
the SDK's `call.status()` once it has reported the error. A call that goes on stays on
screen, with "The phone reported a problem with the call." A call whose audio failed for
good (53405) ends first and is explained after; the notice is shown all the same.

### A lost connection during a call

When the network drops during a call, both SDKs restore the call by themselves and say
so (`reconnecting`, `reconnected`). The panel keeps the call meanwhile:

- The panel, the [mini phone](#mini-phone) and the [other tabs](#several-tabs) show
  "Connection lost. Reconnecting…". [The other line](#the-other-line-voiceml) shows it
  in its own banner, and the call on screen goes on.
- **Mute**, the keypad and **Hang up** stay available. Hold, transfer, consult, park,
  record, conference and the second line wait until the call is back.
- Once it is back, the notice goes, and mute and hold show what the SDK's call has.
- When it cannot be restored, the SDK ends the call, and the panel says why, as for any
  [call error](#call-errors).

The phone's own state in the header is separate: it can show **Offline** while the SDK
signs in again.

### Call quality

The provider's SDK measures a call and raises quality warnings (`warning` and
`warning-cleared`). While one is in force for the call on screen, the panel and the mini
phone say so:

| Notice                                                      | When                                                                                       |
| ----------------------------------------------------------- | ------------------------------------------------------------------------------------------ |
| The network is poor: the sound may break up.                | Any warning about the network, such as `high-jitter`, `high-rtt`, `low-mos` or packet loss |
| Your microphone sends no sound. Check that it is not muted. | `constant-audio-input-level` alone, and the user has not muted the call                    |

- The notice goes when the last warning clears. It is not shown while the call is on
  hold or reconnecting. Each of two lines keeps its own warnings.
- `constant-audio-output-level` is ignored: the other party may simply be silent.
- Only a warning's name is used. The measures and network addresses that come with it
  are not shown, logged or sent to Odoo.

**Rating a call.** After an answered call the panel asks "How was the sound of the last
call?". A thumb up sends a score of 5; a thumb down asks what was wrong (choppy sound,
one side heard nothing, long delay, noise, echo, the call dropped) and sends a score of
1 with that issue. The SDK sends it to the provider (`call.postFeedback()`); Odoo keeps
nothing. Nothing is sent unless the user presses a button, and the question goes with
the next call. It is not asked after a conference or a practice call.

## Calls from the browser

With a registered phone, the dial field and its contact search, the recent calls, the
favourites and the **Call** button on phone fields all dial from the browser, unless the
user chose [calls from their phone](#calls-from-your-phone). The panel dials phone
numbers, [colleagues](#calls-to-a-colleague) by name, and, on VoiceML, extensions. An
extension is identified to the browser by its ID and label, never by its SIP address.

1. The browser asks Odoo for the E.164 form of the number
   (`res.users.voiceml_dial_number`), formatted from the company's country.
2. `voiceml.call.action_browser_call(number, lead_id)` checks the user, the browser
   phone, the caller ID and the record the call was placed from, and answers
   `{ticket, to}`: a single-use ticket that lives two minutes, stored on a
   `voiceml.phone.call` row. The ticket names the user, the destination and the caller
   ID.
3. The browser calls `device.connect({params: {To, Ticket}})`. The provider asks the
   TwiML App's Voice URL, `POST /voiceml/webhook/phone/app`. Odoo answers from the
   ticket alone, and hangs up (with a warning in the log) unless the ticket is fresh and
   unused and the request comes from `client:<identity>` of the ticket's user. The
   number the browser sent is ignored.
4. Odoo answers `<Dial callerId answerOnBridge action="/voiceml/webhook/phone/dial">`
   with
   `<Number statusCallback="/voiceml/webhook/phone/status" statusCallbackEvent="initiated completed">`:
   the user hears ringing until the destination answers.
5. The leg to the destination becomes a `voiceml.call` when the provider reports it:
   outbound, the caller ID as **From**, the destination as **To**, the user, and the
   browser's own leg as the parent. Its status and duration follow the provider's events
   to the end of the leg, also when it was held or transferred. The `<Dial>` action
   finishes the record should an event have gone missing. On a CRM lead the outcome is
   written to that lead once. Nothing is logged before the provider reports the call.

When the phone is not ready (not set up, offline, or without a token), the **Call**
button places a click-to-call by callback: the provider calls the user's own phone
first.

A failed dial reaches the browser as a call error; the panel clears the call and shows
one of the [call errors](#call-errors).

## Calls from your phone

A user with a **VoiceML Phone** in their preferences chooses where the panel places
their calls to numbers: from this browser (the default, the laptop icon) or from their
own phone (the mobile icon). It works the same on both providers.

**Place calls from your phone** in the [header](#the-header) switches between the two.
The choice is kept with the panel's other preferences, per user in this browser's local
storage (`callFrom`: `browser` or `phone`). While calls go from the phone, the button is
pressed and the panel shows "Your calls are placed from your phone: it rings first, then
the number." The registration answer says whether the user has a phone of their own
(`own_phone`); without one there is no button, and a kept `phone` choice is ignored:
calls are placed from the browser. The panel reads it when the phone signs in, so a
**VoiceML Phone** set or cleared afterwards counts after a page reload or **Reconnect**;
a callback placed meanwhile without a phone is refused with "Set your VoiceML phone in
your preferences first."

With calls from the phone, a number dialled from the panel (the keypad and **Dial**, the
dial field's contact search, the recent calls, the favourites, the number card, a
conversation and a call activity) is placed as Odoo's click-to-call by callback,
`voiceml.call.action_click_to_call(number, lead_id)`, as described in
[Click-to-call](call-routing.md#click-to-call):

1. The panel calls the method with the number, clears the dial field, and shows the
   method's notice, "Calling you on _phone_."
2. The provider calls the user's **VoiceML Phone** first, from a company number, with
   the user's screening ("Press 1 to place your call.") when **Screen Calls** is on.
3. Then the number is dialled, with the user's caller ID as for any click-to-call. The
   call is logged as a click-to-call: outbound, the user's leg. A call from a lead's
   [activity](#calling-from-an-activity) is the lead's call, as from the lead's own
   **Call** button, when the lead has the number and the user may read it (with
   [VoiceML CRM](../voiceml_crm/README.md)); otherwise it has no record.

No browser call is made: nothing is placed on the panel's screen, and the in-call
controls (mute, hold, transfer, consult, park, recording, tones) do not apply, because
the call is on the user's phone. A refusal shows the method's own message, for example
"Sync a number, choose a caller ID and use an https base URL first."

Three calls are not placed by the panel's callback:

- **A colleague** is called from the browser, as in
  [Calls to a colleague](#calls-to-a-colleague): the callback dials phone numbers only.
- **A second line beside a call on hold**, a [consultation](#consult) or a number
  dialled after **Hold and dial**, is a browser call: the call on hold is in the
  browser, and the two are joined there.
- **The Call button on phone fields** is not taken by the panel: the button places its
  own click-to-call by callback, which also rings the user's phone first, also in a tab
  that [follows the phone](#several-tabs).

The panel still needs to be **Ready** to place a call from the phone; while it is not,
the panel dials nothing, and the **Call** button on phone fields places its callback as
always. Calls to the user ring as before; see [Calls to a user](#calls-to-a-user).

## Calls to a colleague

A user calls a colleague from the dial field's search, the favourites or the recent
calls. The colleague is rung like any [call to them](#calls-to-a-user).

1. `voiceml.call.action_browser_call(False, False, user_id)` checks the colleague: an
   active internal user of the current company with the VoiceML User group, not the
   user, who can be rung there and has no **Do Not Disturb** in force. Anyone else is
   refused with "This colleague cannot take a call right now." It answers
   `{ticket, to, colleague_id, video}`, `to` being the colleague's name and `video`
   whether it is a [video call](#video-calls); the ticket's `voiceml.phone.call` row is
   **Internal** and names the colleague.
2. The browser calls `device.connect({params: {To: "colleague", Ticket}})`. The platform
   routes a browser call by the token's application, so `To` only names the call; Odoo
   reads the ticket alone, with the same checks as for a number.
3. The TwiML App's Voice URL answers with the colleague's own routing (see
   [Calls to a user](#calls-to-a-user)): their browser phone, preferred SIP extension
   and VoiceML Phone together, their screening and ring timeout, their voicemail and the
   missed-call notice when they do not answer. Their phone is shown the caller ID of the
   call: the user's own validated one or the company's default. A number's business
   hours do not apply.
4. The call is logged once, as an **Internal** `voiceml.call` under the caller's browser
   leg: the user as **User**, the colleague as **Colleague** (`peer_user_id`), no
   **From**, **To** or contact. The colleague's legs report when one is answered
   (`statusCallbackEvent="answered"` to `/voiceml/webhook/phone/status`): the call is
   then **In Progress**, so both users show as on a call, and the leg that answered is
   the other party that hold and transfer move; a leg that lost the race changes
   nothing. Its final status and duration come from the `<Dial>` action
   (`/voiceml/webhook/dial/<user>`) and from the TwiML App's status callback, which
   **Route Browser Calls to Odoo** sets to `/voiceml/webhook/call-status`. A database
   whose TwiML App was routed before 19.0.2.2.0 needs the button pressed again; see
   [Upgrading to 19.0.2.2.0](#upgrading-to-190220).

Both users see the call in their recent calls, each from their side: placed for the
caller, received (answered, missed or voicemail) for the colleague. A voicemail left on
an internal call is the colleague's, and its notice goes to them. The colleague's
screening prompt, the missed-call notice and the voicemail notice name the user who
called. Internal calls are not written to a CRM lead. **Record User Calls** does not
record them; the company's [browser recording](#recording) does: under **Always** the
caller's `<Dial>` records the call, and under **User's Choice** either user may record
it.

A colleague's call reaches the colleague's panel as a call from `client:<identity>`; the
[caller card](#the-caller-card) names them.

### Video calls

A company that switches on **Video Calls Between Colleagues** (see
[Configuration](configuration.md#video-calls)) gets a camera button beside a colleague
in the search and the favourites, on VoiceML. The caller chooses a video call when
placing it. Every other call is dialled as before and cannot become a video call.

1. `action_browser_call(False, False, user_id, True)` also checks that the company has
   video calls and that the colleague's **browser** can be rung; otherwise it answers
   "This colleague cannot take a video call." The ticket's row is marked **Video Call**.
2. The TwiML rings the colleague's browser alone, never their phone:

   ```xml
   <Dial answerOnBridge="true" ...>
     <Client ...>
       <Identity>odoo_...</Identity>
       <Parameter name="BypassMedia" value="true"/>
       <Parameter name="Video" value="true"/>
     </Client>
   </Dial>
   ```

   `BypassMedia` asks VoiceML to join the two browsers directly once they are connected,
   for its media servers carry sound only. `Video` tells the colleague's panel what kind
   of call it is. With `answerOnBridge` the caller is answered when the colleague is,
   not when their browser rings.

3. The call starts with sound. The caller's camera is added a moment after the answer
   (`device.meeting.startVideo()`), tried up to three times while the browsers are being
   joined. The colleague is not filmed unasked: they press **Turn on your camera**.

The panel shows the other party's picture with the user's own in its corner. Both
pictures are silent, for the SDK plays the sound. Closing the panel hides the pictures;
the camera stays on until the user turns it off, holds the call or the call ends. Hold,
**Hold and answer** and switching lines turn it off first. A call brought back from a
queue, taken over in another tab, transferred or moved to a conference is an ordinary
call from then on. If the camera is blocked, missing or refused, the panel says so and
the call goes on with its sound.

A video call has no Record button and refuses a recording on either side ("A video call
cannot be recorded."), because its sound does not pass the provider's recorder.

## Calls to a user

A number routed to a user, a menu option that dials a user, an agent's transfer, a
browser phone user's [transfer to a colleague](#blind-transfer) and a
[call to a colleague](#calls-to-a-colleague) all go through the same route. For a user
with **Ring Browser Phone**, Odoo answers:

```xml
<Dial timeout="20" action="https://odoo.example.com/voiceml/webhook/dial/7">
  <Client url="https://odoo.example.com/voiceml/webhook/screen/7">odoo_…_1_7</Client>
  <Number url="https://odoo.example.com/voiceml/webhook/screen/7">+15551234567</Number>
</Dial>
```

When the user has a preferred extension, Odoo adds a `<Sip>` leg with
`sip:<extension>@<domain>` beside `<Client>`. With several extensions, choose one in
**VoiceML › Preferences**; with one, it is used automatically. The browser, preferred
extension and the user's **VoiceML Phone** ring together when present, and the first to
answer takes the call. With no VoiceML Phone the browser or extension alone rings.
Screening (press 1 to accept, on the panel's keypad as on the phone), the ring timeout,
call recording, business hours and holidays, the missed-call notice and the voicemail
fallback are the connector's existing routes; see
[Call routing](call-routing.md#to-a-user). A call to a colleague adds `callerId` to the
`<Dial>`, the caller's caller ID.

**Ring Browser Phone** applies only to an active internal user with the VoiceML User
group, in a company whose browser phone is set up, and who has no
[Do Not Disturb](#do-not-disturb) in force. It also counts for ring groups, which ring
every member on their browser phone, preferred extension and VoiceML Phone together, and
for an agent's transfer, which reaches a handoff target who has any of them. While a
user's Do Not Disturb is in force, a call to them goes to their voicemail after the
business-hours check, and nothing rings.

In the panel an incoming call shows the [caller card](#the-caller-card), with **Answer**
and **Reject**. During a connected call a second call is offered beside it as a
[call waiting](#a-call-waiting). A panel that already has two calls, or whose call is
not connected yet, ignores a new one, so the user's phone and their browser phone in
another browser keep ringing. The call rings in the tab that holds the phone, and the
user's other tabs show it; see [Several tabs](#several-tabs). With
[desktop alerts](#desktop-alerts) on, a call to a hidden page also shows a desktop
alert.

## Hold and blind transfer

The panel's **Hold** button works in one of two ways. The panel chooses by itself, from
the SDK of the call on screen:

| SDK                                                                        | Hold                                                                    | Resume                                   |
| -------------------------------------------------------------------------- | ----------------------------------------------------------------------- | ---------------------------------------- |
| VoiceML RTC SDK, which offers `call.hold()`: every VoiceML company         | [In the call](#hold-in-the-call-voiceml); Odoo's server is not involved | The same call goes on                    |
| Twilio's Voice SDK, or any SDK without `call.hold()`: every Twilio company | [In the user's hold queue](#hold-queue-twilio), moved there by Odoo     | A new browser call brings the party back |

Blind transfer works the same way on both providers: Odoo moves the other party's leg
through the REST API. So do an [attended transfer](#attended-transfer) and
[call parking](#call-parking). **Mute and tones** are the SDK's on both.

### Moving the other party's leg

For a hold on Twilio, a blind transfer and a park, Odoo moves **the other party's leg**
with a REST call update (`POST /Calls/<sid>`: with `Twiml` for a hold or a park, with
`Url` and `Method=POST` for a transfer, or with `Status` to end a held call). The
browser leg then ends by itself; the panel hangs it up after five seconds if the
provider has not.

**Which leg.** On an outbound call, the leg Odoo dialled: known from its first event, or
looked up as the in-progress child of the browser leg. On an inbound call, the caller's
leg. The first time, Odoo checks the browser leg with the provider (`GET /Calls/<sid>`):
same account, `to` equal to `client:<identity>` of this user, `in-progress`, with a
parent call. Anything else is refused, with a warning in the log. A user can control
only their own calls.

### Hold in the call (VoiceML)

The VoiceML RTC SDK, from version 0.4.1, can hold an open call: `call.hold(onHold)` and
`call.isOnHold()`, a VoiceML extension of the `Call` API.

- **Hold.** The SDK sends a re-INVITE whose media is `sendonly`: the browser stops
  sending audio, and the other party may hear what the platform plays for a held call,
  its hold music. The same browser call stays up. The **Hold** button shows as pressed,
  with a play icon.
- **Resume.** Pressing **Hold** again sends a re-INVITE with `sendrecv`, and the same
  call goes on.
- **A refused change.** `call.hold()` resolves when the platform accepts the change and
  rejects when it refuses it. A refused change leaves the call as it was, and the panel
  shows "The other party did not accept the hold change."
- **A second line.** **Hold and answer** and **Hold and dial** hold the call this way
  and keep it aside as the other line, while the user takes or places another call; see
  [Two lines](#two-lines). Pressing **Hold** alone keeps the held call on screen.
  **Consult** holds the call the same way for an
  [attended transfer](#attended-transfer).
- **Transfer.** A call held this way can be transferred as any live call; see
  [Blind transfer](#blind-transfer).

Odoo's server is not involved: no RPC, no webhook and no hold queue.

### Hold queue (Twilio)

Twilio's Voice SDK has no hold. The panel then holds through Odoo, and so it does with
any SDK that does not offer `call.hold()`:

- **Hold.** `action_browser_hold` puts the other party in
  `<Enqueue waitUrl="/voiceml/webhook/phone/hold/<id>" action="/voiceml/webhook/phone/held/<id>">`
  on a queue named after the user's identity, and the other party hears "Please hold."
  about every 20 seconds. The browser leg ends. The panel shows "On hold: _number_" with
  **Resume** and **End**. A user has one call on hold per company, and may place another
  call meanwhile. The held call is shown again after a page reload, and every tab of the
  user follows it (bus notification `voiceml_phone/held`): the tab with the phone shows
  it with **Resume** and **End**, and so do the [other tabs](#several-tabs) while no
  call is on screen; their systray icon shows the pause sign once the hold changes.
- **Resume.** `action_browser_resume` gives a resume ticket, and the browser places a
  new call with it. The TwiML App answers
  `<Dial action="/voiceml/webhook/phone/dial"><Queue>identity</Queue></Dial>`, which
  brings the held party back to this browser.
- **End.** `action_browser_hangup_held` ends the held party's call (`Status=completed`).
- **Transfer**, while a call is on screen and connected: sends the held party to the
  call on screen; see [Attended transfer](#attended-transfer).
- **A hold that lasts too long.** After 15 minutes the party leaves the queue. A caller
  (inbound) is offered the user's voicemail; a party Odoo called (outbound) hears "The
  call has ended. Goodbye." A party who hangs up while on hold is cleared from the
  panel.

The hold queue flow is drawn in [Call routing](call-routing.md#hold-and-resume).

### Blind transfer

During a call (held in the call or not), or for the call in the hold queue, the panel
sends the other party on to a phone number or to a colleague. The transfer is blind: the
user does not speak to the new party first. Odoo redirects the other party's leg with a
REST call update to `/voiceml/webhook/phone/transfer/<id>` (`POST`), and the provider
asks Odoo there what to do next; Odoo answers only for the other party's leg. The
browser leg ends, and the panel shows "The call was transferred."

- **To a phone number.** Type the number in the panel and press **Transfer**. Odoo
  answers `<Dial action="/voiceml/webhook/phone/transferred/<id>"><Number>`. On an
  outbound call it presents the caller ID the call was placed with; on an inbound call
  the caller's own number passes through. When the number does not take the call (busy,
  no answer, failed, or not bridged), the `<Dial>` action says "The person you were
  transferred to is not available." Then a caller (inbound) is offered the voicemail of
  the user who transferred them, with that user's greeting or "Please leave a message
  after the tone."; a party Odoo called (outbound) hears "Goodbye." and the call ends.
  An answered transfer hangs up when the dial ends.
- **To a colleague.** Type a name in the dial field and click the colleague (see
  [Colleagues](#colleagues): the button is disabled for one who cannot be rung), or
  press **Transfer to a colleague** (the users icon) and search by name. That list shows
  up to 15 [colleagues](#colleagues), each with a **Transfer** button, without their
  status, and a **Consult** button while the second line is free (see
  [Attended transfer](#attended-transfer)). Odoo checks the colleague when the transfer
  is made and refuses one who cannot take a call, Do Not Disturb included: "This
  colleague cannot take a call right now." A colleague on a call can take a transfer.
  The colleague is rung exactly like any [call to them](#calls-to-a-user): browser phone
  and phone together, their screening and ring timeout, and their voicemail and a
  missed-call notice when they do not answer (the `<Dial>` action
  `/voiceml/webhook/dial/<user>`). A number's business hours do not apply to a
  transferred call. The colleague is shown the caller's own number on an inbound call,
  and on an outbound call the company number the call was placed with, the number Odoo
  presents for every call to the public network; their screening prompt names the party
  Odoo called.

**Recording.** An inbound call to a number routed to a user with **Record User Calls**
on (the calls Odoo records) is recorded after the transfer too, from the moment the new
party answers (`record-from-answer` on the new `<Dial>`). That part is stored apart, as
**Recording After Transfer** on the call: its recording callback carries
`?part=transfer`, the scheduled job downloads it like any recording, and it plays from
`/voiceml/audio/<call>/transfer_recording`. **Record User Calls** does not record
outbound browser calls; the company's [browser recording](#recording) does.

**The call log.** The call entry of the other party's leg (the dialled leg on an
outbound call, the caller's leg on an inbound one) gets **Transferred By**, the user,
and **Transferred To**, the colleague, or **Transferred To Number**; the call form shows
them in its **Transfer** group. The contact's chatter gets "Call transferred by _user_
to _colleague or number_." The colleague may read the call, and its voicemail notice
goes to the colleague rather than to the call's user.

Sources: the VoiceML RTC SDK's README and CHANGELOG of version 0.4.1 for `call.hold()`;
TwiML [`<Enqueue>`](https://www.twilio.com/docs/voice/twiml/enqueue) and
[`<Queue>`](https://www.twilio.com/docs/voice/twiml/queue), and
[Modify calls in progress](https://www.twilio.com/docs/voice/tutorials/how-to-modify-calls-in-progress).

## Two lines

A tab's panel has at most two calls: the call on screen and one other, which is either a
call waiting to be answered or, on VoiceML, a call on hold beside it. The panel creates
the SDK's `Device` with `allowIncomingWhileBusy: true`, so that the SDK reports a call
that arrives during another one. Nothing of it is new on the server: the waiting caller
is named with the caller card's lookups, and a hold on Twilio is the hold queue's.

**The SDK's multi-call controls.** A `Device` is for one call unless asked otherwise,
and a call on hold is still a call: beside one, `device.connect()` is refused, and
`call.accept()` ends it. Where `device.capabilities` reports them, the panel therefore
uses the VoiceML RTC SDK's additional controls:

| Action                                       | Control                      | Capability    |
| -------------------------------------------- | ---------------------------- | ------------- |
| A call placed or consulted beside a held one | `device.connectAdditional()` | `multiCall`   |
| A call answered beside a held one            | `device.answerWaiting(call)` | `callWaiting` |
| **Switch**                                   | `device.swapCall(call)`      | `swap`        |

Each call placed this way still needs its own dial ticket. The panel keeps its limit of
two calls, and Odoo still makes the transfer and the conference: the SDK has neither. An
SDK without `device.capabilities`, such as Twilio's, keeps the single-call methods; its
second line is the hold queue, so its browser never carries two calls.

Versions 19.0.2.5.0 to 19.0.2.20.0 used the single-call methods on VoiceML: **Hold and
answer** ended the held call, and **Hold and dial** and **Consult** could not place the
second one. Upgrade if users take or place second calls.

### A call waiting

While the call on screen is connected and there is neither another line nor a waiting
call, a new incoming call is offered beside it: a banner "Also calling: _name or
number_", named as the [caller card](#the-caller-card) names callers (the contact when
exactly one contact the user may read has the E.164 number, the colleague for a call
from `client:<identity>`, otherwise the number), with two buttons:

- **Hold and answer** holds the call on screen and answers the waiting call; see
  [Hold and answer](#hold-and-answer).
- **Decline** rejects the waiting call with the SDK's `call.reject()`, as **Reject**
  does for an incoming call. The call on screen goes on.

The panel opens for a waiting call, as for any call that rings, unless the call on
screen is in the [mini phone](#mini-phone), which shows the waiting call itself; the
systray icon shows the bell, and the [other tabs](#several-tabs) open too. With
[desktop alerts](#desktop-alerts) on, a waiting call to a hidden page shows the same
desktop alert as any incoming call; clicking it brings the Odoo window to the front and
opens the panel. A waiting call that ends before it is answered (its caller hangs up,
for example) leaves the banner.

A call that arrives while the panel already has a waiting call or another line, or while
the call on screen is not connected (still ringing, dialling or ending), is ignored by
the panel, so the user's phone and their browser phone in another browser keep ringing.

If the call on screen ends while a call waits, the waiting call rings on screen as an
ordinary incoming call, with **Answer** and **Reject**.

### Hold and answer

**Hold and answer** first holds the call on screen, the way the panel's **Hold** does on
that provider, then answers the waiting call, which becomes the call on screen.

| Provider | The call on screen                                                                                                                                                                                                     |
| -------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| VoiceML  | [Held in the call](#hold-in-the-call-voiceml) (`call.hold(true)`) and kept as [the other line](#the-other-line-voiceml)                                                                                                |
| Twilio   | Its other party goes to the [hold queue](#hold-queue-twilio) (`action_browser_hold`), and the browser leg is ended at once. The hold queue banner then shows the held party, with **Resume** once no call is on screen |

When the waiting caller hangs up while the hold is being made, there is nobody to
answer, and the first call comes back off hold.

When the hold is refused, nothing is answered: the call on screen stays as it was and
the other call keeps waiting. The panel shows Odoo's message, for example "You already
have a call on hold." on Twilio when a call is already in the hold queue, or "The other
party did not accept the hold change."

### Hold and dial (VoiceML)

During a connected call with no other line, the plus button, "Hold and dial another
call", holds the call on screen in the call and keeps it as
[the other line](#the-other-line-voiceml). The screen is then free: the panel shows the
keypad tab, and the user dials a number or a colleague as usual. A refused hold shows
"The other party did not accept the hold change." and the call stays on screen. The
button is shown only for an SDK that offers `call.hold()`, so on VoiceML. On Twilio,
**Hold** already frees the line, since the other party waits in the hold queue, and the
user dials after it.

### The other line (VoiceML)

A call held in the call and kept aside shows as a banner, "On hold: _name or number_",
with:

- **Switch**, while a call is on screen: holds the call on screen and takes the other
  line off hold, so that the two change places. It is enabled when the call on screen is
  connected and no hold change is in progress. When the platform refuses either change,
  the SDK takes the call on screen off hold again and both lines stay as they were.
- **Resume**, when no call is on screen: takes the other line off hold and brings it
  back on screen.
- **End** ("End the other call"): hangs up the other line. The call on screen goes on.
- **Transfer**, while the call on screen is connected: sends the other line's party to
  the call on screen; see [Attended transfer](#attended-transfer).

Each line keeps its own caller card, duration, tones, mute, hold and recording state,
and finds them again when it comes back on screen. **Mute**, the keypad's tones,
**Transfer** and **Record** act on the call on screen only.

When the call on screen ends, by either side or by a transfer, the other line comes back
on screen still on hold: press **Hold** to take it off hold. A line held by **Consult**
is taken off hold by itself; see [Coming back](#coming-back). When the other line's
party hangs up, the banner goes, and the call on screen goes on. While the screen is
free and the other line waits, a new incoming call rings on screen as an ordinary call,
and the user may place one.

A refused change shows "The other party did not accept the hold change."

On Twilio there is no switching between two live calls: Twilio's SDK has no hold, and a
user has one [hold queue](#hold-queue-twilio). The second line there is the hold queue:
hold one call, take or place another, and resume the held one once the line is free.

## Attended transfer

The user speaks to the new party first, then hands the call over or goes back to the
caller. It works on both providers with the same panel: the consultation is a second
call, as in [Two lines](#two-lines), and Odoo makes the transfer through the REST API.

### Consult

During a connected call, while the second line is free (no other line, no call in the
hold queue and no waiting call), the panel offers:

- **Consult first, then transfer** (the speech-bubble icon), beside the keypad's
  **Transfer**, for the number typed in the dial field. A field that holds no phone
  number shows "Enter the number to consult."
- **Consult** ("Consult this colleague first"), beside each colleague's **Transfer** in
  the **Transfer to a colleague** list. It is disabled for a colleague who cannot be
  rung.

The call on screen goes on hold as for a second line: on VoiceML it is
[held in the call](#hold-in-the-call-voiceml) and kept as
[the other line](#the-other-line-voiceml); on Twilio its other party goes to the
[hold queue](#hold-queue-twilio). Then the panel calls the number or the colleague, as
**Dial** does; a colleague is rung as for any
[call to a colleague](#calls-to-a-colleague). That call is the consultation. When the
hold is refused, nothing is dialled and the panel shows the message, as for
[Hold and answer](#hold-and-answer).

### Transfer to the call on screen

While the call on screen is connected, the "On hold" banner (the other line on VoiceML,
the hold queue on Twilio) has a **Transfer** button, "Transfer the call on hold to this
call". It works for any call on hold and any connected call on screen: after
**Consult**, and also after **Hold and answer**, **Hold and dial**, or on Twilio a call
placed after **Hold**.

The panel calls `voiceml.call.action_browser_join(call_sid, other_sid, session_id)` with
the browser leg on screen, and either the other line's browser leg (VoiceML) or the call
in the hold queue (Twilio). Odoo checks both calls as for hold and transfer, refuses the
same call twice ("Choose the call to transfer to."), and moves the other party of each
with a REST call update (`Twiml`) into a room of their own:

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

The room has a random name and room for two. There is no beep, and silence while the
first party waits for the second (`waitUrl=""`). Both parties start it and either one
ends it, so when one hangs up the other is let go. The two talk to each other; the
browser leaves both calls, and the panel shows "The call was transferred."

**Order and failure.** The consulted party is moved first:

- When the provider refuses that move, nothing has changed: both calls stay as they
  were, and Odoo shows its message, "The provider refused the request: …".
- When the caller then cannot follow, Odoo logs "The caller of browser call _id_ was not
  transferred". The consulted party hears "The transfer could not be completed." and is
  hung up. The caller stays on hold with the user, and the panel shows "The transfer
  could not be completed: the call on hold comes back." It brings the caller back when
  the consultation ends, as below.

**A colleague on the call on screen.** When the call on screen is with a colleague's
browser phone (the colleague consulted, who answered in their browser, or a colleague
who called the user), their browser phone controls the caller after the transfer: their
**Hold** and **Transfer** move the caller, no longer the user who transferred it. Their
caller card still shows that user.

### Coming back

When the consultation ends without a transfer (the user hangs up, the other party hangs
up or does not answer, or the call cannot be placed), the caller comes back off hold by
itself:

| Provider | The caller                                                                                                                                  |
| -------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| VoiceML  | The other line comes back on screen and is taken off hold in the call                                                                       |
| Twilio   | The panel resumes the call from the hold queue, a new browser call. When that fails: "The call on hold could not be resumed: press Resume." |

A call on hold that **Consult** did not put there is not resumed by itself, unless a
transfer to it failed: it comes back as described in [Two lines](#two-lines).

### The call log and recording

The caller's call log entry (the entry of the held call's other party) gets
**Transferred By**, the user, and **Transferred To**, the colleague on the call on
screen (consulted, or who called the user), or else **Transferred To Number**, the
number of the call on screen. The contact's chatter gets "Call transferred by _user_ to
_colleague or number_.", as after a [blind transfer](#blind-transfer). The consultation
is logged as any browser call: an outbound call to the number, or an internal call to
the colleague.

When the caller's call is recorded by its number (an inbound call to a number routed to
a user with **Record User Calls** on), the room is recorded from the start
(`record="record-from-start"`), with the recording status callback
`/voiceml/webhook/phone/joined/<id>`. The completed recording is stored as the call's
**Recording After Transfer**, as after a blind transfer, and downloaded like any
recording. Otherwise the room is not recorded; a [browser recording](#recording) ends
with its browser leg.

**The hold queue's action on Twilio.** A caller the transfer moves out of the hold queue
leaves the `<Enqueue>`, and Twilio requests its action URL with the `QueueResult`
`redirected` or `redirected-from-bridged`; Odoo answers an empty `<Response/>` and
leaves the call's state alone, since the call may be on hold or parked again by then.
Twilio documents the request, not what it does with the answer for a call that was
redirected. A blind transfer of a held call works the same way.

## Call parking

A user parks a call in one of the company's slots, and any browser phone user of the
company picks it up from their own panel. It works the same on both providers: Odoo
moves the other party's leg into the slot's queue through the REST API, and a pick-up
brings it from that queue to the taker's browser, as a resume from the
[hold queue](#hold-queue-twilio) does.

### The slots

A company has six slots by default, set in **Settings › VoiceML › Browser Phone › Call
Parking** (0 to 20; see [Configuration](configuration.md#call-parking)). With 0, parking
is off: the panel has neither the **Parked** tab nor the **Park** button. Slots are
numbered from 1. Each is a queue on the account, named
`odoo_<first 16 hexadecimal digits of sha256(database.uuid)>_<company id>_park_<slot>`,
so two databases or two companies on one account never share a slot. A slot holds one
call: a unique index on the company and slot of the parked browser calls.

`res.users.voiceml_phone_parked()` answers the slots of the current company, to VoiceML
users only (`[]` otherwise). A free slot is `{slot, remote: false}`; an occupied one is
`{slot, remote, name, since, parked_by, mine}`: the other party's number, the name of
the call log entry's contact when the user may read that contact (otherwise empty), when
it was parked, the name of the user who parked it, and whether that is the current user.

The panel reads the slots when the **Parked** tab opens, when **Park** is pressed, after
a refused park or pick-up, and on each bus notification `voiceml_phone/parked`. Odoo
sends that notification to every internal VoiceML user of the company whenever a call is
parked, picked up or leaves its slot.

### Parking a call

During a connected call on screen, held in the call or not, **Park** (the car icon)
shows the slots. Each free slot has a **Park** button, "Park the call in slot _N_"; an
occupied one shows who is parked there and by whom. The call in the hold queue (Twilio)
and the other line (VoiceML) are not parked: only the call on screen.

The panel calls `voiceml.call.action_browser_park(call_sid, slot)`. Odoo checks the call
as for hold and transfer (the user's own live browser leg), and refuses a slot outside 1
to the company's number ("There is no such parking slot.") and an occupied one ("Slot
_N_ is taken."). It notes the call as parked (the slot, the user who parked it, the
time), then moves the other party with a REST call update (`Twiml`):

```xml
<Response>
  <Enqueue
    waitUrl="/voiceml/webhook/phone/park/<id>"
    action="/voiceml/webhook/phone/unparked/<id>"
  >odoo_(namespace)_(company id)_park_(slot)</Enqueue>
</Response>
```

The parked party hears "Please hold." and a 20-second pause, again and again (the wait
URL). The browser leg ends; the panel shows "The call is parked in slot _N_." and hangs
the leg up after five seconds if the provider has not. The contact of the call log entry
gets "Call parked by _user_ in slot _N_." in its chatter.

When two users park a call in the same slot at the same moment, the unique index refuses
the second: "Slot _N_ is taken.", and that call is not moved.

### Picking up a parked call

While no call is on screen, the **Parked** tab lists the slots: "Free", or the parked
party (the contact's name, otherwise the number) and "by _user_", with **Pick up**
("Pick up the call in slot _N_"). The panel calls
`voiceml.call.action_browser_pick_up(slot)`, which answers `{ticket, remote}`, and
places a browser call with that single-use ticket, as a resume does. The TwiML App
answers
`<Dial action="/voiceml/webhook/phone/dial"><Queue>odoo_…_park_<slot></Queue></Dial>`,
which bridges the parked party to the taker's browser.

- **The first to pick up wins.** The pick-up locks the parked call and gives the ticket
  to the taker. While that ticket may still be used (two minutes), any other user is
  refused: "Someone else is picking up this call." The user who parked the call picks it
  up as anyone else does.
- **An empty slot.** A slot that is free, or whose party has waited its three minutes,
  answers "Nobody is parked in this slot."
- **The taker's call.** From then on the call is the taker's: their **Hold**,
  **Transfer**, **Park** and **Record** act on it, and the call log entry's user becomes
  the taker. The contact's chatter gets "Parked call picked up by _user_.", unless the
  user who parked the call took it back. Under **Always**, the pick-up's `<Dial>`
  records the call from the answer, as a resume does.

### A parked call nobody picks up

After three minutes the wait URL answers `<Leave/>`, and the queue's action,
`/voiceml/webhook/phone/unparked/<id>`, rings the user who parked the call exactly as
any [call to them](#calls-to-a-user): phone and browser phone together, their screening
and ring timeout, Do Not Disturb, and their voicemail when they do not answer. The slot
is free from then on.

- **A party who hangs up** while parked frees the slot (the status of their leg, or the
  queue's action).
- **A request that never comes.** When the provider asks neither the wait URL nor the
  queue's action again, the slot is freed two minutes after the timeout, the next time
  the slots are read.
- **The wait URL** answers `<Leave/>` for any leg but the parked party's and for a call
  that has ended. Odoo notes the parking just before it asks the provider to make it, so
  a party in the queue for less than 30 seconds is told to hold even before that note is
  committed.
- **The queue's action** answers `<Hangup/>` for a party that was picked up (bridged)
  and for any other leg.

Sources: TwiML [`<Enqueue>`](https://www.twilio.com/docs/voice/twiml/enqueue) (the wait
URL, `QueueTime`, the action and `QueueResult`) and
[`<Queue>`](https://www.twilio.com/docs/voice/twiml/queue).

## Messages

The **Messages** tab shows the user's texts as conversations, one per number, and sends
texts from the panel. It works the same on both providers: a text goes out through the
provider's messaging REST API and comes in through the connector's SMS webhook, as every
SMS of the company does (see [SMS](sms.md)). The panel adds no messaging channel of its
own.

### Which texts are shown

A conversation is made of the chatter messages of type SMS that carry its number
(`voiceml_sms_number` on `mail.message`):

- **A received text** is tagged by the SMS webhook with the sender's number, and marked
  received (`voiceml_sms_inbound`), on whichever record it is posted to (see
  [Inbound routing](sms.md#inbound-routing)).
- **A sent text** is tagged with the number it was sent to when its SMS notification is
  made. Texts sent elsewhere in Odoo (the SMS composer, a record's **Send SMS**) join
  the conversation with that number as well as those sent from the panel.

A user sees the texts on records they may read (Odoo's access rules on messages), of the
current company or of no company. The panel reads the latest 500 such texts, newest
first, to build the conversations. Only VoiceML users have conversations or may text
from the panel; the methods answer nobody else.

### Conversations

`res.users.voiceml_phone_threads()` answers the conversations, newest first, at most 30:
`{number, name, partner_id, last, date, inbound, unread}`. `name` and `partner_id` name
the contact when exactly one contact the user may read, of the current company or of
none, has the number (`phone_sanitized`), as the caller card does; otherwise the list
shows the number. `last` is the latest text as plain text, its first 120 characters, and
`inbound` says whether it was received. `unread` counts the received texts newer than
the last one the user has read in that conversation.

The tab reads the list each time it opens. A failed read says "Could not load the
texts." With no conversation it says "No texts yet. Type a number and press the speech
bubble to send one."

### A conversation

Clicking a conversation opens it. `res.users.voiceml_phone_thread(number)` puts the
number in E.164 form from the company's country ("… is not a valid phone number."
otherwise) and answers `{number, name, partner_id, messages}`: the latest 50 texts,
oldest first, each `{id, body, date, inbound, author, record, attachments}` with the
body as plain text and the attachments the user may read. The panel shows received texts
on the left and sent ones on the right, each with its date and time. The back arrow
("All conversations") returns to the list. While no call is on screen, **Call this
number** (the phone button) dials the number. **Number card** (the address-card icon)
opens the conversation's [number card](#number-card).

Opening a conversation marks it read up to its latest text, for that user and company
only: other users keep their own unread counts. The marks are kept in `voiceml.sms.read`
(see [Data model](data-model.md#voicemlsmsread-read-marks-of-conversations)).

A conversation is opened from:

- the **Messages** tab;
- **Text this number** beside the [dial field](#the-dial-field);
- the speech bubble on a line of the [recent calls](#recent-calls) with a number;
- **Text the caller** on the [caller card](#the-caller-card), during a call with a phone
  number.

### Sending a text

The text box takes at most 1,600 characters; **Send the text** (the paper plane) sends
it. `res.users.voiceml_phone_text(number, body, attachments=None)` trims the text,
refuses an empty one without attachments ("Write the text first."), a longer one ("A
text has at most 1600 characters."), and attachments in a company without **Send SMS via
VoiceML** ("Attachments require VoiceML SMS for this company."), and posts it as an SMS
to the number on the conversation's record:

1. **The record of the conversation's latest text** the user may read, when it still
   exists and can take an SMS. A conversation with a lead therefore stays on the lead.
2. Otherwise **the one contact with the number** (`phone_sanitized`, of the current
   company or of none).
3. Otherwise **a new contact named after the number**, with the number as its phone, as
   an inbound text from an unknown number makes one.

The text is sent as any SMS of the company: with **Send SMS via VoiceML** on, from the
company's Default SMS Number through the provider's REST API, with delivery receipts
(see [Sending](sms.md#sending)). It is posted with the user's own rights. Sending marks
the conversation read, and the answer is the conversation again, which the panel shows.

### A new text

When the SMS webhook posts a received text, Odoo sends the bus notification
`voiceml_phone/sms`, with no payload, to every internal VoiceML user of the company.
Each panel then:

- **with messages on screen** (the **Messages** tab, or the conversations beside a call,
  in an open panel), reads the open conversation again, or the list when no conversation
  is open; a text in the open conversation appears there and is read;
- **in every case** reads the unread count again (`res.users.voiceml_phone_unread()`,
  the sum over the conversations), and, when the count went up, shows "New text."

The notification carries no number: a text the user may not read changes no count and
shows nothing.

The unread counts show on the **Messages** tab and on the [systray](#the-systray) icon.

### During a call

During a call, **Messages** (the two speech bubbles, among the call's buttons) shows the
conversations beside the call, and pressed again hides them. **Text the caller** opens
the caller's conversation there. A text can be read and sent without leaving the call;
the conversation has no **Call** button while a call is on screen. When the call ends, a
conversation open beside it stays open, on the **Messages** tab.

### In-call messages and pictures

- **Messages on a call with a colleague.** While two colleagues are on a call in their
  browsers, the speech-bubble button on the caller card opens messages between them.
  They are not texts: they belong to the call, reach only the two browsers, and are gone
  when it ends. Odoo does not store them.
  - The browser hands a message to the provider with the SDK's `call.sendMessage()`. The
    provider reports it to `/voiceml/webhook/phone/message/<id>`, and Odoo has it
    delivered to the other browser's leg (`UserDefinedMessages`). Odoo asks the provider
    to report a leg's messages when its user first sends one
    (`action_browser_messages`).
  - **Sent** means that the provider has the message, not that the colleague read it.
    **Not sent** shows when the SDK, Odoo or the provider could not pass it on.
  - A message has at most 1,000 characters and is shown as plain text.
  - A colleague who answered on their phone has no messages: "Your colleague is on their
    phone: it shows no messages." Calls with numbers, conferences and practice have no
    such button.
- **Pictures and attachments.** Received images and supported media are native
  attachments on the conversation's record (see
  [What is posted](sms.md#what-is-posted)). Images show inline; other allowed formats
  have a paperclip download link. The panel includes an attachment only when both it and
  its target record are readable by the current user. Unsupported or out-of-scope items
  remain links.
- **Sending pictures.** The paperclip button beside the reply box attaches up to ten
  supported pictures or files totalling 5 MB, with previews and remove buttons; a
  picture message can have no text. The message appears immediately on the conversation;
  its provider delivery is queued after the attachments are committed. The sending
  number must report MMS capability, and practice mode uploads nothing.

## Number card

The number card shows what Odoo knows of a number, for the user: its contact, the latest
calls and texts with it, and the contact's business records. It works the same on both
providers; it reads and writes Odoo records only.

### Opening it

**Number card** (the address-card icon) opens it from:

- the [caller card](#the-caller-card), during a call with a phone number;
- a line of the [recent calls](#recent-calls) with a number;
- a contact the [dial field](#the-dial-field) finds;
- the header of an open [conversation](#a-conversation).

The card shows above the panel's pages while the phone is ready, also during a call, and
the cross ("Close the number card") closes it. Opening another number's card replaces
it.

### What it shows

The panel calls `res.users.voiceml_phone_card(number)`. The method puts the number in
E.164 form from the company's country ("… is not a valid phone number." otherwise) and
answers `{number, partner_id, name, email, shared, history, related}`; a user without
the VoiceML User group gets `False`. A failed read says "Could not load the number
card."

- **The contact.** `name`, `partner_id` and `email` are those of the contact when
  exactly one contact the user may read, of the current company or of none, has the
  number (`phone_sanitized`), as the caller card names it. The card shows the name with
  the number under it, or the number alone. A number several contacts share names nobody
  (`shared`), and the card says "Several contacts have this number."
- **The buttons.**

  | Button         | Shown                                                     | What it does                                                                                                      |
  | -------------- | --------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
  | Call           | While no call is on screen                                | Closes the card and dials the number, as the dial field does                                                      |
  | Text           | Always                                                    | Opens the [conversation](#a-conversation) with the number: on the **Messages** tab, or beside the call during one |
  | Email          | When the contact has an email address                     | Odoo's mail composer, in a dialog, on the contact, with the contact as recipient                                  |
  | Open contact   | When the card names a contact                             | The contact's form in a dialog                                                                                    |
  | Create contact | When no contact has the number; not when several share it | A new contact's form in a dialog, with the number as its phone                                                    |
  | Log a call     | Unless several contacts share the number                  | The form for a call made elsewhere; see [Logging a call by hand](#logging-a-call-by-hand)                         |

- **History.** The latest twelve calls and texts with the number that the user may read,
  newest first. A call is one of the calls of the current company from or to the number
  that the user may read as their own (a VoiceML administrator reads all of them), shown
  by what became of it, named as on the [recent calls](#recent-calls). A text is one of
  the texts of the number's [conversation](#which-texts-are-shown), shown by its first
  120 characters. Each line shows its direction and its date and time. With none, the
  card says "No calls or texts with this number yet."
- **Related records**; see below.

When a dialog opened from the card closes (the contact's form, the new contact's form,
the mail composer, a new related record), the card is read again, so its counts and
history follow what was done there.

### Related records

For each of these models whose app is installed and which the user may read (Odoo's
access rights), the card shows the model's name and a count:

| Model             | App                   | Counted                                                          |
| ----------------- | --------------------- | ---------------------------------------------------------------- |
| `crm.lead`        | CRM                   | The contact's leads and opportunities, and those with the number |
| `sale.order`      | Sales                 | The contact's quotations and orders                              |
| `purchase.order`  | Purchase              | The contact's requests for quotation and purchase orders         |
| `helpdesk.ticket` | Helpdesk (Enterprise) | The contact's tickets                                            |
| `project.task`    | Project               | The contact's tasks                                              |
| `repair.order`    | Repairs               | The contact's repair orders                                      |

The contact's records are those whose `partner_id` is the contact's commercial partner
or one of its children (`child_of`), so a company's card counts the records of its
people as well. A lead counts as well when its `phone_sanitized` is the number, with no
contact or another one. Without a contact (none, or several sharing the number) only
leads with the number are counted, and the other models are not shown. Each count is
read with the user's own access rights and record rules: only records the user may read
count.

- **The name** opens the records: one record opens its form directly, several open a
  list of them, and a count of 0 is disabled.
- **The plus** ("Create …") opens a new record's form in a dialog with the contact as
  its `partner_id`. It is shown only when the card names a contact and the user may
  create records of that model.

### Logging a call by hand

**Log a call** opens a form for a call made outside Odoo (a mobile phone, a desk phone):
the direction (**Outgoing** or **Incoming**), the result (**Answered**, **No answer**,
**Busy** or **Voicemail**), the minutes (0 to 600) and a note (2,000 characters at
most). **Save** calls
`res.users.voiceml_phone_log_call(number, direction, result, minutes, note)`, which:

- refuses a user without the VoiceML User group ("Only VoiceML users can log calls."), a
  direction or result outside the lists ("Choose the direction and the result."), and
  minutes that are not a whole number from 0 to 600 ("A call lasts 0 to 600 minutes.");
- trims the note and keeps its first 2,000 characters;
- refuses a number several contacts share ("Several contacts have this number: log the
  call on the contact."); the card offers no **Log a call** for it;
- posts an internal note on the one contact with the number (`phone_sanitized`, of the
  current company or of none), or, when there is none, on a new contact named after the
  number with the number as its phone: "_Outgoing_ call with _number_ logged by _user_:
  _answered_, _5_ min.", followed by the note.

The note is posted, and the contact created, with the user's own rights. The panel says
"The call is logged on the contact." and reads the card again. A call logged by hand is
a note only: it makes no call log entry (`voiceml.call`), so it is not in the recent
calls or in the card's history.

## Call activities

The **Activities** tab lists the user's own call activities, and calls from them. It
works the same on both providers.

### Which activities are listed

`res.users.voiceml_phone_activities()` answers the activities assigned to the current
user whose type is of the **Phonecall** category (Odoo's **Call** type, and any other
type of that category), on any record, at most 50, by due date. A user without the
VoiceML User group gets `[]`. Each is
`{id, summary, note, date, state, res_model, res_id, res_name, number}`: `summary` is
the activity's summary, or the type's name without one; `state` is Odoo's `overdue`,
`today` or `planned`.

The tab reads the list each time it opens, and again after a reschedule or a done. Three
filters, **Overdue**, **Today** (the default) and **Upcoming**, each with its count,
show the activities of that state. Each activity shows its summary, its record's name
and its due date; clicking it opens the record. With none, the filter says "No call
activities here." The tab is not shown during a call.

### Calling from an activity

**Call** dials the number of the activity's record: its own `phone_sanitized`, `mobile`
or `phone` that Odoo can put in E.164 form, in that order, else the `phone_sanitized` of
its `partner_id`. Without one, or on a record the user may not read, **Call** is
disabled. Calling from an activity on a lead (`crm.lead`) makes the lead the call's
record, as the lead's own **Call** button does, so the call is logged on it.

### Rescheduling

**Reschedule** (the calendar icon) shows a date, the current due date to begin with;
**Save** calls `voiceml_phone_activity_reschedule(activity_id, date)`, which sets the
new due date. A date it cannot read is refused: "Choose the new date."

### Marking it done

**Mark as done** (the check mark) opens a form: what came of the call ("What came of the
call"), **Add the call's summary** and **Plan a follow-up to-do for tomorrow**. **Done**
calls `voiceml_phone_activity_done(activity_id, result, add_summary, follow_up)`:

- **The feedback** is the text typed, trimmed and at most 2,000 characters. With **Add
  the call's summary**, Odoo adds the summary of the latest call with the activity's
  number that has one: a call of the current company, from or to that number, that the
  user may read. Without such a call nothing is added.
- **A follow-up** is a **To-Do** activity on the same record, for the user, due
  tomorrow, with the summary "Follow up on the call".
- **Done** is Odoo's own activity feedback (`action_feedback`): the activity is marked
  done and kept archived, and the feedback is posted on the record with it, as **Mark
  Done** in the chatter does.

`voiceml_phone_activity_reschedule` and `voiceml_phone_activity_done` act only on an
activity that exists, is assigned to the current user and has a type of the
**Phonecall** category. Anything else is refused: "This is not one of your call
activities."

## Practice mode

Practice replaces the panel's phone with a simulated one, for training. It needs no
provider account, no token and no setup, and is the same on both providers. Every
VoiceML user may use it, also in a company whose browser phone is not set up: the
registration answers `practice: true` to every VoiceML user.

### Starting and leaving

- **Practice with a simulated phone** (the graduation cap in the [header](#the-header)),
  or **Practice** in a panel that says the browser phone is not set up, starts it. The
  panel releases its `Device`, so calls to the user no longer ring this browser, and
  registers a simulated device instead: the `practice` entry of the SDK registry,
  `static/src/webphone/practice.esm.js`. It loads no provider SDK, uses no token Odoo
  signed, and its calls do not use the microphone.
- While it is on, the panel shows "Practice: calls are simulated and reach nobody.
  Nothing is logged." with **Incoming call** and **Leave practice**, and the systray
  icon shows a **Practice** badge.
- **Leave practice**, or the header button again, releases the simulated device and
  signs the real phone in again with a new registration, as **Reconnect** does. In a
  company without a browser phone the panel says again that it is not set up.
- Switching either way is refused while a call is on screen, waiting or on hold: "Finish
  the current call before switching."
- Practice is kept in the page only. A reload starts with the real phone.
- Practice runs in the tab that holds the phone. The [other tabs](#several-tabs) have no
  practice button; they say "The tab with the phone is practising: calls to you do not
  ring in this browser.", show its practice calls, and do not dial their **Call**
  buttons through it. Where the tabs share the phone, no tab of this browser rings for
  calls to the user while it is on. A tab that takes the phone over with **Use this
  tab** ends the practice, which is refused during a practice call.

### Calls in practice

| What                                                                                                                                               | In practice                                                                                                                                                                          |
| -------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| An outgoing call: the keypad, the dial field's search, the recent calls, the favourites, the number card, a conversation, an activity, a colleague | Rings after a moment and is answered about two seconds after it was placed. Odoo issues no ticket (`action_browser_call` is not called); the number is still put in E.164 form first |
| The **Call** button on phone fields                                                                                                                | The same, while the panel is in practice. In another tab of this browser the button places its own click-to-call by callback, a real call                                            |
| A call to a colleague                                                                                                                              | Rings nobody; the caller card shows "A colleague"                                                                                                                                    |
| **Incoming call** ("Simulate an incoming call")                                                                                                    | A practice caller, `+15005550006` (the platform's test number), rings the panel, to answer or reject. During a call it is a [call waiting](#a-call-waiting)                          |
| Mute, tones, hold                                                                                                                                  | As on a real call. Hold is in the call, as on VoiceML, on both providers; tones reach nobody but are shown under the caller card                                                     |
| Two lines and consulting                                                                                                                           | [Hold and answer](#hold-and-answer), [Hold and dial](#hold-and-dial-voiceml), switching lines, [Consult](#consult) and [coming back](#coming-back) work as on a real call            |
| Transfer, to a number or a colleague                                                                                                               | Says "Practice: the call would be transferred now." and ends the practice call                                                                                                       |
| The attended transfer's join                                                                                                                       | Says "Practice: the two calls would be joined now." and ends both practice calls                                                                                                     |
| Parking, recording, calls from the user's phone                                                                                                    | Off: no **Parked** tab, no **Park** or **Record** button, no **Place calls from your phone**                                                                                         |
| A conference                                                                                                                                       | Not available: **Start a conference** is disabled                                                                                                                                    |
| The call log                                                                                                                                       | Nothing is logged: no `voiceml.call`, no `voiceml.phone.call`, no chatter note. Practice calls are not in **Recent** or **VoiceML › Calls**                                          |

The rest of the panel works on real records. The caller card, the messages, the number
card and the activities read them with the user's rights, and what the user does there
is real: rescheduling or marking an activity done, logging a call by hand and Do Not
Disturb change the records as they do outside practice. A text is the exception: a reply
written in a conversation is not sent ("Practice: the text would be sent now.").
Practice keeps the user's own favourites, and shows their Do Not Disturb.

## Mini phone

During a connected call, **Shrink to a mini phone** (the compress icon, among the call's
buttons) closes the panel and shows the call in a mini phone. It works the same on both
providers and in [practice](#practice-mode).

### Where it shows

- **In a window of its own**, in a browser with Document Picture-in-Picture
  (`documentPictureInPicture.requestWindow`: Chromium-based browsers, in a secure
  context). The panel asks for the window on the click itself, since the browser opens
  one only on a user's action, at 280 × 160 pixels. The browser keeps the window above
  other windows. The panel copies the page's style sheets into it (each sheet's rules,
  or a link to a sheet whose rules it cannot read) and moves the mini phone there.
- **In the page** otherwise, and when the browser refuses the window: fixed in the
  bottom right corner of the Odoo page, 16rem wide, above the page's content.

### What it shows

| Element           | What it does                                                                                                                                                                         |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| The caller        | The name the [caller card](#the-caller-card) shows: the contact, the colleague, or the number                                                                                        |
| The duration      | The connected call's duration                                                                                                                                                        |
| On hold           | While the call is [held in the call](#hold-in-the-call-voiceml)                                                                                                                      |
| **Mute**          | As the panel's                                                                                                                                                                       |
| **Hold**          | As the panel's. On a Twilio company the call goes to the [hold queue](#hold-queue-twilio): the browser call ends, the mini phone closes with it, and the panel opens with **Resume** |
| **Keypad**        | Shows a keypad under the buttons; each key sends a [tone](#tones), as the panel's keypad does                                                                                        |
| Back to the panel | Closes the mini phone, and its window, and opens the panel; the call goes on                                                                                                         |
| **Hang up**       | Ends the call                                                                                                                                                                        |

The mini phone shows the call on screen, and a call waiting: "Also calling: …" with
**Hold and answer** and **Decline**, as in the panel. Transfer, consult, park,
recording, messages and the other line are in the panel.

### Closing it

- **Back to the panel** closes the mini phone and opens the panel. The call goes on.
- **Closing the mini phone's window** (its `pagehide`) brings the panel back with the
  call. The call goes on.
- **The phone icon** closes the mini phone and opens the panel, as **Back to the panel**
  does.
- **The end of the call on screen** closes the mini phone and its window, whoever hangs
  up. When something is left (another line on hold, a call in the hold queue, or a call
  waiting), the panel opens to show it; otherwise it stays closed.

Closing the mini phone never ends the call, and the panel and the mini phone are never
on screen together. The window belongs to the Odoo tab: when the tab is closed or
reloaded the window closes too, and the browser call ends, as it does without the mini
phone; the browser asks first.

### The keyboard

In the page, the computer keyboard's digits, `*` and `#` send tones as in the panel; see
[Tones](#tones). In the mini phone's own window they do not: a key pressed there does
not reach the Odoo page. The window's buttons, its keypad included, act on the call.

## Several tabs

With several Odoo tabs open in one browser, one tab holds the phone: it alone registers
the SDK's `Device` and has the audio, that is the microphone, the speaker, the ringtone,
the [audio devices and checks](#audio-and-phone-checks) and the
[desktop alerts](#desktop-alerts). The other tabs follow it: they show its call and
control it. It works the same on both providers.

### Which tab holds the phone

The tabs agree through a Web Lock and a BroadcastChannel, both named
`voiceml.phone:<user id>` (`static/src/webphone/tabs.esm.js`). Both reach the tabs of
the same browser and Odoo address only: another browser, or another computer, registers
a phone of its own.

- **The first tab** to start takes the lock at once (`ifAvailable`) and registers. A tab
  that starts while another holds it follows, and waits in the lock's queue.
- **Closing or reloading the tab with the phone** releases the lock: the next tab in the
  queue takes the phone and registers. A call in progress in the closed tab ends, as it
  does with a single tab, and the browser asks first.
- **Use this tab** ("Use this tab for the phone"), in a following tab between calls,
  moves the phone there: the tab takes the lock from the other (`steal`) and registers,
  and the other tab releases its `Device` and follows. During a call, a practice call
  included, it is refused: "Finish the current call before switching." Taken from a tab
  in [practice](#practice-mode), the phone ends that tab's practice.
- **Take the call here**, in a following tab during a call, brings the call along; see
  [Taking a call to another tab](#taking-a-call-to-another-tab).
- **Closing a following tab** changes nothing for the call.
- **The Call button on phone fields**, in a following tab, asks the tab with the phone
  to dial. The button leaves the call to it only once that tab has answered that it
  dials; a tab whose phone is busy, in practice or not registered by then refuses, and
  the button places its callback. Without an answer within four seconds (the tab was
  closed, or is stuck) the callback is placed too. A tab carries out no request older
  than three seconds, so the number is not called twice.

A browser without BroadcastChannel or Web Locks (`navigator.locks`, which browsers offer
in a secure context) shares nothing: every tab registers its own phone and rings, as
before 19.0.2.13.0. [Practice](#practice-mode) runs in the tab with the phone only; the
other tabs are told of it.

### Taking a call to another tab

**Take the call here** ("Continue this call in this tab") is offered in a following tab
while the other one has a single connected call: no second line, no call waiting or in
the hold queue, no conference and no practice. It works the same on both providers:

1. The tab with the phone asks Odoo to move the other party to the user's
   [hold queue](#hold-queue-twilio) (`action_browser_hold`), on VoiceML too, and lets
   its browser leg go.
2. The asking tab takes the lock and registers, so that one tab has the audio.
3. It resumes the call with a single-use ticket (`action_browser_resume`). A call that
   was muted is muted again as soon as it connects, and one that was on hold on VoiceML
   goes back on hold.

The other party hears "Please hold." in between. Their leg, the call log entry and the
rights on the call stay the same; only the browser leg is new, so the panel's timer
starts again and a [recording](#recording) made by the user ends.

If Odoo refuses the hold, or the other tab does not answer within 15 seconds, the call
stays where it is. If the call cannot be resumed in the new tab, it waits in the hold
queue with **Resume**. Of two tabs asking at once, one gets the call.

The RTC SDK's own `handoffCall()` and `connectToken` are not used: the platform ends the
first call, the other party with it, and runs the TwiML App for a new one. No reconnect
credential is therefore read, stored or sent between tabs.

### A following tab

The panel of a following tab says "The phone is in another tab.", with a green dot while
that tab's phone is ready. Between calls it says "Calls ring and are answered there; a
Call button here dials through it." and offers **Use this tab**. It has neither the
[header](#the-header)'s buttons nor the panel's [tabs](#tabs): the keypad, the recent
calls, the favourites, the messages, the queues, the parked calls and the activities,
the ringer, practice, Do Not Disturb, desktop alerts and the audio view are in the tab
with the phone.

The tab with the phone tells the others what its call is doing: its state, the caller as
the [caller card](#the-caller-card) names them, the duration, mute and hold, the other
line, a call waiting and a call in the hold queue, and whether it is in practice or
places calls from the user's phone. A call that starts ringing there, or starts waiting,
opens the panel of every following tab, and their systray icon shows the bell while it
rings or waits. A following tab shows the call with:

| Element                     | What it does                                                                            |
| --------------------------- | --------------------------------------------------------------------------------------- |
| The caller                  | The name the caller card shows, or the number                                           |
| The duration                | The connected call's duration                                                           |
| On hold                     | While the call is on hold                                                               |
| "On hold: _name or number_" | [The other line](#the-other-line-voiceml), on VoiceML                                   |
| "Also calling: _name_"      | A [call waiting](#a-call-waiting), with **Hold and answer** and **Decline**             |
| **Answer** and **Reject**   | While the call rings                                                                    |
| **Mute**                    | During a connected call                                                                 |
| **Hold**                    | As the panel's, while the call is connected and no change is in progress                |
| **Switch**                  | With another line: holds the call and goes back to the other, as the panel's **Switch** |
| **Hang up**                 | Ends the call                                                                           |

Each button sends a command to the tab with the phone, which acts on its call as its own
button does; the audio stays in that tab. Under the buttons the panel says "The audio,
transfers and the keypad are in the other tab.": the keypad's [tones](#tones),
[transfer](#blind-transfer), [consult](#consult), [park](#call-parking),
[recording](#recording), [Hold and dial](#hold-and-dial-voiceml) and the
[mini phone](#mini-phone) are there. The systray of a following tab shows neither the
call's duration nor its **Hang up** button.

**The hold queue (Twilio).** While no call is on screen, a following tab shows a call in
the [hold queue](#hold-queue-twilio) as "On hold: _number_", with **Resume** ("Resume
the call on hold") and **End** ("End the call on hold"). Resume brings the call back to
the tab with the phone.

**Practice.** While the tab with the phone is in [practice](#practice-mode), a following
tab says "The tab with the phone is practising: calls to you do not ring in this
browser." and shows its practice calls as any call.

**The Call button** on a phone field in a following tab first puts the number in E.164
form (`res.users.voiceml_dial_number`), then places the call through the tab with the
phone, from the browser, when that phone is ready, on no call, not in practice and not
placing calls from the user's phone. Otherwise, and for a number that cannot be
formatted, the button places its own click-to-call by callback.

**Texts.** A new text is announced in every tab. A following tab reads the unread count
when it starts following. It reads no registration, so the pause sign of a call in the
hold queue shows on its systray icon from the next change on.

## Conferencing

A normal active browser call can become a controlled conference, on VoiceML and on
Twilio. The provider owns the room and its legs; Odoo keeps the host, the invitations
and the participant labels. There are at most ten participants, including the host.

### Starting and joining

**Start a conference** is offered during an active call when there is no other line, no
call in the hold queue and no call waiting, and outside practice. Odoo moves the other
party into a private room with a REST call update. The room has a random name, no join
or leave beep, silence while a participant waits (`waitUrl=""`), and
`startConferenceOnEnter=true`. The first party's document carries the signed conference
callback and `maxParticipants=10`.

The old browser leg then ends. The host uses a new single-use ticket to join the same
room, as Resume and pick-up use their tickets. The host's leg has
`endConferenceOnExit=true`; a guest's leg has it false. Thus the host leaving ends the
room for everybody, while a guest leaving does not. An explicit hang-up while the start
request is still pending cancels the rejoin and ends a room the server already created;
the expected disconnect caused by the redirect is not a cancellation.

If the replacement browser leg cannot connect, the panel keeps the room snapshot and
offers **Refresh conference** and **Leave conference**. Participant changes require the
replacement leg. A room whose host never confirms a join is ended by a one-minute
scheduled check after five minutes, so a failed rejoin does not leave the first party
waiting forever. Established rooms are cleaned up by their provider events.

### Participants and invitations

The conference section lists each live participant's name or number, state, mute and
hold. The host can **Remove** a non-host participant, **Refresh conference**, and
**Leave conference**, which ends the room for everyone. Finished participants disappear
from the live snapshot. Ordinary hold, transfer, parking, second-line and recording
controls are not offered for a conference leg; the server refuses those call-control
requests too.

A number is formatted to E.164 before **Invite** sends it. A colleague is chosen from
the same searchable list as transfer, with the same availability check. A number or a
colleague's phone is called through the provider's Create Participant REST resource,
with the company's caller ID, and is logged as an outbound call. The host may remove a
participant who is still ringing as well as one who joined.

A colleague with a browser phone receives an invitation instead of an unauthenticated
client call to the TwiML App. The invitation carries only the conference id and host
name, appears in the panel and in the registration, and expires with the two-minute
ticket lifetime. **Accept** uses the single-use ticket to join as a guest; **Decline**,
expiry, or removal ends the invitation and releases its place. Pending invitees receive
no participant snapshot. Joined guests receive authorised state snapshots and see the
participant list read-only; their ordinary **Hang up** leaves only their own leg.

### Events, recording and tabs

Signed `/voiceml/webhook/phone/conference/<id>` callbacks carry `ConferenceSid`,
`FriendlyName`, `CallSid` and `ParticipantLabel`. Conference start/end and participant
join/leave/mute/hold events update the room and its participants; call-status events
update the corresponding call log. A host leave or conference end marks the room and all
its browser rows done. A guest leave closes that guest's row without ending the room.
Terminal provider statuses release capacity, and ignored invitations expire even when
the invitee never opens the panel.

When the host's call is recorded (by its number's **Record User Calls**, or under
**Always**), the room is recorded from the start.
`/voiceml/webhook/phone/conference-recording/<id>` stores the completed recording as the
host call's **Conference Recording**, separate from its **Recording After Transfer**,
and schedules its download. A following tab shows that the other tab is in a conference
and can hang up there; participant controls, the keypad and the audio remain in the tab
with the phone. The mini phone keeps its ordinary call controls, not the participant
list.

## Inbound queues

A number can route to a company queue instead of a user, ring group, menu, app or agent.
Queue administration is under **VoiceML › Configuration › Queues**: agents, maximum
callers (1 to 5000), wait timeout (5 to 600 seconds), an optional fallback user, and
whether the queue is active. The provider queue is found or created on first use, and
later capacity edits are converged on the next enqueue. There is no extra browser-phone
setting.

### Waiting, full queues and fallback

An inbound call is logged and receives `<Enqueue>` with signed wait and action URLs. The
wait URL answers "Please hold." and, when the provider reports it, the caller's
position. A caller who hangs up is marked abandoned. At the queue's own timeout the wait
URL answers `<Leave>`, and the action route takes the fallback. A one-minute cron also
dequeues callers whose timeout action was lost to a signed fallback URL, rather than
only changing Odoo's rows.

The provider's `CurrentSize` and Odoo's waiting entries both enforce `MaxSize`. A full
queue does not enqueue the new caller. A queue with no reachable agent, an inactive
queue, or a provider error takes the fallback too. The optional **Fallback User** is
rung as any call to them, with the called number's schedule, screening, Do Not Disturb
and voicemail; without one, the caller hears "No agent is available right now. Please
try again later." and the call ends. A fallback user's answered browser leg keeps its
ordinary hold, transfer, recording, parking and conference controls; it is not linked as
a queue-agent row.

### Agent pickup

Every agent of the queue sees a **Queues** tab with its waiting callers, position and
wait time, and a waiting-count badge. **Pick up** claims the entry, then uses the
provider's call-specific `dequeue_member` operation in a separate RPC, with a signed
`/voiceml/webhook/queue/agent/<id>` URL. No row lock is held while the provider fetches
that document. The URL returns `<Dial><Client>` for the selected agent's browser
identity and, when the agent has a preferred extension, a `<Sip>` leg beside it; an
extension-only agent gets the `<Sip>` leg alone. These are call-specific destinations,
each one dialling that agent for that caller only, so picking up the second caller
cannot connect the agent to the first. The entry becomes `ringing`, and the agent
answers through the normal incoming-call SDK event or SIP answer and an authoritative
answered webhook, which links the agent row and call log even when recording is off.
There is no pickup ticket to redeem late or reuse. An agent needs a browser or a
callable preferred extension; a phone alone does not qualify.

The claim locks the entry row. The first agent wins; another agent is refused while the
selected agent is ringing. The same agent can retry the dequeue RPC. A member 404 is
treated as an idempotent retry only when the stored agent document proves that the
provider already fetched that destination; an unexplained 404 remains an error and
preserves any fallback document. A failed dequeue leaves the entry ringing for
same-agent retry. Local expiry applies to waiting callers; once the agent document
exists, the provider Dial timeout owns the ringing answer or no-answer result. Late wait
polls hold rather than tear down the call being established.

When the agent answers, the answered webhook and the existing inbound-control check link
the queue entry to the agent's browser or extension row and assign the call log to that
agent, so recent calls and recording access follow the handler even with recording off.
Hold, transfer, recording and the other ordinary controls then use the existing
call-control paths. Ordinary controls link the queue row only after their provider
operation; transfer, attended join and hangup likewise finish a linked entry after the
redirect. Intentional hold, park and conference redirects preserve those control
sessions; a redirect alone is not treated as the end of the call. Lock contention is
retried rather than decided from stale state. Ending the agent row finishes the queue
entry.

Signed `/voiceml/webhook/queue/answered/<id>` and
`/voiceml/webhook/queue/agent-left/<id>` callbacks link the answered agent and handle
`DialCallStatus`/`DialBridged`, including no-answer fallback and preservation of hold,
park and conference redirects.

Queue changes notify the agents' panels through `voiceml_phone/queue`. Practice mode
cannot pick up a real queue call, and a following tab leaves the Queues tab and audio in
the tab with the phone. Initial number webhooks and fallback callbacks replay their
exact stored TwiML documents, so provider retries do not duplicate entries, fallback
ringing or call-log writes.

## Recording

A company chooses whether the browser phone records, in **Record Browser Calls** (see
[Configuration](configuration.md#recording)). It works the same on both providers.

| Policy        | The panel                                                                                 | What is recorded                                                       |
| ------------- | ----------------------------------------------------------------------------------------- | ---------------------------------------------------------------------- |
| Off (default) | No record button                                                                          | Nothing                                                                |
| User's Choice | A **Record** button on an active call; while recording, **Stop recording** with a red REC | From the moment the user starts a recording until they stop it         |
| Always        | A disabled REC, "Recorded by the company"                                                 | Every call placed or answered in the browser, from the answer; no stop |

**Starting and stopping.** Odoo records the user's browser leg through the provider's
REST call recordings: `POST /Calls/<browser leg>/Recordings.json` with
`RecordingChannels=dual` (both sides, on two channels) and the recording status callback
`/voiceml/webhook/phone/recording/<id>`, and `POST .../Recordings/<RE…>.json` with
`Status=stopped` to stop it. When the company's **Tone When Recording Starts** is on and
the provider profile says the provider can play it (`recording_beep`: VoiceML yes,
Twilio no), the request also carries `PlayBeep=true`, which asks the provider for a
short tone to both parties. There is no pause: stopping and starting again makes a new
recording.

**Always.** A call placed from the browser, to a number or to a colleague, is recorded
by its `<Dial>` itself: `record="record-from-answer"` with the same recording callback.
A call answered in the browser is recorded from the moment the panel reports the answer:
the panel asks Odoo for the call's recording state, and that request starts the
recording on the browser leg. The user cannot stop either.

**The button's state.** When a call is answered, the panel calls
`voiceml.call.action_browser_recording(call_sid)`, which answers
`{policy, recording, automatic, can_record}`; the button calls
`action_browser_record(call_sid, start)`, which answers the same. Both act only on the
user's own live call, with the same checks as hold and transfer. A call recorded by the
company (the number's **Record User Calls** on an inbound call, or **Always**) shows the
disabled REC, and its user can neither start a second recording nor stop it: "This call
is recorded by the company: it cannot be stopped." A user stops only the recordings they
started. Under **Off**, a request to record is refused: "This company does not record
browser calls."

**Several recordings per call.** Every start makes a **Call Recording**
(`voiceml.call.recording`) on the call log entry: its SID, the recorded leg, who started
it, whether the company's policy started it, its status (Recording, Stopped, Completed,
Absent, Failed) and duration from the provider's callback, and the downloaded audio. The
call form lists them under **Browser Recordings**. When a recording is completed, the
scheduled job "download recordings and voicemail" downloads it into an attachment on the
call, `recording-<Call SID>-<Recording SID>.wav`, with the same size limit and retries
as other audio. Browser recordings are separate from the call's **Recording** (Record
User Calls), **Recording After Transfer** and **Conference Recording**.

## Webhooks

| Route                                                   | Provider's request                                                     | Odoo's answer                                                                                                                                                                                                        |
| ------------------------------------------------------- | ---------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `POST /voiceml/webhook/phone/app`                       | The TwiML App's Voice URL, when a browser leg calls                    | `<Dial …><Number …>` for a dial ticket, the colleague's `<Dial>` (as any call to them) for an internal one, `<Dial><Queue>` for a resume or pick-up ticket, or `<Hangup/>`                                           |
| `POST /voiceml/webhook/phone/status`                    | Call progress events of the leg a browser call dialled                 | `204`, after the call is logged and updated                                                                                                                                                                          |
| `POST /voiceml/webhook/phone/dial`                      | The `<Dial>` action of a browser leg                                   | An empty `<Response/>`: the browser leg ends                                                                                                                                                                         |
| `POST /voiceml/webhook/phone/message/<id>`              | What a browser leg's SDK sends (`UserDefinedMessageSubscriptions`)     | Nothing; the message is passed to the colleague's browser leg                                                                                                                                                        |
| `POST /voiceml/webhook/phone/hold/<id>`                 | The hold queue's wait URL (hold on Twilio)                             | `<Say>Please hold.</Say><Pause length="20"/>`, or `<Leave/>` once the hold is over                                                                                                                                   |
| `POST /voiceml/webhook/phone/held/<id>`                 | The hold queue's action, when the party leaves it (hold on Twilio)     | The user's voicemail, a goodbye, or `<Hangup/>`                                                                                                                                                                      |
| `POST /voiceml/webhook/phone/park/<id>`                 | A parking slot's wait URL                                              | `<Say>Please hold.</Say><Pause length="20"/>`, or `<Leave/>` after three minutes, for another leg, or for a call that has ended                                                                                      |
| `POST /voiceml/webhook/phone/unparked/<id>`             | A parking slot's action, when the party leaves it                      | After the timeout, the `<Dial>` of a call to the user who parked it (as any call to them); otherwise `<Hangup/>`                                                                                                     |
| `POST /voiceml/webhook/phone/transfer/<id>`             | The transferred party's leg, redirected there by Odoo's call update    | The colleague's `<Dial>` (as any call to them), `<Dial><Number>` for a number, or `<Hangup/>` for any other leg                                                                                                      |
| `POST /voiceml/webhook/phone/transferred/<id>`          | The `<Dial>` action of a transfer to a number                          | When nobody took it, the unavailable message, then the transferring user's voicemail (inbound) or a goodbye (outbound); otherwise `<Hangup/>`                                                                        |
| `POST /voiceml/webhook/phone/joined/<id>`               | The recording status callback of an attended transfer's room           | `204`. When the recording is completed, stores it as the caller's call's **Recording After Transfer** and schedules the download                                                                                     |
| `POST /voiceml/webhook/phone/conference/<id>`           | Signed conference and participant events                               | An empty `<Response/>` after reconciling the room, participant state and call log; a host leave or conference end finishes the room. `204` for a room the company does not have, or whose name or SID does not match |
| `POST /voiceml/webhook/phone/conference-recording/<id>` | The recording status callback of a conference room                     | `204`. On completion, stores the recording as the host call's **Conference Recording** and schedules the download                                                                                                    |
| `POST /voiceml/webhook/queue/wait/<id>`                 | A queue caller's wait URL                                              | `<Say>Please hold.</Say><Pause length="20"/>`, with position when available; `<Leave/>` at timeout; ringing/active polls hold rather than tear down the agent call                                                   |
| `POST /voiceml/webhook/queue/left/<id>`                 | The Enqueue action when a caller leaves the queue                      | Handles QueueResult: bridged, hangup, leave, error, queue-full, system-error and redirects; fallback retries replay stored TwiML                                                                                     |
| `POST /voiceml/webhook/queue/agent/<id>`                | The signed URL fetched after call-specific dequeue                     | `<Dial><Client>` and, when preferred, `<Sip>` for the selected agent and exact caller, with answered status callback and remaining wait as timeout                                                                   |
| `POST /voiceml/webhook/queue/answered/<id>`             | The selected agent's answered status callback                          | `204`. Links the agent row and assigns the call log through the normal inbound-control check, even with recording off                                                                                                |
| `POST /voiceml/webhook/queue/agent-left/<id>`           | The agent Client leg's Dial action                                     | Handles `DialCallStatus`/`DialBridged`: answer and final status, no-answer fallback, and preservation of hold, park and conference redirects                                                                         |
| `POST /voiceml/webhook/queue/fallback/<id>`             | The signed fallback destination used by the timeout cron               | Returns the stored fallback document, or creates it once; retries replay the exact TwiML without new side effects                                                                                                    |
| `POST /voiceml/webhook/phone/recording/<id>`            | The recording status callback of a browser call's recording            | `204`. Only for a browser leg of this call: notes the recording and its status and duration, and schedules the download when it is completed                                                                         |
| `POST /voiceml/webhook/twilio/app`                      | With `voiceml_twilio_phone`: the TwiML App's address before 19.0.2.0.0 | The same as `/voiceml/webhook/phone/app`                                                                                                                                                                             |

They follow [the common webhook rules](webhooks.md#common-behaviour): `POST` only, the
signature checked first, an empty `403` on any doubt. Each request carries the company's
`AccountSid`. `/voiceml/webhook/call-status` also clears a held or browser call when the
caller's leg completes. It is the TwiML App's status callback as well (`POST`, set by
**Route Browser Calls to Odoo**): it receives the browser legs' own status, which ends
an internal call. The `<Dial>` action of a call to a user,
`/voiceml/webhook/dial/<user>`, writes the dial's status and duration to an internal
call.

## Security

- **The signing key** is readable and writable by system administrators only. It is
  separate from the account API key (on Twilio, the Auth Token) that verifies webhooks.
- **The token** lives one hour, is signed with the key, and reaches only the browser of
  the user it names. The secret is never sent to a browser and never logged.
- **The ticket** is 32 random characters, single-use, and refused after two minutes, on
  replay, or when the calling leg is not the client identity of its user. Only the
  ticket is trusted: the parameters a browser sends with a call are not, so neither the
  destination nor the caller ID is read from them.
- **Browser calls** (`voiceml.phone.call`) hold who is about to call whom and with which
  caller ID. System administrators can read and remove them, in their own companies;
  nobody else reaches the model, and the webhooks work as the superuser. Rows older than
  a day are removed when the next ticket is issued.
- **RPCs.** `voiceml_phone_registration`, `action_browser_call` and the hold and
  transfer actions answer only VoiceML users. `action_browser_call` refuses a caller ID
  that is not validated and of the current company, and falls back to the company
  default. `voiceml_phone_colleagues` answers only VoiceML users, with the name, id,
  status, presence and video availability of colleagues only. `action_browser_transfer`
  and `action_browser_call` check the colleague they are given (active, internal, of the
  current company, a VoiceML user, reachable there and not in Do Not Disturb, not the
  user) whatever the list showed. `voiceml_phone_identify` answers only VoiceML users,
  and names an active internal VoiceML user only from an identity of the same database
  and the current company, with their name and id. `voiceml_phone_dnd` answers only
  VoiceML users and sets only the user's own field. `voiceml_phone_recent` answers only
  VoiceML users, with the calls the user may read as a VoiceML user in the current
  company. The contact search and the caller card read contacts with the user's own
  access rights. `action_browser_recording` and `action_browser_record` answer only
  VoiceML users, for their own live call, with the same checks as hold.
  `action_browser_join` answers only VoiceML users, and checks both calls as hold and
  transfer do: the user's own live browser leg, and their own other line or call in the
  hold queue. `action_browser_park` answers only VoiceML users, for their own live call,
  with the same checks as hold, and only for a slot of the current company.
  `action_browser_pick_up` and `voiceml_phone_parked` answer only VoiceML users, for the
  slots of the current company; any of them may pick up any parked call there. The slot
  list names a contact only to a user who may read it, and otherwise shows the number.
  `action_browser_conference`, `action_browser_conference_state`,
  `action_browser_conference_invite`, `action_browser_conference_remove` and
  `action_browser_conference_leave` answer only the host in the current company.
  `action_browser_conference_accept` and `action_browser_conference_decline` answer only
  the invited user with a fresh, unused invitation. `action_browser_queue_pick_up`
  claims only an agent's waiting entry in the current company;
  `action_browser_queue_dequeue` performs that agent's separate provider request.
  `voiceml_phone_queues` answers only that agent's queues and waiting callers.
  `voiceml_phone_threads`, `voiceml_phone_unread` and `voiceml_phone_thread` answer only
  VoiceML users (`[]`, 0 and `False` otherwise), with the texts the user may read under
  Odoo's access rules on messages, of the current company or of none.
  `voiceml_phone_text` refuses anyone else ("Only VoiceML users can send texts."), and
  posts the text, and creates a contact when it needs one, with the user's own rights.
  `voiceml_phone_card` answers only VoiceML users (`False` otherwise), and reads the
  contact, the calls, the texts and the related records with the user's own access
  rights and record rules: it counts only records the user may read, and offers
  **Create** only on a model the user may create. `voiceml_phone_log_call` refuses
  anyone else ("Only VoiceML users can log calls."), and posts the note, and creates a
  contact when it needs one, with the user's own rights. `voiceml_phone_activities`
  answers only VoiceML users (`[]` otherwise), with their own call activities.
  `voiceml_phone_activity_reschedule` and `voiceml_phone_activity_done` act only on an
  activity assigned to the current user with a type of the **Phonecall** category, with
  the user's own rights; the follow-up to-do is assigned to the user.
- **Conferences** (`voiceml.phone.conference` and
  `voiceml.phone.conference.participant`) are readable and writable by system
  administrators only. The conference RPCs check the VoiceML group, company and host;
  invitation acceptance checks the invitee, company, active room and fresh ticket.
  Ordinary call-control RPCs refuse a leg already in a conference. Ticket redemption
  locks its row before checking and consuming it. Conference callbacks require the
  company signature and match the room name and, once known, provider SID.
- **Conference notifications** (`voiceml_phone/conference`) go to the host and joined
  guests with the authorised snapshot. A pending invitee receives only the conference id
  and host name, never the participant list.
- **Parking notifications** (`voiceml_phone/parked`) carry nothing: the panel reads the
  slots again.
- **Text notifications** (`voiceml_phone/sms`) carry nothing, and go to every internal
  VoiceML user of the company; the panel then asks Odoo, which answers with the texts
  that user may read.
- **Read marks** (`voiceml.sms.read`) are readable and writable by system administrators
  only; the panel's methods write the current user's own marks, in the current company.
- **Browser recordings** (`voiceml.call.recording`) are readable by the VoiceML users
  who may read their call (the record rules go through the call), and by VoiceML
  administrators all of them; the webhook user creates and updates them. A user stops
  only a recording they started; the company's cannot be stopped from the panel.
- **Desktop alerts** name nobody: "Incoming call" and "Open Odoo to answer." only.
- **Practice** sends nothing to the provider and asks Odoo for no token and no ticket:
  its device and calls exist in the page only. Odoo offers it to VoiceML users only.
- **The mini phone** asks Odoo for nothing. Its window is opened by the Odoo tab, holds
  copies of the page's style sheets and the mini phone only, and closes with the call.
- **Several tabs** share the call's state (its status, the caller's name or number, the
  duration, mute and hold, the other line and a call waiting) and the commands of the
  following tabs through a BroadcastChannel, which reaches the tabs of the same browser
  and Odoo address only. Nothing of it goes to Odoo or to the provider, and a following
  tab holds no token.
- **The audio view** sends nothing to Odoo but the **Reconnect** request. The microphone
  test measures the level in the browser and records nothing. The chosen devices' ids
  are kept in the browser's local storage only, and handed to the SDK.
- **A transferred call** is readable by the colleague it was transferred to (the record
  rule on **Transferred To**), as well as by its user.
- **An internal call** is readable by the colleague it rang (the record rule on
  **Colleague**), as well as by its user who placed it.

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

- **Only phone numbers and colleagues can be dialled.** Extensions and feature codes are
  refused as not a valid phone number; a colleague is called by name. The keypad's `*`
  and `#` send tones during a call.
- **One tab of a browser holds the phone.** The audio, the keypad's tones, transfer,
  consult, park, recording, the mini phone and the panel's tabs are in that tab; another
  tab shows the call, answers, rejects, mutes, holds, switches lines and hangs up there,
  and resumes or ends a call in the hold queue. **Use this tab** moves the phone between
  calls, and **Take the call here** a single connected call. Closing the tab with the
  phone ends its call, and the next tab takes the phone. A browser without
  BroadcastChannel or Web Locks registers the phone in every tab, which all ring. Other
  browsers of the user register their own phone and ring as well. See
  [Several tabs](#several-tabs).
- **Hold on Twilio:** one call on hold per user and company, for at most 15 minutes.
  **Consult** is therefore not offered while a call is in the hold queue.
- **Two calls at most in the panel:** the call on screen and one other, waiting or on
  hold. A third call is ignored by the panel and rings the user's phone and their
  browser phone in another browser. See [Two lines](#two-lines).
- **No switching on Twilio.** Twilio's SDK has no hold, so the second line is the hold
  queue: the held call is resumed once the line is free, not switched to.
- **Favourites and preferences are per browser.** The favourites, the muted ringer,
  where calls are placed from, desktop alerts and the chosen audio devices are kept in
  the browser's local storage: another browser, or a cleared storage, starts without
  them.
- **A call from the user's phone is a click-to-call.** It is not on the panel's screen,
  so hold, transfer, consult, park, recording and tones do not apply. Colleagues, and a
  second line beside a call on hold (a consultation, or a number dialled after Hold and
  dial), are still called from the browser.
- **Speaker and ringtone choice depends on the browser.** Where the browser cannot
  choose an audio output, calls and the ringtone play on its default speaker, and only
  the microphone can be chosen.
- **The microphone test tests the microphone only**: its level in the browser, not the
  network or the call's audio path. The **Call check** tests those.
- **Desktop alerts** need the browser's permission, and appear only for a call that
  rings while the Odoo page is hidden.
- **On a call is best effort.** It is read from the call log, and a call whose last
  event went missing counts for four hours after it was logged.
- **The panel's Do Not Disturb lasts an hour.** A longer or shorter time is set in the
  **Do Not Disturb Until** field of the user's preferences.
- **Internal calls are not recorded by Record User Calls**; only the company's
  [browser recording](#recording) records them.
- **Recording has no pause.** Stopping and starting again makes a new recording.
- **The tone is the only notice** of a recording to the other party, and it is not
  offered on Twilio. Nothing is spoken.
- **A recording ends with the browser leg** it records: at hang-up, at a transfer, and
  on Twilio when the call goes to the hold queue, and when the call is parked.
- **Always, on a call answered in the browser,** records from the moment the panel
  reports the answer, not from the provider's answer.
- **An attended transfer stays in one tab.** The call on hold and the consultation must
  be in the same tab.
- **The room of an attended transfer is recorded** only when the caller's number records
  its calls (**Record User Calls**).
- **Parking is per company,** with at most 20 slots, and a parked call waits three
  minutes before it rings the user who parked it. Only the call on screen can be parked;
  a pick-up needs a free screen.
- **A parked call is not recorded** while it waits. Under **Always** the taker's call is
  recorded again from the pick-up.
- **Conversations are bounded.** The panel builds them from the latest 500 texts the
  user may read in the company: at most 30 conversations, each showing its latest 50
  texts. An older conversation, and the unread texts in it, are not shown.
- **Texts before 19.0.2.8.0** are in the conversations when the upgrade could name their
  number (a text received through the webhook from an author with a phone, or a text
  sent with an SMS notification); others stay in the chatter of their records only.
- **A text sent to several numbers at once** joins the conversation of one of them.
- **A reply is posted on the conversation's record** with the user's own rights: a user
  who may read that record but not post on it, or who may not create contacts when a new
  number needs one, is refused by Odoo.
- **Pictures are bounded.** Inbound and outbound media use the same ten-file, 5 MB,
  passive-format rules; outbound pictures also require an MMS-capable sending number
  (see [Picture messages](sms.md#picture-messages-mms)). Text-only SMS is unchanged.
- **The number card is bounded.** Its history is the latest twelve calls and texts, and
  its texts come from the latest 500 texts the user may read, as the conversations do.
  Related records are counted for six models only (leads, sales orders, purchase orders,
  helpdesk tickets, tasks and repair orders), by their `partner_id`.
- **A shared number has no contact on the card.** When several contacts have the number,
  the card names nobody, counts only leads with the number, and offers no **Log a
  call**: log it on the contact itself.
- **The card's counts are read again when a dialog opened from it closes.** A record
  opened in the main view from **Related records** does not refresh the card; closing
  and opening the card does.
- **A call logged by hand is a note.** It makes no call log entry, so it is not in the
  recent calls, the card's history or **VoiceML › Calls**.
- **The Activities tab lists 50 activities at most**, the user's own and of a
  **Phonecall** type only, and is not shown during a call. A follow-up is always a to-do
  for the next day, for the user.
- **Practice is per page and simulates the phone only.** It is not remembered, runs in
  the tab with the phone, and while it is on, calls to the user do not ring this
  browser. Transfer and the attended transfer's join are only described, parking,
  recording and calls from the user's phone are off, and practice calls are never
  logged; no text is sent. Activities and the other records the panel shows stay real.
  See [Practice mode](#practice-mode).
- **The mini phone's own window needs Document Picture-in-Picture**, which
  Chromium-based browsers offer in a secure context. Other browsers, and a browser that
  refuses the window, show the mini phone in the bottom right corner of the page. See
  [Mini phone](#mini-phone).
- **The mini phone's window takes no keyboard tones.** Keys pressed in it do not reach
  the Odoo page; its keypad sends tones. The mini phone shows the call on screen only,
  with mute, hold, tones and hang-up; everything else is in the panel.
- **Video is for colleagues, on VoiceML, and chosen at the start.** It needs a VoiceML
  service that acts on `BypassMedia`; there is no screen sharing, and no choice of
  camera in the panel: the browser's own setting decides. See
  [Video calls](#video-calls).
- **Conferences hold ten participants at most**, including the host. A host who never
  confirms a join is cleaned up after five minutes; an ignored browser invitation
  expires after two minutes. A guest leaves with **Hang up**, while **Leave conference**
  is the host's end-for-everyone action. See [Conferencing](#conferencing).
- **Inbound queues are bounded.** A queue holds 1 to 5000 callers and waits 5 to 600
  seconds. Full queues, inactive queues and queues with no reachable agent take the
  fallback. Agent pickup needs a free screen and is not available in practice. See
  [Inbound queues](#inbound-queues).

## Upgrading to 19.0.2.2.0

Update with `-u voiceml_connector`. The upgrade adds **Do Not Disturb Until** to users
and **Colleague** to calls, and brings the "own calls" record rule of an existing
database to the current domain, so that the colleague an internal call rang may read it.

Then press **Route Browser Calls to Odoo** again in each company with a browser phone.
It sets the TwiML App's status callback. Without it, an internal call whose `<Dial>`
action does not report the end keeps the status it had, short of its final one.

## Upgrading to 19.0.2.0.0

`voiceml_connector` and `voiceml_twilio_phone` are both 19.0.2.0.0. Update with
`-u voiceml_connector,voiceml_twilio_phone` (and `voiceml_crm` when installed). The
upgrade:

- moves the Twilio add-on's settings to the connector's **Browser Phone** fields;
- merges **Ring VoiceML Browser** and **Ring Twilio Browser** into **Ring Browser
  Phone**;
- drops the SIP domain, credential list and credential tables, so no SIP password stays
  in the database, and the old ticket and call-queue tables (SIP domains, credentials
  and extensions are managed again from 19.0.2.38.0, see [SIP](sip.md); the browser
  phone does not use them);
- retires `voiceml_twilio_inbound`, whose work the connector now does. Odoo logs two
  warnings once, that its manifest is missing.

After the upgrade a **VoiceML** company creates a signing key on its account, enters it
with a TwiML App, switches on **Browser Phone** and presses **Route Browser Calls to
Odoo**. Until then its users have click-to-call by callback.

A **Twilio** company keeps working: its TwiML App's old address,
`/voiceml/webhook/twilio/app`, is still answered by `voiceml_twilio_phone`. Pressing
**Route Browser Calls to Odoo** moves the app to the new address.

Favourites move with the user: the upgrade records the browser key the SIP phone kept
them under, and each browser that kept some moves them to the browser phone's own key
the first time it signs in, then deletes the old one. Twilio favourites keep their key.

## Verification

Covered by tests under both provider profiles:

- **Sign-in and calling:** the token and its claims, whether the user has a phone of
  their own, practice offered to every VoiceML user, the dial and resume tickets and
  their refusals, every webhook route, the identity check, a call logged once and the
  CRM record written once.
- **Hold and transfer:** hold and resume in the hold queue, a hold that runs out, a
  party who hangs up on hold, transfer of a live and of a held call to a number,
  attended transfer from the hold queue and in the call to a colleague (the room, the
  call log, the room's recording and the colleague's control of the caller), a transfer
  that fails at either move, one nobody answers, a transfer of an inbound call to a
  colleague with its recording, call log and voicemail notice, who can take a transfer,
  hold and resume in the call, and a refused hold change.
- **Ringing and the log:** the browser ringing with the phone and its company scope, the
  recent calls and their outcomes, and the **Missed** mark set by a user's and a ring
  group's dial action.
- **Colleagues:** a call to a colleague (its checks, routing, log, status and recent
  lines on both sides), the colleague named from a browser identity, Do Not Disturb and
  a colleague on a call.
- **Recording:** on demand with several recordings per call, the request sent to the
  provider with the tone only on VoiceML, the status callback and the download, who may
  read the recordings, a refusal under **Off**, **Always** at the dial and on an
  answered inbound call, and a call the number records.
- **Parking:** the company's slots and their limit, the queue the other party is moved
  to, a taken slot, the slot list and who may see the contact's name, the first pick-up
  winning, the taker's control and call log, the chatter notes, a parked call nobody
  picks up ringing the user who parked it, and a party who hangs up while parked.
- **Texts:** a received text tagged and announced to the company's VoiceML users, the
  conversation with the contact's name and its unread count, read for one user only, a
  reply sent to the number and posted on the conversation's record, a text to a new
  number making a contact, and the refusals (an empty or too long text, an invalid
  number, a user without VoiceML access).
- **The number card:** the contact and its email, the history of the calls the user may
  read, a shared number naming nobody, the leads counted being those the user may read,
  a user without VoiceML access, and an invalid number.
- **Calls logged by hand and activities:** logging on the contact or on a new contact
  for an unknown number, and the refusals of a direction, a result or minutes out of
  range; only the user's own activities of the **Call** type, overdue and upcoming, the
  type's name without a summary, the record's number, a reschedule and a refused date,
  done with the call's summary and a follow-up to-do, and the refusal of a to-do or a
  wrong id.

The panel is also covered in a real browser:

- **Search, favourites and the frame:** the contact and colleague search and Enter,
  colleague favourites, the tabs, the recent calls and calling a colleague back, the
  caller card and a colleague's call, Do Not Disturb, keyboard tones, the systray
  hang-up, the ringer, desktop alerts and the call errors.
- **Two lines:** a waiting call declined, ended by its caller and ringing on screen once
  the call on screen ends; hold and answer on VoiceML and on Twilio; hold and dial;
  switching lines and ending either one.
- **Attended transfer:** consulting a number and transferring the call on hold to it,
  hanging up a consultation and the caller coming back off hold, a consultation that
  cannot be placed, and on Twilio a transfer the caller cannot follow and the resume
  from the queue.
- **Parking:** parking a call in a free slot and the browser leaving it, picking one up
  from the **Parked** tab as it follows the server, and no tab or button without slots.
- **Messages:** the **Messages** tab and its unread badges, opening a conversation and
  sending a reply, texting a number typed in the dial field, a new text announced, and
  texting the caller during a call with the conversation staying after it.
- **The number card and activities:** the card opened from the caller card, its history
  and related records, no **Call** during a call, no **Create** without the right,
  logging a call by hand; the activity filters and their counts, **Call** disabled
  without a number, a reschedule, done with the call's summary, and a lead's activity
  calling with the lead as the call's record.
- **Calls from the user's phone:** the choice and its notice kept in the browser, a
  number from the keypad placed by callback with no browser call, the **Call** button
  left to its own callback, a colleague still called from the browser, and no choice for
  a user without a phone of their own.
- **Recording and practice:** the record button (start, stop, the company's recording,
  no button under **Off**); the icon and **Practice** in a company without a browser
  phone, an outgoing practice call answered and held, a transfer that only says what
  would happen, a simulated incoming call answered, leaving practice, practice refused
  during a call, the real device released in a company with a phone, a practice call
  placed without a ticket and the real phone signed in again.
- **The mini phone:** a call shrunk to the corner of the page, its mute and keypad
  tones, back to the panel with the call going on, and a hang-up from it; with a
  stand-in for Document Picture-in-Picture, the 280 × 160 window with the page's styles,
  a button pressed in it, the window closed by the user bringing the panel back, and the
  window closing with the call.
- **Audio and several tabs:** devices chosen and kept for the next sign-in, a browser
  that cannot choose an output, unnamed devices, a refused microphone test, reconnect
  held back during a call and an unplugged device; two panels in one page with a
  stand-in for Web Locks, where only the first registers a device, a **Call** button in
  the second is dialled through the first, a number that cannot be formatted is left to
  the callback, the call's state is shown in the second with mute and hang-up from it,
  **Use this tab** is refused during a call, the first tab's practice is shown in the
  second and its **Call** button is not dialled through it, moving the phone between
  calls releases the first tab's device and ends its practice, and a call ringing in the
  first opens the second panel and is answered from it.

Conferencing is covered by the server regressions and by browser tests for starting and
rejoining with a ticket, a late old-leg event, explicit hang-up cancellation, a failed
rejoin keeping room-level controls, participant refresh and removal, number and
colleague invites, leaving, registration invitations and second-line guards, guest
snapshots and cleanup, and practice refusal.

Video calls are covered by server tests for who may place one, the TwiML and the refused
recording, and by browser tests on the bundled SDK with a stand-in for the wire and the
camera: start after the answer, retry, refusal, a blocked camera, hold, the end of the
call and the called side.

Inbound queues are covered by tests for enqueue and position, timeout, abandon, full and
no-agent fallback, call-specific pickup and retry races, control-before-callback
linking, late callbacks, fallback-user controls, existing call controls, and cron
dequeue to the signed fallback. The mini phone's window has been tested with a stand-in
only, not in a browser's own Picture-in-Picture window, and several tabs have been
tested in one page only, not in real browser tabs.

## SDK features the phone does not use

The panel uses the part of the VoiceML RTC SDK 0.6.0 that fits a phone in an Odoo page.
What it leaves out, and why:

| SDK feature                                                                                                                     | Instead, or why not                                                                                                                                                                  |
| ------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Text messages: `device.messages`                                                                                                | Texts go through the provider's REST API and Odoo's webhook, which log them in Odoo. See [Messages](#messages)                                                                       |
| `consult()`, `cancelConsult()`, `completeConsultTransfer()`, `startThreeWay()`                                                  | Odoo moves the other party's leg through the REST API, which keeps the call log and the user's rights. See [Attended transfer](#attended-transfer) and [Conferencing](#conferencing) |
| `handoffCall()`, `connectToken`, `handoffMedia()`                                                                               | Another tab takes a call over through the hold queue. See [Taking a call to another tab](#taking-a-call-to-another-tab)                                                              |
| Screen sharing and meeting handoff: `device.meeting`                                                                            | The SDK reports both as unsupported                                                                                                                                                  |
| Choice of camera: `device.meeting.selectCamera()`                                                                               | The browser's own setting decides. See [Video calls](#video-calls)                                                                                                                   |
| Push: `handlePushNotification()`, `declinePushCall()`, `incomingPush`                                                           | For mobile and desktop apps. The browser phone rings in an open Odoo page                                                                                                            |
| Custom transports, credential resolvers and WebRTC overrides                                                                    | The built-in SIP transport and access tokens are used. Only the tests replace the transport                                                                                          |
| Audio processors: `device.audio.addProcessor()`                                                                                 | The panel does not change the sound                                                                                                                                                  |
| Low-level WebRTC and network options: `rtcConfiguration`, `iceServers`, `codecPreferences`, `maxAverageBitrate`, `dscp`, `edge` | The SDK's defaults apply. No TURN server can be set in Odoo; see [Network](#network)                                                                                                 |
| `sample` and `volume` events                                                                                                    | The panel shows the SDK's quality warnings only, and keeps no measurements. See [Call quality](#call-quality)                                                                        |

The [contract tests](development.md) check the features that are used against the
bundled SDK. Review this list when the bundle is updated.

## Sources

- [VoiceML RTC SDK](https://github.com/voicetel/voiceml-rtc-sdk), README and CHANGELOG
  up to version 0.6.0: the `Device` and `Call` API, `call.hold()`, the access token, the
  signalling domain and `wss://<domain>:8443`, network and TURN, error codes.
- Twilio: [The `<Conference>` noun](https://www.twilio.com/docs/voice/twiml/conference),
  its status callback events and participant labels, and the
  [Conference Participant resource](https://www.twilio.com/docs/voice/api/conference-participant-resource).
- Twilio: [Voice JavaScript SDK](https://www.twilio.com/docs/voice/sdks/javascript),
  [`Twilio.Device`](https://www.twilio.com/docs/voice/sdks/javascript/twiliodevice),
  [`Twilio.Call`](https://www.twilio.com/docs/voice/sdks/javascript/twiliocall) and
  [Access tokens](https://www.twilio.com/docs/iam/access-tokens).
- TwiML [`<Dial>`](https://www.twilio.com/docs/voice/twiml/dial),
  [`<Number>`](https://www.twilio.com/docs/voice/twiml/number),
  [`<Client>`](https://www.twilio.com/docs/voice/twiml/client),
  [`<Conference>`](https://www.twilio.com/docs/voice/twiml/conference),
  [`<Enqueue>`](https://www.twilio.com/docs/voice/twiml/enqueue) and
  [`<Queue>`](https://www.twilio.com/docs/voice/twiml/queue).
- [Modify calls in progress](https://www.twilio.com/docs/voice/tutorials/how-to-modify-calls-in-progress).
