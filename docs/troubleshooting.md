# Troubleshooting

For the operator, and for the user with a problem. Before:
[Configuration](configuration.md). Next: [Known limitations](limitations.md).

Start with the symptom. Each entry gives the likely causes in the order worth checking.

## Where to look

| Source                                       | What it shows                                                 |
| -------------------------------------------- | ------------------------------------------------------------- |
| The provider's console                       | Each webhook request and the HTTP status Odoo answered        |
| Odoo's server log                            | Warnings from `odoo.addons.voiceml_connector`, and tracebacks |
| The relay's standard error                   | One JSON line per warning or error                            |
| **VoiceML › Calls**                          | Whether a call was logged, its status and its agent outcome   |
| **Settings › Technical › Scheduled Actions** | When the nine VoiceML jobs last ran                           |
| The browser's developer console              | Registration and connection errors of the browser phone's SDK |

## Webhooks

### Every webhook answers 403

The signature check failed. The response is deliberately empty.

1. **The base URL.** `web.base.url` must be exactly the public address the provider
   calls, starting with `https://`. If it shows `http://` or an internal name, fix it
   and set `web.base.url.freeze` to `True`.
2. **The proxy.** The provider signs the URL it requested. A proxy that changes the path
   or drops the query string breaks the signature.
3. **The key.** The API key in **Settings › VoiceML** must be the key the provider signs
   with. On Twilio that is the Auth Token, not an API key secret.
4. **The account.** The request's `AccountSid` must equal the company's Account SID. A
   request from another account, or a sub-account, is refused.

### A webhook answers 404

The module is not installed in the database that received the request, or the request
reached a different database. With several databases, make sure the provider's hostname
selects the right one (`dbfilter`).

### A caller is hung up on by an app

A call-flow app failed during the call. Odoo's log has "App _id_ failed" with the error.
Fix the template, snippet or method.

### A webhook answers 500

A handler raised an error it did not expect. Look for the traceback in Odoo's log. If it
says the provider profile is invalid, the log names the file and the problem.

### A webhook answers 405

The request was not a `POST`. Every provider webhook (`/voiceml/webhook/...`) accepts
`POST` only; set the method to `POST` in the provider's console, or save the number
again to push it. The picture-message files under `/voiceml/media/...` are fetched with
`GET`.

### A webhook answers 503

The request met another request working on the same record, or a temporary download
failure of a received picture. Nothing was decided, and the provider retries. If it
keeps answering `503`, look in Odoo's log.

### Saving a number fails

| Message                                                | Cause                                                                |
| ------------------------------------------------------ | -------------------------------------------------------------------- |
| Odoo's base URL must use https for the voice provider. | `web.base.url` is not `https://`                                     |
| Set the Account SID and API key first.                 | The account is not configured                                        |
| The provider rejected the Account SID or API key.      | Wrong credentials, or the wrong provider or API host                 |
| Could not reach the provider; check the API host.      | Odoo cannot reach the API host                                       |
| Route a number to one destination only.                | More than one of user, app, agent, menu, queue and ring group is set |
| A ring group has at most 10 members.                   | Remove members, or split the group over two numbers                  |
| Open and close hours are 0 to 24.                      | A business-hours value is out of range                               |

## Calls

### The number says "Sorry, this number cannot take calls right now."

The number has no destination, or the `To` number in the request is not one of the
company's synced numbers, or the number's user is archived, not an internal user, or not
a member of the number's company. Open the number and set a destination; press **Sync
Account** if the number is missing.

### The user's phone does not ring

