# User guide

This page is for people who use the module day to day. You need the **VoiceML / User**
group; ask an administrator if you do not see the **VoiceML** menu.

## Set up your phone

Open **My Preferences** (your name, top right) and the **VoiceML** tab.

1. **VoiceML Phone**: your own phone number, in international form, for example
   `+15551234567`. This is the phone that rings.
2. **Ring Timeout**: how many seconds it rings before the caller goes to your voicemail.
3. **Screen Calls**: leave it on if your phone has its own voicemail. See
   [Call screening](#call-screening).
4. **Outgoing Caller ID**: the number people see when you call them. Leave it empty to
   use your company's default. You can choose only a validated caller ID of one of your
   companies.
5. **Voicemail Greeting**: the text read to a caller who reaches your voicemail.

## Receive a call

When someone calls a company number that is routed to you, your own phone (your
**VoiceML Phone**) rings. There is nothing to open in Odoo. The browser phone does not
ring for these calls; it rings for calls to your extension. See
[The browser phone](#the-browser-phone).

If the number belongs to a ring group you are a member of, your phone rings together
with the other members', and the first to answer takes the call. If the number answers
only within business hours, a caller outside them hears the closed message or reaches
your voicemail, as your administrator chose.

### Call screening

With **Screen Calls** on, you hear "Call from _name or number_. Press 1 to accept." when
you pick up.

- Press **1**: you are connected to the caller.
- Press anything else, or nothing for ten seconds: your leg ends.

The caller hears ringing the whole time. Screening exists so that your mobile's own
voicemail cannot answer a business call: a voicemail system never presses 1.

### Voicemail

If you do not answer within your ring timeout, are busy, or have no VoiceML Phone set,
the caller hears your greeting and can leave a message of up to two minutes. A ring
group has one shared greeting, and its voicemail notifies every member. When you miss a
call you get a "Missed call from ..." notification; the voicemail notice follows
separately if a message was left. You get a notification, "New voicemail from _name or
number_", and the message appears on the call in **VoiceML › Calls**, as an attachment
in the **Voicemail** field once it has been downloaded, and as text in the **Voicemail
Transcript** field when the company transcribes voicemail.

## Make a call

Every phone number field in Odoo shows a **Call** link next to it, on contacts, leads
and anywhere else. What it does depends on whether you have a browser phone:

- **Your browser phone is registered** (it shows **Ready**): the number is dialled from
  the browser, and you talk through your headset. If the phone cannot dial what is in
  the field, the callback below is used instead.
- **Otherwise**: Odoo calls you back on your own phone.

### By callback

1. Click **Call**. A notice says "Calling you on _your number_".
2. Your own phone rings. Answer it.
3. With call screening on, you hear "Press 1 to place your call." Press **1**.
4. The number is dialled, showing your outgoing caller ID. If your own caller ID is not
   validated, or belongs to another company than the one you are working in, the
   company's default is shown.

If you see an error instead:

| Message                                                            | What to do                                                |
| ------------------------------------------------------------------ | --------------------------------------------------------- |
| Set your VoiceML phone in your preferences first.                  | Fill in **VoiceML Phone**                                 |
| _number_ is not a valid phone number.                              | Write the number in international form, starting with `+` |
| Sync a number, choose a caller ID and use an https base URL first. | Ask an administrator: the account is not fully set up     |

## The browser phone

If an administrator gave you an extension, a phone icon appears in the top-right corner
of the web client. Without an extension there is no icon. Click it to open the dialer.
You need a browser that allows microphone access.

The line at the top shows the phone's state:

| State           | Meaning                                                                                                                      |
| --------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| Ready           | Registered; you can make and receive calls                                                                                   |
| Offline         | Not connected. The phone tries again by itself: after 2 seconds at first, then twice as long each time, up to once a minute. |
| Sign-in refused | The phone server refused your extension's password; see below                                                                |

### Calling

- Type a number, or press the keypad, and press the dial button. You can type a number
  the way you would write it: Odoo puts it in international form before it is dialled,
  using your company's country.
- A short extension (up to six digits) is dialled as typed, and so is anything you enter
  with `*` or `#`.
- **Contacts and favourites** opens a search box. Type at least two characters of a name
  or number, press **Search**, and click a contact to call it. The star next to a
  contact adds its number to your favourites, which are listed below the search. Up to
  50 favourites are kept, in this browser only.
- During a call: **Mute**, **Hold or resume**, the keypad (sends tones), **Hang up** and
  **Transfer**.
- An incoming call opens the dialer and shows the caller's name when the number belongs
  to a contact. Press **Answer** or **Reject**. While you are on a call, a second
  incoming call gets a busy signal.

### Transferring

Type the number or extension in the number field during a call and press **Transfer**.
This is a blind transfer: you do not speak to the other person first.

- When the transfer is accepted you see "The call was transferred." and your part of the
  call ends.
- When it is refused you see "The transfer was refused." and you stay on the call.

### Which calls ring the browser phone

Only calls to your extension (`sip:<extension>@<domain>`), for example from a
colleague's extension. A call to a company number routed to you rings your **VoiceML
Phone**. If you have an extension but no VoiceML Phone, callers of such a number go to
your voicemail.

This changes on a company whose provider is Twilio. There the browser phone is not a SIP
extension: with the two Twilio add-ons installed, the phone panel registers with Twilio
and shows **Ready**. If an administrator selected **Ring Twilio Browser** on your user,
a call to a number routed to you rings your browser and your **VoiceML Phone** at the
same time; without a phone number, the browser alone. **Answer**, **Reject** and **Hang
up** work as described above; hold and transfer are not offered. See
[Twilio browser phone](twilio-browser-phone.md).

### Which browser calls are logged

A call you make from the browser phone appears in **VoiceML › Calls** when all of this
is true: your company uses the VoiceML provider, the number is in international form
(`+…`), and the provider has confirmed the call. The entry appears after the call has
ended, usually within a few minutes. Calls to extensions are not logged.

On a Twilio company, with the `voiceml_twilio_phone` add-on, a call you place from the
browser is logged from Twilio's own call events while the call is running, with its
status and duration. On a lead or opportunity, the outcome is written to that record.

If you see "Too many of your browser calls are waiting to be confirmed. Try again in a
few minutes.", 20 of your calls are still waiting for the provider. The call itself went
through; only its log entry was not queued.

### If the phone shows "Sign-in refused"

The message reads "The phone server refused your extension's password. Ask an
administrator to check the extension, then retry." The phone has already fetched your
current password once and tried again. Ask an administrator to check the extension (and
to press **Rotate Password** if needed), then press **Retry**.

## See your calls

**VoiceML › Calls** lists the calls you made or received, calls that rang a ring group
you belong to, and calls an AI agent transferred to you. Administrators see everyone's.

| Column    | Meaning                                                                                 |
| --------- | --------------------------------------------------------------------------------------- |
| Date      | When the call was logged                                                                |
| Direction | Inbound or Outbound                                                                     |
| From / To | The numbers                                                                             |
| Partner   | The contact whose phone number matches                                                  |
| User      | The person who took or placed the call                                                  |
| Status    | Queued, Initiated, Ringing, In Progress, Completed, Busy, Failed, No Answer or Canceled |
| Duration  | Seconds                                                                                 |
| Price     | Shown when the company fetches call prices                                              |

Open a call to see its recording and voicemail, and the linked business record.

- **Create Record** makes a record of the number's target model for this call. On an
  inbound call it is named "Call from _caller_"; on a call you placed, "Call to _the
  person you called_". If the other party is not a contact yet, one is created. On a
  call that is already linked, the button opens the linked record instead of making a
  second one.
- **Open Record** opens the linked record.
- **Listen** is shown when a recording or a voicemail could not be stored in Odoo (it
  failed to download, or it is larger than the limit). It plays whichever of the two is
  missing, directly from the provider, for as long as the provider keeps it. "This
  recording is gone from the provider." means it no longer exists; "This recording is
  too large to play here." means it is over the size limit.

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
- A linked call's status and duration are noted in the lead's chatter when it ends.
- On an unlinked call, **Create CRM Lead** creates a lead named "Call with _name or
  number_" and links it. On a call linked to something else you see "This call is
  already linked to a record."
- Clicking **Call** on a lead's phone field with the browser phone links that call to
  the lead, provided the lead still has that number when the provider confirms the call.

## Send a text message

Use Odoo's usual **Send SMS** action on a contact or record. If your company sends SMS
through VoiceML:

- The message leaves from the company's default SMS number.
- **Send From** in the composer lets you pick another of the company's numbers for this
  message. The field is shown only when your company sends through VoiceML.
- If the number chosen in **Send From** cannot send for the company, the message fails
  with a reason saying so. It is never sent from another number instead.
- The message's status in the chatter follows the delivery receipts: sent, delivered, or
  failed with a reason.

A failed message can be sent again with Odoo's normal resend action.

## Receive a text message

A reply arrives in the chatter of the record you texted from. A message from someone you
have not texted lands on the record your administrator configured for that number, or on
the sender's contact; if the number is unknown, a contact is created with the number as
its name. Picture messages arrive as links, at most ten per message.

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

### What the outcome means

| Outcome      | Meaning                                               |
| ------------ | ----------------------------------------------------- |
| completed    | The caller hung up                                    |
| hangup       | The agent ended the call                              |
| transfer     | The agent transferred the caller to a person          |
| machine      | An answering machine or fax answered an outbound call |
| max_duration | The call reached the agent's maximum duration         |
| max_turns    | The call reached the agent's maximum number of turns  |
| idle         | Nobody spoke for the idle timeout                     |
| error        | The language model, the relay or the session failed   |

## When an agent transfers a caller to you

If you are one of an agent's handoff targets, the agent can transfer a caller to your
VoiceML Phone. It rings like any other call, with screening if you have it on, and falls
back to your voicemail if you do not answer. The call then also appears in your call
list.
