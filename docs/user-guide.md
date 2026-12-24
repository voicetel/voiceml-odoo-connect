# User guide

For people who use the connector day to day. Before:
[Getting started](getting-started.md) or ask an administrator to set up your user. Next:
[Known limitations](limitations.md) or [Troubleshooting](troubleshooting.md).

You need the **VoiceML / User** group; ask an administrator if you do not see the
**VoiceML** menu.

## Set up your phone

Open **My Preferences** (your name, top right) and the **VoiceML** tab.

1. **VoiceML Phone**: your own phone number, in international form, for example
   `+15551234567`. This is the phone that rings.
2. **Ring Timeout**: how many seconds it rings before the caller goes to your voicemail.
3. **Screen Calls**: leave it on if your phone has its own voicemail. See
   [Call screening](#call-screening).
4. **Do Not Disturb Until**: until then nothing rings you; see
   [Do Not Disturb](#do-not-disturb). Leave it empty to be rung as usual.
5. **Outgoing Caller ID**: the number people see when you call them. Leave it empty to
   use your company's default. You can choose only a validated caller ID of one of your
   companies.
6. **Voicemail Greeting**: the text read to a caller who reaches your voicemail.

## Receive a call

When someone calls a company number routed to you, your **VoiceML Phone** rings if set.
Your administrator can also enable ringing in Odoo. See
[The browser phone](#the-browser-phone).

![The browser phone ringing over a contact's page, with the caller's name and the Answer and Reject buttons](images/incoming-call.png)

If the number belongs to a ring group you are a member of, your phone, and your browser
phone when **Ring Browser Phone** is set for you, ring together with the other members',
and the first to answer takes the call. If the number answers only within business
hours, a caller outside them hears the closed message or reaches your voicemail, as your
administrator chose.

A desk phone or softphone extension can ring with your phone and browser when it is your
preferred one, and its own calls go through Odoo once its domain has **Route Calls to
Odoo**.

### Do Not Disturb

While **Do Not Disturb Until** is in the future, nothing rings you: calls to you go to
your voicemail (a number that is closed still plays its closed message first), ring
groups ring the other members only, and colleagues and AI agents cannot call or transfer
calls to you. Your browser phone does not ring either. The browser phone's
[Do Not Disturb button](#the-browser-phone) sets it for an hour; in your preferences you
can set any date and time, or clear it.

### Call screening

With **Screen Calls** on, you hear "Call from _name or number_. Press 1 to accept." when
you pick up, in the company's spoken language.

- Press **1**: you are connected to the caller.
- Press anything else, or nothing for ten seconds, and your phone is disconnected.

The caller hears ringing the whole time. Screening exists so that your mobile's own
voicemail cannot answer a business call: a voicemail system never presses 1.

### Voicemail

If you do not answer within your ring timeout, are busy, or have no destination set, the
caller hears your greeting and can leave a message of up to two minutes. A ring group
has one shared greeting, and its voicemail notifies every member. When you miss a call
you get a "Missed call from ..." notification; the voicemail notice follows separately
if a message was left. You get a notification, "New voicemail from _name or number_",
and the message appears on the call in **VoiceML › Calls**, as an attachment in the
**Voicemail** field once it has been downloaded, and as text in the **Voicemail
Transcript** field when the company transcribes voicemail.

## Make a call

Every phone number field in Odoo shows a **Call** link next to it, on contacts, leads
and anywhere else. What it does depends on whether you have a browser phone:

- **Your browser phone is registered** (it shows **Ready**): the number is dialled from
  the browser, and you talk through your headset. If the phone cannot dial what is in
  the field, the callback below is used instead.
- **Your browser phone is in [practice](#practising)**: the call is a practice call in
  the panel, and reaches nobody.
- **You chose to [place calls from your phone](#calls-from-your-phone)** in the browser
  phone, or **you have no browser phone**: Odoo calls you back on your own phone.

### By callback

1. Click **Call**. A notice says "Calling you on _your number_".
2. Your own phone rings. Answer it.
3. With call screening on, you hear "Press 1 to place your call." (in the company's
   spoken language). Press **1**.
4. The number is dialled, showing your outgoing caller ID. If your own caller ID is not
   validated, or belongs to another company than the one you are working in, the
   company's default is shown.

If you see an error instead:

| Message                                                            | What to do                                                |
| ------------------------------------------------------------------ | --------------------------------------------------------- |
| Only VoiceML users can place calls.                                | Ask an administrator for the VoiceML / User group         |
| Set your VoiceML phone in your preferences first.                  | Fill in **VoiceML Phone**                                 |
| _number_ is not a valid phone number.                              | Write the number in international form, starting with `+` |
| Sync a number, choose a caller ID and use an https base URL first. | Ask an administrator: the account is not fully set up     |

## The browser phone

A phone icon in the top-right corner of the web client opens the panel. You need a
browser that allows microphone access. Until an administrator has set up the browser
phone for your company, the panel says "The browser phone is not set up. Ask an
administrator to turn it on.", and you can still [practise](#practising) with a
simulated phone.

The line at the top shows the phone's state:

| State           | Meaning                                                                                       |
| --------------- | --------------------------------------------------------------------------------------------- |
| Ready           | Registered; you can make and receive calls                                                    |
| Connecting…     | The phone is signing in                                                                       |
| Offline         | Not connected. The phone reconnects by itself and shows **Ready** again once it is registered |
| Sign-in refused | The phone server refused this browser's sign-in; see below                                    |

The bell next to the state mutes the ringer: incoming calls still open the panel, but
the browser plays no ringtone. The graduation cap starts and ends
[practice](#practising). When you have a **VoiceML Phone**, the laptop icon chooses
where your calls are placed; see [Calls from your phone](#calls-from-your-phone). The
screen icon turns on [desktop alerts](#desktop-alerts). Where your calls are placed and
whether alerts are on are remembered in this browser. The minus-circle icon turns on
[Do Not Disturb](#do-not-disturb) for an hour, or off again; while it is on, the panel
shows "Do not disturb: nothing rings you." The sliders icon opens the
[audio devices and phone checks](#audio-devices-and-phone-checks).

When there is no call, the panel has five tabs: **Keypad**, **Recent**, **Favorites**,
[**Messages**](#texting-from-the-browser-phone) and [**Activities**](#call-activities),
plus **Parked** when your company uses [call parking](#parking-a-call) and **Queues**
when you are an agent of an [inbound queue](#inbound-queues). A red badge on
**Messages**, and on the phone icon, counts the texts you have not read. **Queues** also
has a badge counting its waiting callers.

### Calling

<p>
  <img src="images/phone-keypad.png" width="300" align="top" alt="The keypad with part of a name typed: a colleague who is on a call, and a contact">
  <img src="images/phone-recent.png" width="300" align="top" alt="Recent calls by day, with answered and missed calls and a voicemail">
</p>

- Type a number in the field ("Name or number"), or press the keypad, and press the dial
  button or **Enter**. You can type a number the way you would write it: Odoo puts it in
  international form before it is dialled, using your company's country. It dials phone
  numbers and SIP extensions.
- **To find a contact**, type part of their name, or three digits or more of their
  number, in the same field. Up to eight contacts are listed under it; click one to call
  it. **Enter** calls the first contact listed when you typed a name, once the list
  shows what you typed; before that, Enter dials the text in the field. The star next to
  a contact adds its number to your favourites.
- **To call a colleague**, type part of their name. Colleagues of your company who have
  the **VoiceML / User** group are listed first, up to 15, each with their status: **On
  a call**, **Do not disturb**, **No phone**, or Odoo's **Online** or **Away**. Click
  one to call them; a colleague with Do not disturb or no phone cannot be called. A
  colleague on a call can still be called. **Enter** calls the first colleague listed
  who can be called, before any contact. The star keeps the colleague in your
  favourites. Your colleague is rung as for any call to them, with their screening and
  voicemail; their phone shows your caller ID. "This colleague cannot take a call right
  now." means they can no longer be rung.
- **Recent** lists your latest calls in the current company, newest first, under
  **Today**, **Yesterday** or the date: calls to you, calls you placed, calls your ring
  group rang, calls transferred to you, and calls between you and a colleague. Each
  shows the contact, the colleague or the number, what became of it (Answered, Missed or
  Voicemail for a call to you; Answered, No answer, Busy, Cancelled or Failed for a call
  you placed; In progress) and the time. Unanswered calls have a red arrow. Click a call
  to call back (a colleague is called back as the colleague), the link icon to open the
  call, or the star to keep the number or the colleague in your favourites.
- **Favorites** lists the numbers and colleagues you starred, colleagues with their
  status. Click one to call it, or its star to remove it. Up to 50 favourites are kept,
  in this browser only.
- If you close the tab with the phone during a call, the browser asks you first. With
  several Odoo tabs open, one has the phone; see [Several tabs](#several-tabs).

### Calls from your phone

When you have a **VoiceML Phone** in your preferences, you can have the panel place your
calls from that phone instead of the browser, for example when you have no headset. It
works the same with VoiceTel and Twilio.

- **Turn it on** with the laptop icon at the top of the panel ("Place calls from your
  phone"). The icon becomes a mobile phone, and the panel says "Your calls are placed
  from your phone: it rings first, then the number." Press it again to call from the
  browser. Your choice is remembered for you in this browser.
- **Calling** works as above: type or pick a number, or call from **Recent**,
  **Favorites**, the number card, a conversation or an activity. Your phone rings first,
  as with the [callback](#by-callback): answer it (and press **1** when you screen your
  calls), then the number is dialled, showing your caller ID. The panel shows no call,
  and its in-call buttons (mute, hold, transfer, park, record) do not apply: the call is
  on your phone.
- **The Call button** next to phone numbers in Odoo rings your phone first as well.
- **A colleague** is still called from the browser.
- **A call from a lead's or contact's activity**, or from the **Call** button on its
  form, is that record's call, as from the browser: linked to the lead (with VoiceML
  CRM) or logged on the contact, when the record has that number and you may read it.
  See [Calls on leads and opportunities](#calls-on-leads-and-opportunities).

Without a **VoiceML Phone** there is no laptop icon and calls go from the browser. After
you set or clear your **VoiceML Phone**, reload the page for the panel to see it.

### During a call

<p>
  <img src="images/phone-active-call.png" width="300" align="top" alt="The phone during a call: the caller, the time, the keypad, and buttons to hang up, mute, hold, transfer and record">
</p>

- The panel shows the other person's photo and name when exactly one of your contacts
  has the number, otherwise the number, and the call's duration. **Open contact** opens
  that contact. For a number none of your contacts has, **Create contact** opens a new
  contact with the number filled in; once you save it, the panel shows the name. When
  several contacts have the number, neither button is shown. On a call with a colleague,
  the panel shows their name and photo with "Colleague".
- **Mute**, **Hold**, **Hang up**, **Transfer**, **Transfer to a colleague** and
  [**Consult first, then transfer**](#consulting-before-a-transfer), **Start a
  conference** (the people icon; see [Conferencing](#conferencing)), **Park** (the car
  icon; see [Parking a call](#parking-a-call)), **Messages** (two speech bubbles; see
  [Texting from the browser phone](#texting-from-the-browser-phone)), **Shrink to a mini
  phone** (the compress icon; see [The mini phone](#the-mini-phone)), and, with
  VoiceTel, [**Hold and dial**](#a-second-call).
- **Record**, when your company lets you choose (its **Record Browser Calls** is
  **User's Choice**). The button is enabled once the call is connected. Press it to
  start a recording: it turns red with REC, and **Stop recording** stops it. You can
  start again; each start is a new recording. Where your company has the tone on, both
  of you hear a short tone when a recording starts (with VoiceTel only). A disabled REC
  button, "Recorded by the company", means the company records this call (it records
  every browser call, or the number you were called on records its calls): you cannot
  stop it. With **Record Browser Calls** **Off** there is no button.
- The keypad sends tones, and so do the digits, `*` and `#` of your keyboard, unless you
  are typing in a field. The tones you sent are shown under the caller ("Tones: …").
- With the panel closed, the phone icon shows the call's duration, and a red **Hang up**
  button next to it ends the call.

### The mini phone

During a connected call, **Shrink to a mini phone** (the compress icon) closes the panel
and keeps the call in a small mini phone, so you can work in Odoo or in another
application while you talk. It works the same with VoiceTel and Twilio, and in practice.

- **Where it shows.** In Chrome, Edge and other Chromium-based browsers it opens in a
  small window of its own that stays above your other windows. In other browsers, or
  when the browser does not open the window, it stays in the bottom right corner of the
  Odoo page.
- **What it shows**: the caller's name or number, the call's duration, and "On hold"
  while the call is held. Its buttons are **Mute**, **Hold**, **Keypad** (a keypad for
  tones, for example to choose a menu option), **Back to the panel** and **Hang up**. A
  second call rings there too, with **Hold and answer** and **Decline**. On Twilio,
  **Hold** puts the call in your hold queue, closes the mini phone and opens the panel
  with **Resume**.
- **Back to the panel**, or closing the mini phone's window, opens the panel again. The
  call goes on: closing the mini phone never ends the call.
- When the call ends, the mini phone and its window close by themselves.
- In the mini phone's own window, the keys of your keyboard send no tones: use its
  **Keypad**. In the corner of the page they work as in the panel.
- Transfer, park, record and messages are in the panel: press **Back to the panel** for
  them. A second call that rings during the call opens the panel as usual.

### Incoming calls

An incoming call opens the panel and shows the caller as above. Press **Answer** or
**Reject**; while the panel is closed, the red button next to the phone icon rejects the
call. A colleague calling from their browser phone is shown by name, with "Colleague". A
call that comes in while you are on a call is shown as a [call waiting](#a-second-call).

### Desktop alerts

Press the screen icon at the top of the panel and allow notifications when the browser
asks. From then on, a call that rings while Odoo is not on screen (another tab in front,
or the window minimised) shows a desktop alert, "Incoming call", that names nobody.
Click it to bring Odoo to the front, and answer in the panel. If the browser cannot show
alerts, or notifications are blocked for the site, the panel says so; allow them in the
browser's site settings and press the icon again.

### Audio devices and phone checks

Press the sliders icon at the top of the panel, also during a call. Press it again to
close the view.

- **The phone's state**: "The phone is ready." or "The phone is not connected."
  **Reconnect** signs the phone in again. It is not available during a call.
- **Microphone**: pick the microphone for your calls, or **Browser default**.
- **Speaker** and **Ringtone**: pick where you hear calls and where the phone rings, or
  **Browser default**. They are shown where the browser can choose an audio output;
  otherwise the panel says "This browser plays calls on its default speaker."
- **Test** next to the microphone: speak for three seconds. The panel says whether it
  heard you or, on Twilio, shows a bar that moves with your voice. Nothing is recorded
  or sent.
- **Test the speaker** plays a short tone on the chosen speaker.
- **Audio details** (VoiceTel only) lists what your browser lets the phone do, to read
  out to your administrator.

- **Check calls** places a test call and says whether calls work from your browser. It
  rings nobody and takes about 20 seconds.

If the lists show "Microphone 1" and so on instead of names, press **Allow the
microphone** and allow it when the browser asks: the browser names its devices only
then. Your choices are remembered for you in this browser, and used for every call. A
chosen device that is not connected is replaced by the browser's default until it is
back.

If a microphone or speaker you are using is unplugged during a call, the panel says "A
microphone or speaker in use was disconnected. The phone uses the browser's default
device."

### If the connection drops during a call

The panel says "Connection lost. Reconnecting…" and brings the call back by itself. Stay
on the line: you can still mute or hang up, and the other buttons return with the call.
If the call cannot be saved, the panel ends it and says why.

### If a call fails

| Message                                                                                       | What to do                                                              |
| --------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------- |
| The browser refused the microphone. Allow it for this site, then call again.                  | Allow the microphone in the browser's site settings                     |
| No microphone could be used. Check that one is connected and not used by another application. | Connect a headset, or close the application that holds the microphone   |
| The connection to the phone server timed out. Check the network or the firewall.              | Check your network connection; if it persists, ask your administrator   |
| The connection to the phone server was lost. Check the network or the firewall.               | The same                                                                |
| The call's audio could not be connected. The network may block it: check the firewall.        | Ask your administrator: the network may block the call's audio          |
| The phone could not complete the call.                                                        | Call again; if it persists, ask your administrator                      |
| The phone reported a problem with the call.                                                   | The call goes on; if you cannot hear each other, hang up and call again |

### Hold

Press **Hold** during a call. What follows depends on your company's provider.

**With VoiceTel** the call stays on your screen. The other person may hear hold music,
and the **Hold** button shows as pressed, with a play icon. Press it again to resume the
same call. To take or place another call meanwhile, use
[**Hold and answer** or **Hold and dial**](#a-second-call). If the hold cannot be
changed, the panel shows "The other party did not accept the hold change." and the call
stays as it was.

**With Twilio** the other person hears "Please hold." and the panel shows "On hold:
_number_" with **Resume** and **End**. Your own line is free: you can place another call
meanwhile. You can have one call on hold at a time.

- **Resume** brings the call back to this browser. It is available when you are not on
  another call.
- **End** ends the call on hold.
- **Transfer**, while you are on another call, puts the call on hold through to it; see
  [Consulting before a transfer](#consulting-before-a-transfer).
- The call on hold is shown in the tab with the phone, and again after you reload the
  page. Your other Odoo tabs show it too, with **Resume** and **End**, while you are on
  no other call, and the pause sign on the phone icon.
- After 15 minutes on hold the call leaves the queue: a caller can leave you a
  voicemail; a person you called hears "The call has ended. Goodbye."

### A second call

While you are on a call, a second call to you shows in the panel as "Also calling: _name
or number_", with **Hold and answer** and **Decline**. If desktop alerts are on and Odoo
is not on screen, you also get the "Incoming call" alert. The panel opens by itself for
it, and so do your other tabs' panels; while the call is in the
[mini phone](#the-mini-phone), the mini phone shows the second call instead.

- **Decline** turns the second call down; your call goes on.
- **Hold and answer** puts your call on hold and answers the second one. With VoiceTel
  your first call stays in the panel as "On hold: _name or number_". With Twilio the
  first person hears "Please hold." and waits in your hold queue, as with **Hold**:
  press **Resume** once the second call has ended. If you already have a call on hold
  there, the panel says "You already have a call on hold." and the second call keeps
  waiting.
- If your call ends while the second one waits, the second call rings as a normal
  incoming call.
- A third call does not show: it rings your **VoiceML Phone**, and the browser phone in
  another browser you are signed in to.

**Hold and dial** (VoiceTel only): during a call, the plus button next to **Hold** puts
the call on hold, shows it as "On hold: _name or number_", and frees the panel to call
someone else. With Twilio, press **Hold** and then dial.

With VoiceTel, while a call is shown as "On hold":

- **Switch** puts the call you are on on hold and takes the other one off hold. Each
  call keeps its own caller, duration, mute and recording.
- **Resume** takes the held call off hold when you are on no other call.
- **End** hangs up the held call.
- **Transfer** puts the held call through to the call you are on; see
  [Consulting before a transfer](#consulting-before-a-transfer).
- When the call you are on ends, the held call comes back, still on hold: press **Hold**
  to talk again.

**Mute**, the keypad, **Transfer** and **Record** act on the call you are on. With
VoiceTel, so do the mute and hang-up keys of your headset, when your browser supports
them. You can have two calls in the panel at most: the one you are on and one other.

### Video calls with a colleague

If your company uses video calls, a camera button stands beside each colleague who can
take one, in the search and in your favourites. Press it instead of the name. Your
colleague's browser rings, not their phone, and shows **Video call**. Video calls work
with VoiceTel only, and are not offered when your company records every browser call.

- Your camera starts by itself shortly after your colleague answers. Your colleague
  presses **Turn on your camera** to be seen; you see the same button, and turn your own
  camera off with it.
- Holding the call turns your camera off. Turn it on again afterwards.
- A video call cannot be recorded, and an ordinary call cannot become a video call: hang
  up and place a video call instead.
- "The browser blocks the camera for this site." means you must allow the camera in the
  browser's settings for this site. The call itself goes on.

### Messages during a call with a colleague

On a call with a colleague, press the speech bubble next to their name to write to each
other, for a number or a name that is hard to spell out. The messages are only for that
call: they disappear when it ends. Your colleague must be on the call in their browser.

### If the sound is bad

When the network is poor, or your microphone sends no sound, the panel says so during
the call. After a call it asks how the sound was. Answering is up to you: press the
thumb up, or the thumb down and what was wrong. Your answer goes to the phone provider,
not to Odoo.

### Transferring

You can transfer during a call (with VoiceTel, also one on hold), or, with Twilio, the
call on hold when you are not on another call. This is a blind transfer: you do not
speak to the other person first (to do that, see
[Consulting before a transfer](#consulting-before-a-transfer)). You see "The call was
transferred." and your part of the call ends.

- **To a number.** Type a phone number in the number field and press **Transfer**. On a
  call you placed, the other person is called from your caller ID; a caller you transfer
  shows their own number. If nobody takes the call, the other person hears "The person
  you were transferred to is not available." A caller can then leave you a voicemail; a
  person you called hears "Goodbye."
- **To a colleague.** Type part of their name in the number field and click the
  colleague, or press **Transfer to a colleague** (the icon with several people), type
  part of a name and press **Search**, then press **Transfer** next to the colleague.
  Both list up to 15 colleagues of your company who have the **VoiceML / User** group;
  the number field shows their status, and you cannot pick one with Do not disturb or no
  phone there. Your colleague is rung as for any call to them, with their screening, and
  their voicemail answers if they do not pick up. They see the caller's number, or, on a
  call you placed, your company's number, as for any call to the public network. "This
  colleague cannot take a call right now." means they can no longer be rung; pick
  someone else.

The call record shows who transferred it and to whom, in its **Transfer** section, and a
note "Call transferred by _you_ to _colleague or number_." is added to the contact's
chatter. A colleague you transfer a call to can open it in their call list. If the
number you were called on records its calls, the part after the transfer is recorded
too, as **Recording After Transfer**. A recording made from the browser phone ends at
the transfer.

### Consulting before a transfer

To speak to the other person before you hand the call over, consult them first. You can
do this during a call when you have no other call in the panel: no call on hold beside
it, nothing in your hold queue on Twilio, and no second call waiting.

1. **Consult.** Type a phone number in the number field and press **Consult first, then
   transfer** (the speech-bubble icon next to **Transfer**). For a colleague, press
   **Transfer to a colleague**, search, and press **Consult** next to the colleague.
   Your call goes on hold, as with **Hold and answer**: with VoiceTel it shows as "On
   hold: _name or number_"; with Twilio the caller hears "Please hold." Then the number
   or the colleague is called.
2. **Transfer.** When you have spoken to them, press **Transfer** in the "On hold"
   banner. The two are put through to each other, without a beep, and your part of both
   calls ends. You see "The call was transferred." When either of them hangs up, the
   other's call ends too.
3. **Or go back.** Hang up the consultation instead. Your caller comes back off hold by
   themselves; you do not need to press anything. The same happens when the person you
   consulted hangs up or does not answer, or when the call cannot be placed. On Twilio,
   if the caller cannot be brought back, you see "The call on hold could not be resumed:
   press Resume."

**Transfer** in the "On hold" banner also works for a call you put on hold yourself, for
example with **Hold and answer**: it connects the call on hold to the person you are
talking to. A call you put on hold that way does not come back by itself when the other
call ends.

If the transfer could not be completed, the person you consulted hears "The transfer
could not be completed." and their call ends; your caller stays on hold, and you see
"The transfer could not be completed: the call on hold comes back." The caller comes
back once the consultation has ended.

As with a blind transfer, the call record shows who transferred it and to whom, and the
contact's chatter gets the note. If the number you were called on records its calls, the
conversation after the transfer is recorded too, as **Recording After Transfer**. A
colleague you consulted and transferred the call to in their browser can then hold or
transfer it themselves; their panel still shows you as the caller.

The call on hold and the consultation must be in the same Odoo tab.

### Conferencing

During a normal call, with no second line, held call or call waiting, press **Start a
conference** (the people icon). The other person is moved into a private room, and your
browser joins it with a fresh call of its own: your first browser call ends, which is
expected. If you hang up while the conference is still being set up, your browser does
not join, and a room already created is ended.

The conference section lists the participants and their state. As host, you can:

- **Invite** a number typed in the field, formatted to E.164, or choose **Colleague**,
  search and press **Invite** next to an available colleague. A phone number or a
  colleague's phone is called with your company's caller ID. A colleague with a browser
  phone receives an invitation instead, valid for two minutes.
- **Remove** next to a participant other than yourself, **Refresh conference** to read
  the participant list again, and **Leave conference** to end the room for everyone.
  There are at most ten participants, including you. Finished participants disappear
  from the list.

A colleague who is invited sees **Conference invitation from _name_**, with **Accept**
and **Decline**. Accept joins as a guest; Decline, expiry or removal clears the
invitation. A guest sees the participants read-only and leaves with **Hang up**, which
does not end the room for the others. The host's **Leave conference** or hang-up ends it
for everyone. If your own call into the room fails, the panel keeps the room and offers
**Refresh conference** and **Leave conference**; inviting or removing someone works once
you are back in. A room whose host never joins is closed after five minutes.

Conferencing works with VoiceTel and Twilio. Ordinary hold, transfer, parking,
second-line and recording controls are not available for a conference leg. The audio,
keypad and participant controls stay in the tab with the phone; another tab shows the
conference and can hang up there. When recording is required by company policy, the room
recording is kept as the host call's **Conference Recording**. See
[Browser phone](browser-phone.md#conferencing) for the provider and security details.

### Inbound queues

If you are an agent of a company queue, the **Queues** tab lists its waiting callers,
their permitted contact name and number, position, elapsed wait, and, when available, an
estimated remaining wait. A caller already ringing an agent shows a phone instead of a
position, and the callers after them move up. The estimate is a forecast, not a
guarantee; if no reliable estimate exists, the panel says so. Agents can pick callers
out of order. Press **Pick up** next to a caller: your browser rings for that caller,
and you answer it as for any incoming call. Each pick-up is for the caller you chose,
never for whoever has waited longest.

<p>
  <img src="images/phone-queues.png" width="300" align="top" alt="Two callers waiting in the Customer Support queue, each with a Pick up button">
</p>

While your browser rings, the entry shows **Ringing _your name_**, and no other agent
can take that caller. The first agent to press **Pick up** gets the call. If the pick-up
fails, the caller stays in the queue: press **Pick up** again. Pressing it twice, or
again after a lost connection, does not connect you twice.

When you answer, the call is assigned to you and appears in your recent calls. Hold,
transfer, recording and the other usual controls work as they do for any browser call,
and the caller is still your call when you park it or start a conference. Hanging up
ends the caller's wait. The tab refreshes itself as the queue changes. Practice mode
cannot pick up a real caller, and the audio and the Queues tab stay in the tab with the
phone.

Callers hear "Please hold." and, when available, their position. A caller who hangs up
leaves the queue. When the wait runs out, or the queue is full, switched off or has no
agent who can be rung, the call goes to the queue's fallback user, with the called
number's schedule, screening, Do Not Disturb and voicemail. Without a fallback user the
caller hears "No agent is available right now. Please try again later." and the call
ends. A check runs every minute to catch a caller whose timeout was missed, so someone
can wait up to a minute past it. See [Browser phone](browser-phone.md#inbound-queues)
for administration and security details.

### Parking a call

Park a call to let any colleague of your company who uses the browser phone pick it up
in their own panel. Your company has a number of parking slots, six unless an
administrator changed it; with none, there is no **Park** button and no **Parked** tab.
It works the same with VoiceTel and Twilio.

1. **Park.** During a call, press **Park** (the car icon). The slots are listed: "Free",
   or who is parked there and by whom. Press **Park** next to a free slot. The other
   person hears "Please hold.", your part of the call ends, and you see "The call is
   parked in slot _N_." Tell your colleague the slot. "Slot _N_ is taken." means someone
   used it first; pick another. Only the call you are on can be parked, not a call on
   hold beside it.
2. **Pick up.** When you are not on a call, open the **Parked** tab. A badge on the tab
   counts the parked calls. Each parked call shows the contact's name (or the number,
   when you may not see the contact) and who parked it. Press **Pick up**: the call
   comes to your browser, and it is yours from then on. You can hold, transfer or park
   it again, and the call record shows you as its user. Anyone can pick up a parked
   call, you too. "Someone else is picking up this call." means a colleague was first.
   "Nobody is parked in this slot." means the call has left the slot.

The **Parked** tab follows every change at once, in every Odoo tab of every colleague.
The contact's chatter gets "Call parked by _you_ in slot _N_." and, when a colleague
picks it up, "Parked call picked up by _colleague_."

**When nobody picks it up.** After three minutes the call leaves the slot and rings the
person who parked it, like any call to you: your phone and browser phone, with your
screening, and your voicemail when you do not answer, or at once while Do Not Disturb is
on. If the other person hangs up while parked, the slot is free again.

### Texting from the browser phone

The **Messages** tab lists your conversations by text, one per number, newest first: the
contact's name (when exactly one of your contacts has the number) or the number, the
last text, and a red badge with the texts you have not read. It works the same with
VoiceTel and Twilio. You see the texts on the records you may see, in the current
company.

<p>
  <img src="images/phone-messages.png" width="300" align="top" alt="The list of text conversations, one of them with unread texts">
  <img src="images/phone-conversation.png" width="300" align="top" alt="A text conversation with a contact">
</p>

- **Open a conversation** by clicking it. Its latest 50 texts are shown, the ones you
  received on the left and the ones sent on the right, each with its date and time.
  Opening it marks it read for you; your colleagues keep their own unread counts. The
  back arrow returns to the list. The phone button calls the number.
- **Reply** in the text box under the conversation, up to 1,600 characters, and press
  the paper plane. The text leaves from your company's SMS number, as any text sent from
  Odoo, and is posted on the record the conversation is on: the record of its latest
  text (a lead's conversation stays on the lead), otherwise the contact with that
  number, otherwise a new contact named after the number.
- **Text a new number**: type it in the dial field and press the speech bubble beside
  the field ("Text this number"). You can also press the speech bubble on a line of
  **Recent**, or, during a call, **Text the caller** on the caller's card.
- **During a call**, the **Messages** button (two speech bubbles) shows your
  conversations beside the call. A conversation open when the call ends stays open on
  the **Messages** tab.
- **A new text** appears at once in the conversation you have open. Otherwise the panel
  says "New text." and the badges count it.

Texts you send from a record's **Send SMS** join the conversation with that number too.
Pictures and supported files you receive appear as attachments: images inline and other
formats as download links, when you may read both the file and its record. To send
pictures, press the paperclip beside the reply box and choose up to ten supported files
totalling 5 MB; remove one with its cross before sending. A picture message can be sent
with no text. It appears in the conversation at once and is delivered when the SMS queue
sends it, provided the sending number supports picture messages. Practice mode uploads
nothing. Texts from before version 19.0.2.8.0 are in the conversations when the update
could tell their number; the others stay only in the chatter of their records.

### The number card

The number card shows what Odoo knows of a number. Open it with the address-card icon
("Number card") on the caller's card during a call, on a line of **Recent**, next to a
contact the dial field finds, or at the top of an open conversation. The cross closes
it. It works the same with VoiceTel and Twilio.

- **The contact's name** and the number, when exactly one of your contacts has the
  number; otherwise the number, and "Several contacts have this number." when more than
  one has it.
- **Buttons:** call the number (not during a call), text it, email the contact (when the
  contact has an email address), **Open contact**, or **Create contact** for a number no
  contact has, and **Log a call**.
- **The latest twelve calls and texts** with the number that you may see, newest first:
  a call by what became of it, a text by its first words, each with its date and time.
- **Related records** of the contact in the apps your company has installed and you may
  use: leads and opportunities (also those with the number and no contact), quotations
  and sales orders, purchase orders, helpdesk tickets, tasks and repair orders. Each
  shows how many you may see: click it to open the record, or the list when there are
  several; 0 cannot be clicked. The plus creates a new one for the contact, when you may
  create them. A count is lower than you expect when some records are not yours to see.

When you close a form the card opened in a dialog (the contact, a new record, the
email), the card shows the new counts.

**Log a call** records a call you made or took elsewhere, for example on your mobile:
choose **Outgoing** or **Incoming**, the result (**Answered**, **No answer**, **Busy**
or **Voicemail**), the minutes (0 to 600) and a note, and press **Save**. The panel says
"The call is logged on the contact." The contact's chatter gets a note, "Outgoing call
with _number_ logged by _you_: answered, 5 min.", with your note. When no contact has
the number, a new contact named after the number is created for it; when several do, the
card does not offer **Log a call**. A call logged this way is a note only: it is not in
**Recent** or in **VoiceML › Calls**.

### Call activities

The **Activities** tab lists your own call activities (activities of the **Call** type
assigned to you, on any record), the most urgent first. It works the same with VoiceTel
and Twilio, and is not shown during a call.

<p>
  <img src="images/phone-activities.png" width="300" align="top" alt="Call activities due today, with buttons to call, reschedule and mark as done">
</p>

- **Overdue**, **Today** and **Upcoming** show the activities due then; each shows how
  many there are. An activity shows its summary (or "Call"), its record and its date;
  click it to open the record.
- **Call** (the phone button) calls the record's number, or its contact's. It is greyed
  out when there is none. Calling from a lead's activity in the browser logs the call on
  the lead, as the lead's own **Call** button does.
- **Reschedule** (the calendar) moves the activity to another date: pick it and press
  **Save**.
- **Mark as done** (the check mark): write what came of the call, tick **Add the call's
  summary** to add the summary of your latest summarised call with that number, and
  **Plan a follow-up to-do for tomorrow** for a to-do "Follow up on the call" on the
  same record. **Done** marks the activity done, as **Mark Done** in the chatter does:
  what you wrote is posted on the record.

### Practising

Practice is a simulated phone for learning the panel. Your calls reach nobody and are
not logged. It works the same with VoiceTel and Twilio, and needs no setup.

- **Start it** with the graduation cap at the top of the panel ("Practice with a
  simulated phone"), or with **Practice** when the panel says the browser phone is not
  set up. The panel shows "Practice: calls are simulated and reach nobody. Nothing is
  logged.", and the phone icon a **Practice** badge. While you practise, calls to you do
  not ring this browser. Practice is in the tab with the phone only; your other tabs say
  so, and their **Call** buttons call you back on your **VoiceML Phone** instead.
- **Call** as usual: from the keypad, a contact or a colleague, **Recent**,
  **Favorites**, the number card, a conversation, an activity, or the **Call** button
  next to a phone number. The call rings and is answered after about two seconds.
- **Incoming call** makes a practice caller (`+15005550006`) ring you: answer or reject
  it. Press it during a call to practise a second call.
- **Mute**, **Hold**, the keypad, **Hold and answer**, **Hold and dial**, **Switch** and
  **Consult first, then transfer** work as on a real call. **Transfer** and the transfer
  after a consultation only say what would happen ("Practice: the call would be
  transferred now.") and end the practice call.
- **Park**, **Record** and calls from your phone are not available in practice.
- **Leave it** with **Leave practice**, or the graduation cap again: the panel signs in
  your real phone, if your company has one. You cannot switch during a call: the panel
  says "Finish the current call before switching." A reload of the page also ends
  practice.

Everything else in the panel is real: an activity you mark done or reschedule, or a call
you log by hand, is saved on its record, and your favourites are your own. Only a text
is held back: in practice a reply in **Messages** is not sent.

### Several tabs

With several Odoo tabs open in one browser, one tab has the phone: it rings, plays the
call's sound and uses your microphone. The first tab you open takes it. In your other
tabs the panel says "The phone is in another tab."

- **When a call rings**, or a second call waits, the panel of every other tab opens too,
  and the phone icon shows the bell. These tabs show the caller, with **Answer** and
  **Reject**, then the duration, with **Mute**, **Hold**, **Switch** (with a second
  line), **Hold and answer** and **Decline** (for a second call) and **Hang up**: they
  act on the call in the tab with the phone, where you hear it. A call on hold on Twilio
  shows there too, with **Resume** and **End**, while you are on no other call.
- **In the tab with the phone only**: the keypad and its tones, **Transfer**, **Consult
  first, then transfer**, **Park**, **Record**, the mini phone, and between calls the
  panel's tabs, Do Not Disturb, practice, desktop alerts and the audio devices.
- **The Call button** next to a phone number, in any tab, calls through the tab with the
  phone when it is ready, on no call, not practising, and your calls are placed from the
  browser; otherwise it calls you back on your **VoiceML Phone** first, as
  [by callback](#by-callback).
- **While the tab with the phone practises**, the other tabs say "The tab with the phone
  is practising: calls to you do not ring in this browser." and show its practice calls.
- **Use this tab**, between calls, moves the phone to the tab you are in, and ends the
  other tab's practice. During a call, a practice call too, the panel says "Finish the
  current call before switching."
- **Take the call here**, during a call, brings the call to the tab you are in, with its
  sound and your microphone. The other person hears "Please hold." for a moment. It is
  offered while you are on one call, with nobody waiting or on hold.
- **Closing a tab** without the phone leaves the call running. Closing or reloading the
  tab with the phone ends its call, after the browser asks; another open tab then takes
  the phone.

In a browser that cannot share the phone between tabs, every tab has its own phone and
rings, as before. Another browser, or another computer, has a phone of its own.

### Which calls ring the browser phone

If an administrator selected **Ring Browser Phone** on your user, calls routed to you (a
number routed to you, a menu option, a ring group you belong to, an AI agent's transfer,
a colleague's transfer or call, a call you parked that nobody picked up) ring the
browser, together with your **VoiceML Phone** if set; the first to answer takes the
call. Without a VoiceML Phone the browser alone rings. Keep an Odoo tab open with the
phone showing **Ready**; with several tabs, the one with the phone rings and the others
show the call. If screening is on, answer and press **1** on the keypad. While
[Do Not Disturb](#do-not-disturb) is on, nothing rings.

### Which browser calls are logged

A call you place from the browser phone appears in **VoiceML › Calls** as soon as the
provider reports it, with its status and duration, which follow the call to its end. On
a lead or opportunity, a note that a call was logged is added to that record. Calls to
you are logged like any other call to you. A call between you and a colleague is logged
once, as an **Internal** call with the colleague in its **Colleague** field; you both
see it, and a voicemail left on it is the colleague's. An internal call is recorded only
by the browser phone's own recording (the **Record** button, or a company that records
every browser call).

### If the phone shows "Sign-in refused"

The message reads "The phone server refused this browser's sign-in. Ask an administrator
to check the browser phone settings, then retry." Ask an administrator to check the
company's **Browser Phone** settings (the signing key and the TwiML App), then press
**Retry**.

## See your calls

**VoiceML › Calls** lists the calls you made or received, calls that rang a ring group
you belong to, calls an AI agent or a colleague transferred to you, and calls a
colleague made to you from the browser phone. Administrators see everyone's.

![The call log: calls with their contact, user, status and duration](images/call-log.png)

| Column    | Meaning                                                                                          |
| --------- | ------------------------------------------------------------------------------------------------ |
| Date      | When the call was logged                                                                         |
| Direction | Inbound, Outbound, or Internal for a call between colleagues                                     |
| From / To | The numbers                                                                                      |
| Partner   | The contact whose phone number matches                                                           |
| User      | The person who took or placed the call                                                           |
| Status    | Queued, Initiated, Ringing, In Progress, Completed, Busy, Failed, No Answer or Canceled          |
| Duration  | Seconds                                                                                          |
| Price     | Hidden by default: add it from the optional columns. Filled when the company fetches call prices |

Open a call to see its recording and voicemail, the recording after a transfer, who
transferred it and to whom, and the linked business record.

A call recorded from the browser phone has a **Browser Recordings** list: one line per
recording, with when it started, who started it, whether the company's policy started it
(**Automatic**), its status (Recording, Stopped, Completed, Absent or Failed), its
duration and the audio file. The audio appears once the provider has finished the
recording and the download job has run.

- **Create Record** makes a record of the number's target model for this call. On an
  inbound call it is named "Call from _caller_"; on a call you placed, "Call to _the
  person you called_". If the other party is not a contact yet, one is created. On a
  call that is already linked, the button opens the linked record instead of making a
  second one.
- **Open Record** opens the linked record.
- **Listen** is shown when a recording, a voicemail, a recording after a transfer or a
  conference recording could not be stored in Odoo (it failed to download, or it is
  larger than the limit). It plays the first of them that is missing, directly from the
  provider, for as long as the provider keeps it. "This recording is gone from the
  provider." means it no longer exists; "This recording is too large to play here."
  means it is over the size limit.

When a call with a known contact ends, a one-line note is added to that contact's
chatter, for example "Inbound call completed, 42 s (Jane Doe)."

### Transcript and summary of a recorded call

If your company transcribes and summarises recorded calls, a call with a stored
recording gets a **Recording Transcript and Summary** section a few minutes after the
recording was downloaded. It shows the state, the transcript and a summary of the
outcome and next steps.

| State                        | Meaning                                                |
| ---------------------------- | ------------------------------------------------------ |
| Pending                      | An attempt failed and will be repeated                 |
| Completed                    | Transcript and summary are stored                      |
| Failed                       | Four attempts failed; it is not tried again            |
| Recording too large or empty | The recording is over 25 MB, or empty; nothing is sent |

Calls answered by an AI agent show their transcript and summary in the **AI Agent**
section instead.

## Calls on leads and opportunities

With the **VoiceML CRM** add-on installed, and if you have both CRM and VoiceML access:

![An opportunity with the VoiceML Calls button and the summary of the latest recorded call](images/crm-lead.png)

- **VoiceML Calls**, the button with a call count at the top of a lead or opportunity,
  opens the calls linked to it. You see only the calls you are allowed to see.
- **Call via Callback** rings your own phone, then dials the lead's number, as in
  [By callback](#by-callback). The call is linked to this lead directly, even when
  several leads share the number. If the lead belongs to another company you see "Switch
  to the lead's company before calling."
- The **VoiceML** tab shows **Latest Recorded Call Summary**: the summary of the most
  recent analysed call of this lead that you may read.
- When a call that is not linked to anything ends, it is linked automatically if the
  other party's number matches exactly one active lead or opportunity of the same
  company that is not won. With two or more matches it stays unlinked.
- When a linked call ends, the lead's chatter notes "A call was logged. Its details are
  under VoiceML Calls." The status and duration stay on the call, for those who may see
  it.
- On an unlinked call, **Create CRM Lead** creates a lead named "Call with _name or
  number_" and links it. On a call linked to something else you see "This call is
  already linked to a record." If the call is being updated at that moment you see "This
  call is being updated. Try again in a moment."
- Clicking **Call** on a lead's phone field, from the browser phone or by callback,
  links that call to the lead, provided the lead has that number and you may read it
  when you place the call. Likewise a call from a contact's form is logged on that
  contact, also when other contacts share its number.
- A number on a lead or contact is read in the record's country: a Belgian lead's
  `0470 12 34 56` is dialled as +32 470 12 34 56 for a company in France too.

## Send a text message

Use Odoo's usual **Send SMS** action on a contact or record. If your company sends SMS
through its VoiceTel or Twilio account:

- The message leaves from the company's default SMS number.
- **Send From** in the composer lets you pick another of the company's numbers for this
  message. The field is shown only when your company sends through that account.
- If the number chosen in **Send From** cannot send for the company, the message fails
  with a reason saying so. It is never sent from another number instead.
- **Attachments** in the composer attaches up to ten supported pictures or files
  totalling 5 MB, as in the browser phone. The chosen sending number must support
  picture messages (MMS); if it does not, the message fails with that reason and is not
  sent as text-only. Picture messages are queued so their files can be served to the
  provider before delivery. Text-only SMS is unchanged.
- The message's status in the chatter follows the delivery receipts: sent, delivered, or
  failed with a reason.

A failed message can be sent again with Odoo's normal resend action.

With the browser phone you can also text from the panel; see
[Texting from the browser phone](#texting-from-the-browser-phone).

## Receive a text message

A reply arrives in the chatter of the record you texted from. A message from someone you
have not texted lands on the record your administrator configured for that number, or on
the sender's contact; if the number is unknown, a contact is created with the number as
its name. Up to ten picture or supported media files totalling 5 MB arrive as
attachments on that record; other items remain links. With the browser phone the text
and its readable attachments also appear in the conversation on the **Messages** tab.

![A contact whose messages include texts and logged calls](images/contact.png)

## Call a contact with an AI agent

Use this only for contacts who have agreed to receive calls from an AI agent.

1. Open the contact. On the **AI Call Consent** tab, record how and when the contact
   agreed: consent type, source, date and scope.
2. Press **AI Call** at the top of the contact.
3. Open the agent you want and press **Call the Contact**.

The call is refused when:

| Message                                                    | Reason                                                                            |
| ---------------------------------------------------------- | --------------------------------------------------------------------------------- |
| Only VoiceML users can place agent calls.                  | You are not in the VoiceML / User group                                           |
| Open the agent from a contact to call that contact.        | You opened the agent from the Agents menu, not through **AI Call**                |
| Choose an active agent of the current company.             | The agent is archived, or the agent or the contact belongs to another company     |
| Record complete, unrevoked AI-call consent before calling. | A consent field is empty, or the consent was revoked                              |
| The AI-call consent date cannot be in the future.          | Fix the date                                                                      |
| The partner is outside the agent's calling window.         | It is too early or too late for that agent's hours                                |
| The partner needs a valid E.164 phone number.              | The contact's phone number is missing or malformed                                |
| Sync a number and use an https base URL first.             | Ask an administrator: the company has no number, or Odoo's address is not `https` |
| The provider returned no valid Call SID.                   | The provider accepted the request but did not report a call; try again            |

Other messages come from the provider, for example "Could not reach the provider; check
the API host."

When the call is placed you are taken to its record. After it ends, the **AI Agent**
section shows the outcome, a transcript and a short summary.

![A call answered by an AI voice agent, with the outcome, the transcript and the summary](images/ai-agent-call.png)

### What the outcome means

| Outcome      | Meaning                                                                            |
| ------------ | ---------------------------------------------------------------------------------- |
| completed    | The call ended in the ordinary way, as when the caller hung up                     |
| disconnected | The relay lost the connection before the call ended; the transcript may be partial |
| hangup       | The agent ended the call                                                           |
| transfer     | The agent transferred the caller to a person                                       |
| machine      | An answering machine or fax answered an outbound call                              |
| max_duration | The call reached the agent's maximum duration                                      |
| max_turns    | The call reached the agent's maximum number of turns                               |
| idle         | Nobody spoke for the idle timeout                                                  |
| error        | The language model, the relay or the session failed                                |

## When an agent transfers a caller to you

If you are one of an agent's handoff targets, the agent can transfer a caller to your
VoiceML Phone. It rings like any other call, also in your browser phone if **Ring
Browser Phone** is selected for you, with screening if you have it on, and falls back to
your voicemail if you do not answer. The call then also appears in your call list.