1. Check **VoiceML Phone** for forwarding. For browser calls, check **Ring Browser
   Phone** in the number's company and that the user's phone shows **Ready**; see
   [Incoming calls do not ring the browser](#incoming-calls-do-not-ring-the-browser).
2. The number is in a form the provider will not dial; it must be E.164.
3. The provider refuses the destination (geographic permissions, an unverified number on
   a trial account). Check the provider's console.
4. The number has **Answer Within Hours** on and the call came outside the schedule. The
   caller then hears the closed message, or reaches voicemail.

### The caller hears the closed message during opening hours

Check the number's **Timezone** and the day's hours. Equal opening and closing hours
mean closed all day. A closing hour earlier than the opening hour means the day runs
past midnight. Then look at the number's **Holidays**: a date there closes the day, or
opens it only between the holiday's own hours.

### A menu says "Sorry, this option is not available."

The option leads to a menu of another company: open the menu and choose a submenu of the
same company. Or the option's user is archived, not an internal user, or not a member of
the menu's company: choose another user.

### The user answers but is never connected

With **Screen Calls** on, the user must press **1** within ten seconds. If they hear no
prompt, check that `/voiceml/webhook/screen/<id>` answers `200` in the provider's
console.

### A caller is cut off instead of reaching voicemail

Voicemail is offered when the dial ends as `no-answer`, `busy` or `failed`, or when the
provider reports `DialBridged=false`. Check the parameters of the request to
`/voiceml/webhook/dial/<id>` (for a ring group, `/voiceml/webhook/ring/dial/<id>`) in
the provider's console.

### Calls are not logged, or stay "Queued"

The status callback is not arriving. Open the number and save it again to push the
callback URL, then check the provider's console for requests to
`/voiceml/webhook/call-status`. Click-to-call calls stay Queued until they end, because
only the final status is requested for them.

### Click-to-call does nothing or shows an error

See the table in the [User guide](user-guide.md#by-callback). If the user's phone rings
but the destination never does, the user did not press 1, or the caller ID is not valid
for the account. A user with a registered browser phone is not called back: the call is
placed from the browser, unless the user chose to place their calls from their phone in
the panel.

## The browser phone

The browser phone works the same way on both providers; on a Twilio company it needs the
optional `voiceml_twilio_phone` add-on. How it works is described in
[Browser phone](browser-phone.md), and its settings in
[Configuration](configuration.md#7-the-browser-phone).

### There is no phone icon

The icon appears for every internal user with the VoiceML / User group, also in a
company whose browser phone is not set up (there the panel offers only
[practice](browser-phone.md#practice-mode)). A user without the icon lacks the group, or
is not an internal user. The phone's registration is read once per page: the user
reloads the page after a change.

### The panel says "The browser phone is not set up."

To set the phone up from the start, follow
[Setting it up, in order](configuration.md#setting-it-up-in-order). The icon is there,
but the company's phone cannot sign in. Check, in the company the user is working in:

1. **Settings › VoiceML › Browser Phone** has **Browser Phone** switched on, a **Signing
   Key SID**, a **Signing Key Secret** and a **TwiML App SID**, and the company has its
   Account SID.
2. Odoo's base URL is `https://`.
3. On a Twilio company, `voiceml_twilio_phone` is installed: the connector has no Twilio
   SDK of its own. Install **VoiceML/TwiML Phone**.

Until then **Call** places a click-to-call by callback, and the panel's **Practice**
button starts a simulated phone. The message also appears when the browser phone was
switched off, or its settings were cleared, while the page was open, and after **Leave
practice** in a company without a browser phone.

### A call is missing from the call log, or reached nobody

A call placed or answered while the panel shows "Practice: calls are simulated and reach
nobody. Nothing is logged." (and the phone icon a **Practice** badge) is a practice
call: it is never logged and never reaches the provider. Press **Leave practice** to use
the real phone. Practice ends by itself when the page is reloaded. While a tab is in
practice, calls to the user do not ring that browser; they ring the user's phone. The
other tabs of the browser say "The tab with the phone is practising: calls to you do not
ring in this browser.", and a **Call** button pressed in one of them places a real
click-to-call by callback.

### The phone shows "Sign-in refused"

The message is "The phone server refused this browser's sign-in. Ask an administrator to
check the browser phone settings, then retry." The provider refused the access token,
with one of the errors 20101, 31201, 31202, 31203 or 31207. The
[browser phone setup procedure](configuration.md#setting-it-up-in-order) shows how these
settings are entered and routed. Check, in order:

1. **Signing Key SID** and **Signing Key Secret** are one signing key of the company's
   own account: not a key of another account, and not the account's API key or Auth
   Token. A secret that does not belong to the SID fails the token's signature.
2. The **TwiML App SID** is an application of the same account.
3. The company's **Account SID** is the account the key belongs to.

Then press **Retry** in the phone: it fetches a new token. An expired token (error
20104, for example after the computer slept) is not this case; the phone renews it by
itself.

### The phone stays "Offline"

The phone lost its connection to the provider. A notice says "The phone went offline. It
reconnects by itself.", and the SDK does: the phone shows **Offline** until it is
registered again. If it stays offline:

1. With VoiceTel, the browser must reach VoiceTel's VoiceML edge over secure WebSocket
   on TCP port 8443. With Twilio, it must reach the endpoints listed in Twilio's network
   connectivity documentation.
2. The browser's developer console shows the SDK's connection errors.
3. **Reconnect** in the audio view (the sliders icon) signs the phone in again with a
   new token, without reloading the page. It is disabled while a call is on screen.

### Calls from the browser hang up at once

The provider asked the TwiML App's Voice URL what to do, and either it did not reach
this Odoo or Odoo answered with a hang-up.

1. **The TwiML App is not routed to Odoo.** Press **Route Browser Calls to Odoo**. The
   app's Voice URL must be `<base URL>/voiceml/webhook/phone/app`, requested with
   `POST`. The provider's console shows the request and Odoo's answer; a `403` there is
   the signature problem described under [Webhooks](#every-webhook-answers-403).
2. **The ticket was refused.** Odoo's log then has "Browser call _Call SID_ refused". A
   ticket is used once and lives two minutes, and the call must come from
   `client:<identity>` of the user it was issued to. Placing the call again issues a new
   ticket.
3. **The caller ID.** A user needs a validated **Outgoing Caller ID** of the company, or
   the company needs a default caller ID. Without one the call is refused before it
   starts, with "Sync a number, choose a caller ID and use an https base URL first."
   Check too that the provider accepts that caller ID for the destination.

### A call fails with a notice

The panel names the SDK's error when it can:

| Notice                                                                                        | SDK error | Check                                                                                                                           |
| --------------------------------------------------------------------------------------------- | --------- | ------------------------------------------------------------------------------------------------------------------------------- |
| The browser refused the microphone. Allow it for this site, then call again.                  | 31401     | The site's microphone permission in the browser, and any policy that blocks it                                                  |
| No microphone could be used. Check that one is connected and not used by another application. | 31402     | A microphone is connected, selected in the operating system, and not held by another application                                |
| The connection to the phone server timed out. Check the network or the firewall.              | 31003     | The browser reaches the provider; see [The phone stays "Offline"](#the-phone-stays-offline)                                     |
| The connection to the phone server was lost. Check the network or the firewall.               | 31005     | The same; also a proxy or firewall that closes long-lived WebSocket connections                                                 |
| The call's audio could not be connected. The network may block it: check the firewall.        | 53405     | The media path; see [There is no audio](#there-is-no-audio)                                                                     |
| The phone could not complete the call.                                                        | Any other | The browser's developer console shows the SDK's error. A call refused by Odoo before it starts shows Odoo's own message instead |

**"Connection lost. Reconnecting…" keeps coming back.** The browser loses its connection
to the provider during calls. Check the Wi-Fi or VPN first, then a proxy or firewall
that closes long-lived WebSocket connections or idle UDP flows.

### Incoming calls do not ring the browser

1. **Ring Browser Phone** is set per company: check it on the user's **VoiceML** tab
   with the number's company selected.
2. The user is an active internal user with the VoiceML / User group, and the company's
   browser phone is set up.
3. The user has an Odoo tab open, and the phone shows **Ready**. With several tabs, the
   one with the phone rings and the others say "The phone is in another tab."; see
   [The panel says "The phone is in another tab."](#the-panel-says-the-phone-is-in-another-tab)
4. The browser is allowed to use the microphone.
5. A panel that is on a call offers a new call as a call waiting; see
   [A second call does not ring](#a-second-call-does-not-ring). A panel that is
   dialling, or whose call is not connected yet, ignores it, so the user's phone keeps
   ringing.
6. **Do Not Disturb** is not on: the minus-circle button in the panel's header is not
   red, the panel does not show "Do not disturb: nothing rings you.", and **Do Not
   Disturb Until** in the user's preferences is empty or past. While it is on, calls to
   the user go to their voicemail and nothing rings.
7. Everything under [The user's phone does not ring](#the-users-phone-does-not-ring)
   applies as well: business hours, screening and the ring timeout.

### A second call does not ring

A call that comes in during a call is shown in the panel as "Also calling: _name or
number_" with **Hold and answer** and **Decline**; see
[Browser phone](browser-phone.md#a-call-waiting).

1. The panel opens for a waiting call and the systray icon shows the bell; a desktop
   alert appears only while the Odoo page is hidden.
2. The panel holds two calls at most. With a call already waiting, or a call shown as
   "On hold: …" beside the call on screen, a third call is ignored: it rings the user's
   phone, and their browser phone in another browser.
3. The call on screen must be connected. While it still rings, dials or ends, a new call
   is ignored.
4. **Do Not Disturb** is not on, and everything under
   [Incoming calls do not ring the browser](#incoming-calls-do-not-ring-the-browser)
   holds.

**Hold and answer does nothing**, and a notice shows: the hold was refused, and the
second call keeps waiting. On Twilio "You already have a call on hold." means a call is
already in the hold queue: end it or decline the second call. "The other party did not
accept the hold change." means, with VoiceTel, that the platform refused the hold.

**Switch is disabled** while the call on screen is not connected yet, or while a hold
change is in progress. **Switch** and **Hold and dial** are VoiceTel only: with Twilio
the second line is the hold queue, whose **Resume** is enabled once no call is on
screen.

### The panel opens but no ringtone plays

The ringer is muted: the bell in the panel's header is crossed out. Press it. The
setting is kept per user in each browser, so another browser can ring while this one is
muted. The ringtone plays through the **Ringtone** device of the
[audio view](#the-wrong-microphone-or-speaker-is-used), or the browser's default output
where the browser cannot choose one; check the system volume and that device.

### No desktop alert for an incoming call

1. Alerts are on: the screen icon in the panel's header is highlighted. They are kept
   per user in each browser.
2. The browser allows notifications for the site. "The browser does not allow desktop
   alerts for this site. Allow them in the site settings." means it does not: allow them
   in the site settings, then press the icon again. The operating system may also block
   or silence the browser's notifications.
3. "This browser cannot show desktop alerts." means the browser has no notifications, or
   does not offer them on this page.
4. An alert appears only when the call starts ringing while the Odoo page is hidden:
   another tab in front, or the window minimised. A call to a page on screen opens the
   panel without an alert.

### A contact is not found from the dial field

The search starts with a letter, or with three digits, after a short pause in typing. It
lists contacts that have a phone number and that the user may read, at most eight: type
more of the name or the number to narrow it. "Could not load contacts." means the search
failed, for example because the connection to Odoo was lost.

### A colleague is not found, or cannot be called

Colleagues are found by name only, not by number, and are listed above the contacts, at
most 15: type more of the name to narrow it. Only active internal users of the current
company with the VoiceML / User group are listed. The status beside a name says whether
they can be called; with Do not disturb or No phone, their button is disabled:

| Status         | Cause                                                                                                                      |
| -------------- | -------------------------------------------------------------------------------------------------------------------------- |
| Do not disturb | Their **Do Not Disturb Until** is in the future. They can be called again once it passes or they turn it off               |
| No phone       | They have neither a **VoiceML Phone** nor **Ring Browser Phone** in this company (with the company's browser phone set up) |
| On a call      | They can still be called; the call is offered as a call waiting, and rings their phone, as any call to them would          |

"On a call" is read from the call log: a call of theirs **In Progress**, logged within
the last four hours. A call whose last event went missing keeps showing them on a call
until then.

"This colleague cannot take a call right now." after picking a colleague means Odoo
checked again and the colleague can no longer be rung: archived, no longer a VoiceML
user or a member of the company, no phone, or Do Not Disturb. Nothing was called.

### There is no Video call button

The camera button beside a colleague is shown only when all of these hold:

1. The company's **Voice Provider** is **VoiceTel**. Twilio has no video calls.
2. **Video Calls Between Colleagues** is on in **Settings › VoiceML › Browser Phone**,
   and the company's browser phone is set up. The phone reads it when the page loads:
   reload.
3. **Record Browser Calls** is not **Always**: a recorded call has no video.
4. The colleague has **Ring Browser Phone** in this company and can be called (not Do
   not disturb), the panel is not in practice and not on a call, and the browser
   supports video.

"The browser blocks the camera for this site." means the camera permission is blocked:
allow it in the browser's site settings, then turn the camera on again. The call itself
goes on.

### A call to a colleague stays "In Progress" or "Queued"

The call log takes an internal call's final status from its `<Dial>` action and from the
TwiML App's status callback. Press **Route Browser Calls to Odoo**: since 19.0.2.2.0 it
also sets the app's status callback to `<base URL>/voiceml/webhook/call-status`
(`POST`). The provider's console shows the app's status callback and the requests made
to it. Any call still without a final status 15 minutes after it was logged is read from
the provider by "VoiceML: read unfinished call statuses" (every 10 minutes, for a day).

### A call shows a number instead of the contact's name

The caller card names a contact only when exactly one contact the user may read has the
number in E.164 form. A number that several contacts share names nobody. The recent
calls show the contact of the call log entry, which is matched by its own rule.

### Hold and transfer

| Message                                                           | Cause                                                                                                                                                                                                                                                                                                                                    |
| ----------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| This call cannot be controlled from here.                         | On an incoming call Odoo checks the browser leg with the provider: it must be in the company's account, ring this user's client identity, be in progress and have a parent call. It did not, and Odoo's log has "Browser leg _Call SID_ refused for call control". A user controls only their own calls.                                 |
| The call is not connected yet.                                    | Odoo does not know the other party's leg yet. Wait until the call is answered, then try again.                                                                                                                                                                                                                                           |
| This call has ended.                                              | The call finished before the request reached Odoo                                                                                                                                                                                                                                                                                        |
| The other party did not accept the hold change.                   | With VoiceTel, where the call is held in the call: the platform refused the hold or the resume. The call stays as it was, held or not; press **Hold** again to retry.                                                                                                                                                                    |
| You already have a call on hold.                                  | With Twilio: one call can be in the hold queue per user and company, also for **Hold and answer**. Resume or end it first.                                                                                                                                                                                                               |
| Your calls are busy. Try again in a moment.                       | Two of your calls were put on hold at the same moment, from two tabs, or two transfers or joins of the same call were started at once. Try again: one call can be on hold.                                                                                                                                                               |
| This call is no longer on hold.                                   | With Twilio: the held party hung up, another tab resumed the call, or the hold lasted 15 minutes and the party left it: a caller is offered the user's voicemail, a party Odoo called hears a goodbye                                                                                                                                    |
| Enter the number to transfer to.                                  | The entry is empty or is not a phone number                                                                                                                                                                                                                                                                                              |
| This colleague cannot take a call right now.                      | The colleague picked for a transfer can no longer be rung in the current company: they are archived, no longer a VoiceML user or a member of the company, have neither a VoiceML Phone nor **Ring Browser Phone** (with the company's browser phone set up), or have Do Not Disturb on. Nothing was transferred; pick another colleague. |
| Could not load colleagues.                                        | The colleague search failed, for example because the connection to Odoo was lost. Search again.                                                                                                                                                                                                                                          |
| Enter the number to consult.                                      | **Consult first, then transfer** was pressed with an empty field or one that is not a phone number                                                                                                                                                                                                                                       |
| Choose the call to transfer to.                                   | The call on hold and the call on screen are the same call. Transfer the call on hold to another call                                                                                                                                                                                                                                     |
| The provider refused the request: …                               | For a **Transfer** from the "On hold" banner: the provider refused to move the consulted party. Nothing changed; both calls are as they were                                                                                                                                                                                             |
| The transfer could not be completed: the call on hold comes back. | The consulted party was moved, but the caller on hold could not follow. The consulted party heard "The transfer could not be completed." and was hung up; Odoo's log has "The caller of browser call _id_ was not transferred". The caller stays on hold and comes back when the consultation ends                                       |
| The call on hold could not be resumed: press Resume.              | With Twilio: a consultation ended and the panel could not bring the caller back from the hold queue. Press **Resume** in the "On hold" banner; if the caller hung up meanwhile, the banner goes                                                                                                                                          |

"The call was transferred." means the other party was sent on to the number or the
colleague, and your leg has ended.

"No colleague found." in the colleague list means that no active VoiceML user of the
current company other than you matches the name searched for. The list shows at most 15
names with their status, and a colleague who cannot take a call (Do not disturb, no
phone) cannot be chosen: type part of a name to find someone further down. The dial
field's search shows the same colleagues with their status; see
[A colleague is not found, or cannot be called](#a-colleague-is-not-found-or-cannot-be-called).

A transferred party who hears "The person you were transferred to is not available." was
sent to a number that was busy, did not answer, failed, or answered without the call
being bridged. A caller who called in is then offered the voicemail of the user who
transferred them; a person who was called from the browser phone hears "Goodbye." and
the call ends. A colleague who does not answer a transfer is handled like any missed
call to them: their voicemail and a missed-call notice.

With VoiceTel a hold is done in the call, without Odoo's server: the first three
messages can then come only from a transfer. Pressing **Hold** with VoiceTel keeps the
held call on screen; to place a second call meanwhile, use **Hold and dial** instead.

### Attended transfer

- **There is no Consult button.** It is shown only during a connected call while the
  second line is free: no other line with VoiceTel, no call in the hold queue with
  Twilio (the queue holds one call), and no waiting call. End or resume the call on hold
  first, or decline the waiting call. In the **Transfer to a colleague** list,
  **Consult** is disabled for a colleague who cannot be rung.
- **There is no Transfer button in the "On hold" banner.** It is shown only while the
  call on screen is connected and no request is in progress. With no call on screen,
  there is nothing to transfer to: the banner offers **Resume**.
- **The caller does not come back after the consultation.** Only a call that **Consult**
  put on hold, or one whose transfer failed, comes back by itself; a call held with
  **Hold**, **Hold and answer** or **Hold and dial** waits for **Resume** (with
  VoiceTel, **Hold** once it is back on screen). The consultation must also have been
  placed from the tab that holds the call, which is the tab with the phone. On Twilio, a
  resume that fails shows "The call on hold could not be resumed: press Resume."
- **The two parties were joined, then both calls ended.** The room ends when either one
  hangs up, by design.

The messages are in [Hold and transfer](#hold-and-transfer).

### Conferencing

- **There is no Start a conference button.** It is offered only during a connected,
  ordinary call with no other line, no call in the hold queue and no call waiting, and
  not in practice. Finish or resume the other call first. A following tab shows the
  conference label, but participant controls are in the tab with the phone.
- **The old call ended when the conference started.** That is expected: your browser
  joins the room with a new call and the first one ends. If the new call cannot connect,
  use **Refresh conference** or **Leave conference** in the room the panel has kept.
- **A conference ended when somebody hung up.** The host's departure ends the room for
  everyone. A guest's **Hang up** leaves only that guest; it does not end the room.
- **An invitation expired or a participant disappeared.** Browser invitations live for
  two minutes and are single-use. Finished participants leave the live list; ignored
  invitations release their place even if the invitee never opens the panel.
- **The other person waited after your call into the room failed.** A room the host
  never joins is closed after five minutes. A room you have already joined is not
  touched by that deadline.
- **Hold, transfer, parking or recording is unavailable.** These controls are off while
  you are in a conference. Use the conference section's participant and leave controls.

| Message                                                    | Cause                                                                                                         |
| ---------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| This call is already in a conference.                      | The call has already been moved into a room; use its conference section rather than starting another          |
| This call is in a conference; use its conference controls. | Hold, transfer, parking, recording or another ordinary call-control action was requested for a conference leg |
| You cannot control this conference.                        | The current user is not the host in this company                                                              |
| This conference has ended.                                 | The host left, the room ended, or its cleanup completed                                                       |
| This conference invitation has expired.                    | The two-minute ticket elapsed, was used, was declined, or the room ended                                      |
| A conference has at most 10 participants.                  | The room is full; remove a participant or wait for an invitation to expire                                    |
| The conference is not connected yet.                       | The provider has not materialised the room or returned its participant list yet; refresh after the legs join  |
| The host leaves the conference instead.                    | **Remove** cannot remove the host; use **Leave conference** to end the room                                   |
| Practice: conferences are not available.                   | Practice simulates a phone only and never creates a real provider room                                        |

### Inbound queues

- **There is no Queues tab.** You must be an agent of an active queue in the current
  company, and the phone must be ready. The tab is shown only when no call is on screen.
- **Pick up is disabled.** Another call or pickup is in progress, the selected agent is
  already ringing, the phone is not ready, or the panel is in practice. A following tab
  leaves pickup and audio in the tab with the phone.
- **Another agent received the call.** The first agent to press **Pick up** gets the
  caller, and the entry is locked while that agent's browser rings. If your own pick-up
  failed, press **Pick up** again: a pick-up that already went through is not repeated.
  A pick-up that never reached the provider (the tab was closed, the network dropped) is
  given up after 45 seconds, or at once when that agent turned on Do Not Disturb; then
  anyone can pick the caller up.
- **The caller left the queue.** The caller hung up (abandoned), the queue timeout
  elapsed, the queue filled, or no agent was reachable. Check the optional fallback user
  and the number's schedule, screening and voicemail settings.
- **A caller waited after the timeout.** A check runs every minute: it removes callers
  who have hung up and sends the others to the fallback, so a caller can wait up to a
  minute past the timeout. A caller whose agent is already ringing is left alone. If the
  provider cannot be reached, the check tries again rather than ending a call that may
  still be live.
- **A retry seems to have created a second entry or rung the fallback twice.** When the
  provider sends the same request again, Odoo returns the same answer and does not
  create another queue entry, another fallback call or another log entry. Two entries
  mean two calls: compare their times and callers in **VoiceML › Calls**.

| Message                                                     | Cause                                                                                                                                                                                                         |
| ----------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| You are not an agent of this queue.                         | The current user is not in the queue's agent list                                                                                                                                                             |
| This call is no longer waiting.                             | It was picked up, abandoned, timed out, or the entry no longer exists                                                                                                                                         |
| The provider could not dequeue this call. Retry the pickup. | A member 404 had no stored agent document proving an earlier dequeue; retry, and preserve any fallback                                                                                                        |
| Another agent is picking up this call.                      | The selected agent is already ringing; the first agent wins. A pick-up that never reached the provider is given up after 45 seconds                                                                           |
| This agent cannot take a browser call.                      | The agent lacks Ring Browser Phone in the queue's company, has Do Not Disturb on, is archived, is not a member of the company or lacks the VoiceML / User group, or the company's browser phone is not set up |
| The browser phone is not set up.                            | Complete the company's browser-phone settings before picking up                                                                                                                                               |
| Practice: queue calls are real.                             | Practice cannot pick up a real inbound queue call                                                                                                                                                             |
| A queue holds 1 to 5000 callers.                            | **Max Size** is outside the provider-supported range                                                                                                                                                          |
| A queue wait is 5 to 600 seconds.                           | **Wait Timeout** is outside the supported range                                                                                                                                                               |
| Queue agents must belong to the queue's company.            | An agent of the queue is not a member of the queue's company                                                                                                                                                  |
| Odoo's base URL must use https.                             | The queue's webhook addresses are signed on Odoo's base URL, which must be `https://`                                                                                                                         |

A caller who reaches no agent and has no fallback user hears "No agent is available
right now. Please try again later." and the call ends.

### Call parking

- **There is no Parked tab and no Park button.** The company's **Parking Slots** is 0,
  or the page was loaded before it changed: reload it. The tab is shown only when no
  call is on screen and the phone is ready; **Park** only during a call, and it is
  enabled once the call is connected.
- **A parked call rang me back.** Nobody picked it up within three minutes, so it rang
  the user who parked it, as any call to them: their phone and browser phone, their
  screening, and their voicemail when they do not answer (at once under Do Not Disturb).
  This is by design.
- **The Parked tab shows a call that is gone.** The tab is read again when it opens and
  whenever a slot changes. A party whose provider never reported leaving is cleared two
  minutes after the three-minute timeout; until then **Pick up** answers "Nobody is
  parked in this slot."

| Message                               | Cause                                                                                                                                                                  |
| ------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Slot _N_ is taken.                    | Another call is parked in that slot, perhaps by a colleague a moment earlier. The call was not moved; pick a free slot                                                 |
| There is no such parking slot.        | The slot is not one of the company's, for example after **Parking Slots** was lowered while the panel was open. Reload the page                                        |
| Someone else is picking up this call. | A colleague pressed **Pick up** first, and their call may still reach the slot (a ticket lives two minutes). The first to pick up wins                                 |
| Nobody is parked in this slot.        | The slot is free: the call was picked up, its party hung up, or it waited three minutes and rang the user who parked it                                                |
| Odoo's base URL must use https.       | The slot's wait URL and action are signed webhook addresses on Odoo's base URL, which must be `https://`                                                               |
| The browser phone is not set up.      | **Pick up** in a company whose browser phone is not complete; see [The panel says "The browser phone is not set up."](#the-panel-says-the-browser-phone-is-not-set-up) |

The checks of the call being parked ("This call cannot be controlled from here.", "The
call is not connected yet.", "This call has ended.") are those of
[Hold and transfer](#hold-and-transfer). Only the call on screen can be parked: a call
in the hold queue or on the other line is brought back on screen first.

### Messages on the browser phone

- **There is no Messages tab.** The tab is shown only while the phone is ready and no
  call is on screen; during a call, use the **Messages** button. A user without the
  VoiceML / User group has no browser phone, and so no conversations.
- **A text is missing from the conversations.** The panel shows texts the user may read
  (on records they may read), of the current company or of no company: switch to the
  record's company. It builds the conversations from the latest 500 texts, at most 30
  conversations and 50 texts in each, so an older conversation is not listed. A text
  from before 19.0.2.8.0 is in a conversation when the upgrade could name its number:
  one received through the connector's webhook whose author has a phone, or one sent
  with an SMS notification. A text that never reached Odoo is an SMS problem: see
  [SMS](#sms).
- **A conversation shows a number instead of a name.** No contact the user may read has
  the number, or several do; as on the caller card, the name is shown only for exactly
  one.
- **The unread count does not go down.** A conversation is read up to its latest text
  when it is opened, by that user, in that company; another company keeps its own count,
  and so does each colleague. A text received in the conversation open in the panel is
  read at once only while the panel is open.
- **The unread count does not go up when a text comes in.** The panel is told through
  Odoo's bus; check that the page is connected (Odoo's own notifications arrive). The
  count is read again when the **Messages** tab opens and when the page is reloaded.
- **A reply is refused with an access error.** The reply is posted, with the user's own
  rights, on the record of the conversation's latest text, otherwise on the contact with
  the number, otherwise on a new contact: the user must be allowed to post on that
  record, or to create contacts for a new number.
- **A reply is sent but not delivered.** Panel texts are ordinary SMS: see
  [Messages are not sent](#messages-are-not-sent).

| Message                             | Cause                                                             |
| ----------------------------------- | ----------------------------------------------------------------- |
| Enter the number to text.           | **Text this number** was pressed with an empty dial field         |
| … is not a valid phone number.      | The number cannot be put in E.164 form from the company's country |
| Write the text first.               | The text box is empty, or holds only spaces                       |
| A text has at most 1600 characters. | The text is longer than 1,600 characters                          |
| Only VoiceML users can send texts.  | The user does not have the VoiceML / User group                   |
| Could not load the texts.           | Odoo did not answer the list of conversations; reload the page    |

### The number card

- **There is no Number card button.** The caller card offers it only for a phone number
  in E.164 form, not on a call with a colleague; a line of the recent calls only when it
  has a number. The card itself shows only while the phone is ready.
- **The card names nobody.** The user can read no contact with this number, or several
  do ("Several contacts have this number."); contacts of other companies do not count.
  The card names a contact only when exactly one has it, as the caller card does.
- **No related records are shown.** A model is listed only when its app is installed
  (CRM, Sales, Purchase, Helpdesk, Project, Repairs) and the user may read it. Without a
  contact on the card (none, or several sharing the number), only leads with the number
  are counted.
- **A count is lower than expected.** Only records the user may read count, under Odoo's
  access rights and record rules: a salesperson who sees only their own leads sees only
  those counted. The contact's records are those whose contact is the commercial partner
  or one of its people.
- **There is no plus to create a record.** The card names no contact, or the user may
  not create records of that model.
- **The counts did not change after an edit.** The card reads them again when a dialog
  opened from it closes; after working on a record in the main view, close the card and
  open it again.
- **A call is missing from the card's history.** The card shows the latest twelve calls
  and texts of the current company that the user may read: a VoiceML user reads their
  own calls only. A call logged by hand is a note on the contact, not a call.

| Message                                                         | Cause                                                                                     |
| --------------------------------------------------------------- | ----------------------------------------------------------------------------------------- |
| Could not load the number card.                                 | Odoo did not answer, or the number cannot be put in E.164 form from the company's country |
| Only VoiceML users can log calls.                               | The user does not have the VoiceML / User group                                           |
| Choose the direction and the result.                            | **Log a call** was sent without a valid direction or result                               |
| A call lasts 0 to 600 minutes.                                  | The minutes are not a whole number from 0 to 600                                          |
| Several contacts have this number: log the call on the contact. | Several contacts share the number; log the call on the contact's own record               |

A call logged by hand is posted with the user's own rights: a user who may not post on
the contact, or may not create contacts when the number has none, is refused by Odoo
with an access error.

### Call activities

- **There is no Activities tab.** The tab is shown only while the phone is ready and no
  call is on screen.
- **An activity is missing.** The tab lists only the user's own activities whose type is
  of the **Phonecall** category (Odoo's **Call**), at most 50, by due date. A to-do or a
  meeting is not listed, nor a colleague's call activity. Check the filter: **Today** is
  shown first; **Overdue** and **Upcoming** hold the others.
- **Call is greyed out.** The activity's record has no phone number that Odoo can put in
  E.164 form (`phone_sanitized`, `mobile` or `phone`), and neither has its contact; or
  the user may not read the record. Add the number to the record or its contact.
- **Add the call's summary added nothing.** No call of the current company with the
  activity's number, that the user may read, has a summary; see
  [A recorded call has no transcript or summary](#a-recorded-call-has-no-transcript-or-summary).

| Message                                  | Cause                                                                                     |
| ---------------------------------------- | ----------------------------------------------------------------------------------------- |
| Choose the new date.                     | **Reschedule** was saved without a date Odoo can read                                     |
| This is not one of your call activities. | The activity is gone, assigned to someone else, or not of a call type; open the tab again |

### Recording from the browser phone

- **There is no Record button.** The company's **Record Browser Calls** is **Off** (the
  default), or the page was loaded before it changed: reload it. The button is shown
  during a call and is enabled only once the call is connected.
- **The button stays disabled.** The call is not connected yet, the panel is waiting for
  Odoo's answer or did not get one (Odoo was unreachable when the call was answered), or
  the call is recorded by the company: a disabled REC, "Recorded by the company", means
  **Always**, or the number the call came in on has **Record User Calls** on. Neither
  can be stopped from the panel.
- **No tone was heard.** The tone is sent only when **Tone When Recording Starts** is on
  and the provider can play it: with VoiceTel, not with Twilio. A recording the `<Dial>`
  makes under **Always** carries no tone either.

| Message                                                     | Cause                                                                                                                                                                          |
| ----------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| This company does not record browser calls.                 | **Record Browser Calls** is **Off**, for example after it was changed while the panel was open. Reload the page.                                                               |
| This call is recorded by the company: it cannot be stopped. | The recording was started by **Always**, or the number records the call (**Record User Calls**). A user stops only the recordings they started.                                |
| The call is not connected yet.                              | Odoo does not know the call's log entry or the other party's leg yet, or Odoo has no `https` base URL for the recording callback. Wait until the call is answered, then retry. |

The other control messages are those of [Hold and transfer](#hold-and-transfer).

### The Call button rings my phone instead of dialling from the browser

The browser phone takes the call only when it is registered and can dial the number, and
the user places their calls from the browser. Otherwise the button falls back to the
callback. Check that the phone shows **Ready**, that the panel does not say "Your calls
are placed from your phone: it rings first, then the number." (press the mobile icon in
its header to call from the browser again; see
[Calls from your phone](browser-phone.md#calls-from-your-phone)), and that the field
holds a phone number: the server puts it in E.164 form from the company's country, and a
value it cannot format is not dialled from the browser. In a tab that says "The phone is
in another tab.", the button dials through the tab with the phone only while that phone
is ready, on no call and not in practice, and that tab places calls from the browser;
otherwise it places the callback.

### The panel says "The phone is in another tab."

Another Odoo tab of this browser holds the phone: it rings, has the audio and the
microphone, and places the calls. This tab shows its call and controls it; see
[Several tabs](browser-phone.md#several-tabs).

- **No sound in this tab.** The call's sound, the ringtone and the microphone are in the
  tab with the phone, and so are the audio devices and their tests. Switch to that tab,
  or press **Use this tab** between calls.
- **Use this tab says "Finish the current call before switching."** The phone moves only
  between calls, a practice call counting as a call: finish the call, or hang up from
  this tab, then press it again.
- **"The tab with the phone is practising: calls to you do not ring in this browser."**
  That tab is in [practice](browser-phone.md#practice-mode): nothing rings in this
  browser, and the **Call** button places its callback. Leave practice there, or press
  **Use this tab** between practice calls, which ends it.
- **A button is missing.** The keypad's tones, **Transfer**, **Consult**, **Park**,
  **Record**, the mini phone, and, between calls, the panel's tabs and the header's
  buttons are in the tab with the phone: "The audio, transfers and the keypad are in the
  other tab." A call in the hold queue shows **Resume** and **End** here only while no
  call is on screen.
- **The tab with the phone was closed.** Its call ended, and another open tab took the
  phone: it shows **Connecting…**, then **Ready**.
- **The dot is not green.** The tab with the phone is not ready: open it to see why (for
  example **Offline** or **Sign-in refused**).
- **Every tab rings, and none says it.** The browser cannot share the phone between tabs
  (it lacks BroadcastChannel or Web Locks, which browsers offer on an `https://` page),
  so every tab registers its own phone.

### There is no laptop or mobile icon in the panel's header

**Place calls from your phone** is shown only to a user with a **VoiceML Phone** in
their preferences. Set it in **My Preferences › VoiceML**, then reload the page or press
**Reconnect** in the audio view: the panel reads it when the phone signs in. Without the
button, calls go from the browser, whatever was chosen in this browser before.

### A call placed from the panel does not show in it

The user places their calls from their own phone: the panel says "Your calls are placed
from your phone: it rings first, then the number." Such a call is a click-to-call by
callback: the user's phone rings first, then the number, and the panel shows no call, no
caller card and no in-call buttons. The call is in **Recent** and in **VoiceML › Calls**
as a click-to-call. To call from the browser again, press the mobile icon in the panel's
header. If the phone does not ring, see
[Click-to-call does nothing or shows an error](#click-to-call-does-nothing-or-shows-an-error).

### The mini phone stays in the corner of the page

The mini phone opens in a window of its own only in a browser with Document
Picture-in-Picture: Chromium-based browsers, on an `https://` page. Other browsers show
it in the bottom right corner of the Odoo page, and so does a Chromium-based browser
that refuses to open the window. The mini phone's buttons work the same in either place.
See [Browser phone](browser-phone.md#mini-phone).

### The mini phone's window closed, or the mini phone is gone

The call goes on: closing the mini phone, or its window, never ends the call. Closing
the window brings the panel back with the call; when the panel is closed again, the
phone icon shows the call's duration and **Hang up**. The mini phone and its window
close by themselves when the call ends, and on Twilio when **Hold** moves the call to
the hold queue: open the panel, which shows the call on hold with **Resume**. Press
**Shrink to a mini phone** again during a connected call to bring it back.

### Keys typed in the mini phone's window send no tones

The computer keyboard's tones are read by the Odoo page, and keys pressed in the mini
phone's own window do not reach it. Use the mini phone's **Keypad**, or go **Back to the
panel**.

### "Enter a phone number." or "… is not a valid phone number."

The panel dials phone numbers only, in a form the server can put in E.164 from the
company's country. Extensions and feature codes are not dialled.

### There is no audio

The call connects but nothing is heard, in one or both directions. **Check calls** in
the audio view (the sliders icon) places a test call and measures it, which tells a
network problem from a microphone or speaker one.

1. The browser may use the microphone, and the right input and output devices are
   selected: open the audio view (the sliders icon) and use **Test** and **Test the
   speaker**; see
   [The wrong microphone or speaker is used](#the-wrong-microphone-or-speaker-is-used).
   Both tests stay in the browser: a bar that moves and a tone that is heard show that
   the devices work, and say nothing about the network.
2. With VoiceTel, audio flows over UDP between the browser and the platform's media
   servers, and VoiceTel provides no TURN relay. A network that blocks outbound UDP has
   no audio: allow it. With Twilio, see Twilio's network connectivity documentation.

### The wrong microphone or speaker is used

The audio view (the sliders icon in the panel's header) chooses the **Microphone**, and,
where the browser can choose an audio output, the **Speaker** and **Ringtone**. The
choices are kept per user in each browser, so another browser uses its own.

- **No Speaker or Ringtone list**, and "This browser plays calls on its default
  speaker.": the browser cannot choose an audio output. Calls play on the default output
  of the browser or the operating system; change it there.
- **"This device could not be used."**: the phone could not switch to the device chosen,
  and the choice is not kept. Pick another one, or **Browser default**.
- **A chosen device is gone**, for example a headset that is not connected: a speaker or
  ringtone device the browser no longer has is left at the default, and calls use the
  browser's default microphone while the chosen one is not connected. The choice is
  kept, and is used again once the device is back.
- **"A microphone or speaker in use was disconnected. The phone uses the browser's
  default device."**: a device in use was unplugged during the call. Plug it in again
  and choose it in the audio view, or carry on with the default device.

### The device lists show "Microphone 1" instead of names

The browser names its devices only once the page may use the microphone. Press **Allow
the microphone** in the audio view and allow it when the browser asks. "The browser
refused the microphone. Allow it for this site, then try again." means the site's
microphone permission is blocked: allow it in the browser's site settings, then press
the link again.

### The microphone test or the test sound does not work

- **"No microphone could be used. Check that one is connected and not used by another
  application."**: the chosen microphone could not be opened. Check that it is
  connected, that no other application holds it, and that the browser may use the
  microphone; or choose **Browser default**.
- **"The browser blocks the microphone for this site."**: allow it in the browser's site
  settings. A company policy, or a page not served over `https`, blocks it too.
- **The microphone "heard nothing", or the bar does not move**: it opens but hears
  nothing. Check its mute switch and its input level in the operating system.
- **"The test sound could not be played."**: the browser could not play the tone on the
  chosen speaker. Choose another speaker, or **Browser default**.
- **The tone plays but nothing is heard**: check the volume, and which output the
  operating system uses.

### A browser call is missing from the call log

The leg to the destination is logged when the provider reports it, through the call
progress events sent to `/voiceml/webhook/phone/status`; nothing is logged before. Check
the provider's console for requests to that route and to `/voiceml/webhook/phone/dial`.
A `403` there is the signature problem described under
[Webhooks](#every-webhook-answers-403).

## Recordings and voicemail

### A recording never appears on the call

1. Open **Scheduled Actions** and check that "VoiceML: download recordings and
   voicemail" is active and has run.
2. If the call shows **Listen**, the download failed five times, the provider no longer
   has the file, or the file was larger than `voiceml_connector.max_recording_bytes`.
   Odoo's log has a warning naming the Recording SID and the reason. A recording, a
   voicemail and a recording after a transfer of the same call are counted separately;
   **Listen** plays the first one that is missing.
3. If neither the attachment nor **Listen** is shown, the recording callback never
   arrived; check the provider's console for `/voiceml/webhook/recording` (with
   `?part=transfer` for the part after a browser phone transfer) or
   `/voiceml/webhook/voicemail`.
4. A **Recording After Transfer** exists only for an inbound call to a number routed to
   a user with **Record User Calls** on, transferred from the browser phone. **Record
   User Calls** does not record a call placed from the browser phone.
5. **A browser recording** is listed under **Browser Recordings** on the call as soon as
   Odoo starts it, or when its callback arrives for one the `<Dial>` made under
   **Always**. A row that stays **Recording** after the call ended means the provider's
   callback to `/voiceml/webhook/phone/recording/<id>` never arrived: check the
   provider's console for it, and for a `403` there. A **Completed** row gets its audio
   when the download job runs; a row without audio after five tries, or for a file over
   `voiceml_connector.max_recording_bytes`, is skipped, and Odoo's log has "Recording
   _Recording SID_ not downloaded" or "… skipped". **Listen** does not play browser
   recordings.

### "This recording is gone from the provider."

The provider no longer has the file and Odoo never stored it. It cannot be recovered.

### "This recording is too large to play here."

The file is larger than `voiceml_connector.max_recording_bytes` (50 MB by default).
Raise the parameter, or fetch the recording from the provider's console.

### "The provider did not deliver this recording."

The provider answered with an error other than "gone". Odoo's log has "Recording … not
played" with the reason. Try again later.

### The size limit seems to be ignored

If the log says "voiceml_connector.max_recording_bytes is not a positive number", the
parameter's value is invalid and the default of 50 MB is used.

### A recorded call has no transcript or summary

1. **Transcribe and Summarize Recorded Calls** must be on for the company, with a
   **Speech-to-Text Model**, an **LLM Base URL** and an **LLM Model**.
2. Only completed calls with a recording stored in Odoo are analysed. A call that shows
   **Listen** has no stored recording.
3. Only calls created in the last seven days are analysed, and never calls answered by
   an AI agent.
4. The job "VoiceML: transcribe and summarize recorded calls" takes two calls at a time
   and starts again at once while more wait. An attempt counts as soon as it starts.
5. The state on the call says what happened: **Pending** means an attempt failed and
   will be repeated (after 15, 30, then 45 minutes); **Failed** means four attempts
   failed; **Recording too large or empty** means the file is over 25 MB or empty.
6. Odoo's log has "Recording analysis failed for _Call SID_" with the kind of error. The
   model API must offer `/audio/transcriptions` and `/chat/completions` under the LLM
   Base URL.

## Prices and balance

- **Prices stay empty.** **Fetch Call Prices** must be on for the company. Only calls
  with status Completed, ended in the last seven days, are priced, 50 per company every
  five minutes. The provider may take a few minutes to price a call. A call is asked for
  at most 12 times; after that, or after seven days, it stays without a price.
- **Get Balance fails.** The message says why: credentials, permissions, or the API
  host.

## SMS

### Messages are not sent

| Failure reason                                                                                                                                                  | Fix                                                                                                                                              |
| --------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------- |
| Choose a Default SMS Number and use an https base URL.                                                                                                          | Set the Default SMS Number; check `web.base.url`                                                                                                 |
| Wrong number format                                                                                                                                             | The recipient's number is invalid                                                                                                                |
| The provider refused the request: …                                                                                                                             | Read the provider's message; often an unregistered sender or a blocked destination                                                               |
| A queue caller sent to the fallback at once, with "could not decode 200 response body as JSON" in the debug log of `odoo.addons.voiceml_connector.tools.client` | An answer VoiceTel compressed twice (a request relayed between its nodes). Since 20.0.2.71.0 Odoo asks for uncompressed answers, which avoids it | Upgrade; if it persists, report the time to VoiceTel |
| The number chosen in Send From cannot send for this company; choose one of the company's own numbers that is not ignored.                                       | The number picked in **Send From** belongs to another company or is ignored. Pick another, or leave the field empty.                             |

If messages still leave through another provider, **Send SMS via the Voice Provider** is
off for the company the record belongs to.

### Status never changes from Pending

The delivery callback is not arriving or not matching. Check the provider's console for
`/voiceml/webhook/sms-status/<uuid>`. A `403` there is the signature problem above.

A receipt that arrived before the send was saved is recovered by the job "VoiceML: ask
for missing SMS delivery receipts", which runs every 10 minutes and asks the provider
about messages between 2 minutes and 2 days old, each at most once an hour. If statuses
never recover, check that the job is active.

### There is no Send From field

**Send From** is shown only when the current company has **Send SMS via the Voice
Provider** on, and only to users with the VoiceML / User group. The composer's
**Attachments** field follows the same rule.

### Replies do not land where expected

See [Inbound routing](sms.md#inbound-routing) and the notes under
[Known limitations](limitations.md#sms). A reply from the browser phone is posted on the
record of the conversation's latest text; see
[Conversations on the browser phone](sms.md#conversations-on-the-browser-phone).

### A received picture is only a link

Only a URL on the configured provider host and the exact current account/message/media
path is downloaded. Check the provider host, Account SID and Message SID, the passive
content type, and the 5 MB total budget. Arbitrary, unsupported and oversized items stay
links by design. A `503` means a temporary download failure happened before any contact
or target was created; the provider can retry. If an attachment is missing for one user,
check read access to both the attachment and its target record.

### A picture message is not sent

- **This number cannot send picture messages.** Its provider capabilities report MMS
  false. Sync numbers in Settings or choose an MMS-capable sender.
- **A file is refused when composing.** Check that the file type is supported, that the
  sender may read the file and that it is in the same company, and that there are at
  most ten files and 5 MB in total. The messages are "A picture message can carry at
  most 10 files.", "This file type cannot be sent as a picture message.", "A picture
  message can carry at most 5 MB of media." and "An attached file no longer exists."
- **The message waits in Odoo's SMS queue.** MMS is queued so attachments commit before
  the provider fetches them; check Odoo's SMS scheduler and that the base URL is `https`
  and the API key is set. A signed media URL that expires after one hour or is altered
  answers `404` to the provider.

## SIP

**VoiceML › Configuration › SIP** is described in [SIP](sip.md).

- **A desk phone or softphone does not ring for calls to its user.** Check that the
  extension is set as the user's preferred one (**VoiceML › Configuration › SIP ›
  Extensions**), that it is registered at the provider, and that the user is reachable.
  A preferred extension rings alongside the user's **VoiceML Phone** and browser phone,
  with VoiceTel and with Twilio.
- **Calls made from an extension are not in VoiceML › Calls.** With VoiceTel, set the
  domain's **Route Calls to Odoo** so the provider sends the call to
  `/voiceml/webhook/sip`; only then does Odoo log it. Odoo hangs up on an extension
  without a user, on a user name found in two of the domain's credential lists for
  calls, and on a call whose domain Odoo has not loaded (load the SIP configuration);
  with VoiceTel on one that is not registered, and with Twilio on any call into a domain
  with an IP access list for calls, or when Twilio could not be asked (a warning in the
  server log says so). See [SIP](sip.md).
- **Something changed at the provider does not show in Odoo.** Open **SIP › Load SIP
  Configuration**, or set **SIP Configuration** in **Settings › VoiceML** to every hour
  or every day; the job "VoiceML: load SIP configurations" then loads it. Then open
  **SIP › Sync Report**: its **Error** column says why a kind of resource could not be
  loaded. Odoo keeps what it had of that kind.

| Message                                                                                                    | Cause                                                                                                          | What to do                                                 |
| ---------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------- |
| … The provider had already made _N_ of the changes. Load the SIP configuration to see them here.           | A change to several records was refused after others were accepted                                             | Load the SIP configuration, then retry the rest            |
| This cannot be changed at the provider. Create a new record instead, and delete this one.                  | The field is fixed once the record exists: a domain name, a user name, an IP record's address or prefix length | Create a new record, and delete the old one                |
| The provider's list does not end.                                                                          | The provider's listing had more pages than Odoo reads; nothing was removed                                     | Load again later                                           |
| The provider returned no SID.                                                                              | The provider accepted the new record but did not name it                                                       | Load the SIP configuration to see whether it was made      |
| The provider has not assigned _address_ to this account. Ask it to, then load the SIP configuration.       | A new IP record for an address the account does not own                                                        | Ask VoiceTel to assign it, then load the SIP configuration |
| Devices do not register with this domain.                                                                  | **New Extension** on a domain without **Devices Register**                                                     | Turn on **Devices Register**, or choose another domain     |
| Devices do not register with this domain by that list.                                                     | The list chosen is not one of the domain's **Credential Lists for Registration**                               | Choose one of those lists, or leave it empty               |
| An extension has at most 6 digits: a longer one can be taken for a phone number.                           | An extension of digits only is longer than six                                                                 | Use a shorter extension                                    |
| The domain already has an extension _name_.                                                                | A list the domain registers with already has that user name                                                    | Choose another extension                                   |
| A user name has 1 to 32 letters, digits or any of . \_ ~ ! $ & ' ( ) \* + = , - and does not start with +. | The credential's user name is empty, too long, starts with `+`, or has another character                       | Choose another user name                                   |
| The user must belong to the extension's company.                                                           | The extension's **User** is not a member of the company                                                        | Choose a user of the company                               |
| A domain is a host name in small letters, such as example.vml.voice.tel.                                   | The domain name is not a host name                                                                             | Write it in small letters, without scheme or path          |
| _value_ is not an http or https URL.                                                                       | A URL of a domain or a BYOC trunk                                                                              | Use an `http://` or `https://` address                     |
| _value_ is not an IP address.                                                                              | An entry of an IP access list, or an IP record                                                                 | Write one IPv4 or IPv6 address                             |
| The prefix length of _address_ is 1 to _bits_.                                                             | **Prefix Length** is 0 or above 32 (IPv4) or 128 (IPv6)                                                        | Use 32 for one IPv4 address, 24 for its `/24` network      |
| A target is a SIP address, such as sip:pbx.example.com.                                                    | A connection policy's target is not a SIP address                                                              | Write it as `sip:host`                                     |
| Priority is 0 to 65535, and weight 1 to 65535.                                                             | A connection policy target's **Priority** or **Weight** is out of range                                        | Use a value in range                                       |

## AI agents

### The caller hears the greeting, then the call drops

The provider spoke the greeting but the relay session failed. In order:

1. **Handshake.** `curl -i https://<relay host>/health` must answer `200`. Then look for
   `handshake_refused` in the relay's log.
   - The company's **Relay URL** must match the public address exactly: scheme `wss`,
     host, and port if any. It has no path: the relay must be served at the root of its
     host, and a path prefix is not supported.
   - The proxy must pass the `Host` and `X-Twilio-Signature` headers through unchanged,
     once each. A request with a missing or repeated header gets `403` from the relay
     without a log line.
   - If the company has no Relay URL at all, the caller hears "Sorry, this call cannot
     be connected." instead of the greeting.
2. **Odoo unreachable.** `verify_unavailable` in the relay's log: check
   `RELAY_ODOO_URL`, `RELAY_ODOO_DB` and the network path.
3. **Wrong or missing API key.** `verify_unavailable` with status 401, or
   `start_refused`: mint a key for the relay user again.
4. **Session refused.** `start_refused` with any other status: the company's language
   model settings are incomplete, the agent is archived, or the call already has an
   outcome.

### The relay answers 503 on /ws/<id>

The relay refused the WebSocket upgrade on `/ws/<company id>` for one of three reasons:
it could not reach Odoo (check `RELAY_ODOO_URL`, `RELAY_ODOO_DB` and the network path),
its session cap (`RELAY_MAX_SESSIONS`) is reached, or too many signature checks are
waiting. A `429` instead means signature checks came too fast, from one source or in
total. The probe requests under
[Check the deployment](installation.md#check-the-deployment) show the expected `403`,
`404` and `200` answers alongside these codes.

### The agent answers "I am sorry, something went wrong."

Look at the relay's log:

- `model_error` with "model request failed": wrong base URL, wrong model name, wrong
  key, or the endpoint is unreachable. Test the endpoint with `curl` using the same base
  URL, model and key.
- `model_error` with "unreadable model stream" or "the model stream reported an error":
  the endpoint does not stream in OpenAI's format, or reported an error in the stream.
- `model_error` with "empty model reply" or "tool calls after the last tool round": the
  model returned nothing to say.
- `model_error` with "turn took too long": one turn exceeded 120 seconds.
- `session_failed`: an internal fault in the relay; the log names the error type.

### The agent never uses a tool

- The tool is not enabled on the agent.
- The provider profile does not allow `press_keys` or `switch_language`.
- The model does not support function calling.
- The system prompt does not tell the agent when to use it, or lacks the user ids for
  transfers and callbacks.

### A tool always fails

`tool_refused` in the relay's log, and the model is told the tool could not be run, with
Odoo's reason when Odoo refused it. Common causes: the caller matches no contact
(several tools need one), the agent has no Target Model, or the user id is not one of
the agent's handoff targets.

### Transfers do not happen

The agent ended the call with a goodbye instead. The target must be a handoff target of
that agent, be active, belong to the company, not have Do Not Disturb on, and have a
VoiceML Phone or **Ring Browser Phone** (in a company whose browser phone is set up);
otherwise Odoo treats the request as a hang-up. An agent that was archived during the
call also ends with the goodbye.

### No transcript or summary

- **Neither**: the relay could not deliver them (`finish_failed`), or its process was
  killed during the call.
- **Transcript but no summary**: the summary request to the language model failed, or
  the caller never spoke. See [Known limitations](limitations.md#relay).
- **Parts of what the caller said are missing**: `event_dropped` in the relay's log
  means more than 64 caller events were waiting.

### An outbound agent call is refused

The message says which check failed; see the
[User guide](user-guide.md#call-a-contact-with-an-ai-agent).

## The relay does not start

It prints one line and exits with status 2:

| Message                                        | Fix                                                                                                                                                 |
| ---------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| RELAY_ODOO_API_KEY is required                 | Set the variable                                                                                                                                    |
| RELAY_ODOO_URL must be an http(s) origin       | Use scheme, host and port only, such as `https://odoo.example.com`: no user name, path, query string or fragment, and a host name that DNS can hold |
| RELAY_BIND must be host:port, or [ipv6]:port   | For example `0.0.0.0:8765`, or `[::1]:8765` for IPv6                                                                                                |
| RELAY_BIND must name a port from 1 to 65535    | Do not use port 0                                                                                                                                   |
| RELAY_TRUSTED_PROXY must be an IP address      | Use the proxy's IPv4 or IPv6 address, not a host name                                                                                               |
| _NAME_ must be a number                        | Fix that variable                                                                                                                                   |
| _NAME_ must be between _minimum_ and _maximum_ | Use a value in the range given in [Configuration](relay.md#configuration)                                                                           |

Several problems are reported on the same line, separated by semicolons.

A healthy start logs one `listening` line.
